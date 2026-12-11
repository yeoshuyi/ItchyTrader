"""cocotb tests for tpl_emit: template frames streamed byte-exact, with stamps, on fire.

Random templates (lengths 1 to a full slot, and some of length 0 or too long, which fire must
refuse) are written and rewritten between frames. Each fire comes with a random stamp list, some
entries past the frame's end; some fires come while busy and must be refused too. The sink
back-pressures at random and samples before each clock edge. Every frame must be its template with
the stamps applied, tvalid must rise exactly the cycle after the fire it answers and stay high to
tlast, and every refused fire must pulse rejected.
"""

from __future__ import annotations

import random
from typing import Any

import cocotb
import pytest
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, Timer

from tb.runner import run


def stamped(template: bytes, stamps: list[tuple[int, int, int]]) -> bytes:
    """`template` with each (offset, width, value) written over it, inside its length."""
    out = bytearray(template)
    for off, w, val in stamps:
        for k, byte in enumerate(val.to_bytes(w, "big")):
            if off + k < len(out):
                out[off + k] = byte
    return bytes(out)


@cocotb.test()
async def templates_stream_byte_exact_with_stamps(dut: Any) -> None:
    slots, words, nstamps = int(dut.SLOTS.value), int(dut.SLOT_WORDS.value), int(dut.STAMPS.value)
    rng = random.Random(slots * 100 + words)
    Clock(dut.clk, 6206, unit="ps").start()
    for name in ("rst", "tpl_wr_en", "len_wr_en", "fire", "m_axis_tready"):
        getattr(dut, name).value = 0
    dut.rst.value = 1
    cycle = 0
    frames: list[tuple[int, bytes]] = []  # (cycle tvalid rose, bytes)
    rejected = 0

    async def sink() -> None:
        nonlocal rejected
        frame, began, n = b"", None, 0
        while True:
            await FallingEdge(dut.clk)
            dut.m_axis_tready.value = int(rng.random() < 0.7)
            await Timer(1, unit="ns")
            n += 1
            rejected += int(dut.rejected.value)
            if not int(dut.m_axis_tvalid.value):
                assert began is None, "tvalid fell inside a frame"
                continue
            if began is None:
                began = n
            if int(dut.m_axis_tready.value):
                keep = int(dut.m_axis_tkeep.value)
                data = int(dut.m_axis_tdata.value).to_bytes(8, "little")
                frame += bytes(b for i, b in enumerate(data) if keep >> i & 1)
                if int(dut.m_axis_tlast.value):
                    frames.append((began, frame))
                    frame, began = b"", None

    cocotb.start_soon(sink())
    await FallingEdge(dut.clk)
    dut.rst.value = 0
    templates: dict[int, bytes] = {}

    async def write(slot: int, body: bytes, length: int) -> None:
        nonlocal cycle
        data = body.ljust(8 * words, b"\0")[: 8 * words]
        for w in range(words):
            dut.tpl_wr_en.value = 1
            dut.tpl_wr_addr.value = slot * words + w
            dut.tpl_wr_data.value = int.from_bytes(data[8 * w : 8 * w + 8], "little")
            await FallingEdge(dut.clk)
            cycle += 1
        dut.tpl_wr_en.value = 0
        dut.len_wr_en.value, dut.len_wr_slot.value, dut.len_wr_len.value = 1, slot, length
        await FallingEdge(dut.clk)
        cycle += 1
        dut.len_wr_en.value = 0
        templates[slot] = body[:length] if 0 < length <= 8 * words else b""

    for slot in range(slots):
        length = rng.randrange(1, 8 * words + 1)
        await write(slot, rng.randbytes(length), length)
    want: list[tuple[int, bytes]] = []
    want_rejects = 0
    for _ in range(250):
        if rng.random() < 0.1:  # rewrite a template between frames
            slot = rng.randrange(slots)
            length = rng.choice([rng.randrange(1, 8 * words + 1), 8 * words, 0, 8 * words + 5])
            await write(slot, rng.randbytes(max(length, 1)), length)
        slot = rng.randrange(slots)
        stamps = []
        for _ in range(nstamps):
            w = rng.randrange(1, 9)
            stamps.append(
                (rng.randrange(0, 8 * words), w, rng.getrandbits(8 * w), rng.random() < 0.7)
            )
        dut.fire.value, dut.fire_slot.value = 1, slot
        dut.stamp_en.value = sum(int(on) << s for s, (_, _, _, on) in enumerate(stamps))
        dut.stamp_off.value = sum(off << (16 * s) for s, (off, _, _, _) in enumerate(stamps))
        dut.stamp_w.value = sum(w << (4 * s) for s, (_, w, _, _) in enumerate(stamps))
        dut.stamp_val.value = sum(v << (64 * s) for s, (_, _, v, _) in enumerate(stamps))
        await Timer(1, unit="ns")
        fire_n = cycle  # the sink's count lags by one: tvalid shows in sample cycle + 2
        await FallingEdge(dut.clk)
        cycle += 1
        dut.fire.value = 0
        await Timer(1, unit="ns")
        if templates[slot]:
            assert int(dut.m_axis_tvalid.value), "tvalid and word 0 the cycle after fire"
            first = int(dut.m_axis_tdata.value).to_bytes(8, "little")
            used = [(o, w, v) for o, w, v, on in stamps if on]
            want.append((fire_n, stamped(templates[slot], used)))
            assert first[: len(want[-1][1])] == want[-1][1][:8], "word 0, stamped"
            if rng.random() < 0.2:  # a second fire while busy
                dut.fire.value = 1
                await FallingEdge(dut.clk)
                cycle += 1
                dut.fire.value = 0
                want_rejects += 1
        else:
            want_rejects += 1
        while int(dut.busy.value):
            await FallingEdge(dut.clk)
            cycle += 1
        for _ in range(rng.choice([0, 0, 2])):
            await FallingEdge(dut.clk)
            cycle += 1
    for _ in range(4):
        await FallingEdge(dut.clk)
    assert [f for _, f in frames] == [f for _, f in want]
    assert rejected == want_rejects and want_rejects > 20, (rejected, want_rejects)


@pytest.mark.parametrize(("slots", "words", "stamps"), [(16, 32, 4), (2, 2, 1)])
def test_tpl_emit(slots: int, words: int, stamps: int) -> None:
    run(
        "tpl_emit",
        __file__,
        {"SLOTS": slots, "SLOT_WORDS": words, "STAMPS": stamps},
        tag=f"s{slots}w{words}",
    )
