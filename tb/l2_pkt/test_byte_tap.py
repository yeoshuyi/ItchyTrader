"""cocotb tests for byte_tap: fields of messages at run-time offset sets, at every alignment.

The harness (byte_tap_itchlike.sv) has four fields (1, 4, 8 and 2 bytes) in three offset sets,
each without one field; selector 3 is past the table. Frames arrive as blocks (aligned, or the
early view with a lane-4 start) with gaps, and carry up to three messages at random places. Each
message's reference comes at a random time once the frame has begun, with a random set and a
length that may cut fields off. Per field, the tap model (tb/lib/taps.py) gives the cycle of its
valid or missed and the value; a field still open when the next reference comes is dropped.
"""

from __future__ import annotations

import random
from pathlib import Path
from typing import Any

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge, Timer

from tb.lib.taps import outcome
from tb.runner import run

WIDTHS = (1, 4, 8, 2)
OFFS = ((0, 1, 5, -1), (0, -1, 1, 9), (0, 3, -1, 13))


@cocotb.test()
async def fields_of_messages_at_run_time_offsets(dut: Any) -> None:
    rng = random.Random(26)
    Clock(dut.clk, 6206, unit="ps").start()
    dut.rst.value = 1
    dut.blk_valid.value = dut.ref_valid.value = 0
    dut.blk_idx.value = dut.ref_pos.value = dut.ref_len.value = dut.sel.value = 0
    await RisingEdge(dut.clk)
    await FallingEdge(dut.clk)
    dut.rst.value = 0
    pulses: list[tuple[int, str, int, int]] = []  # (field, kind, cycle, value)
    presents: list[tuple[int, int]] = []

    async def watch() -> None:
        n = 0
        while True:
            await RisingEdge(dut.clk)
            await Timer(1, unit="ns")
            n += 1
            for f in range(4):
                if int(dut.valid.value) >> f & 1:
                    pulses.append((f, "valid", n, int(dut.value.value) >> (64 * f) & (2**64 - 1)))
                if int(dut.missed.value) >> f & 1:
                    pulses.append((f, "missed", n, 0))

    cocotb.start_soon(watch())
    cycle = 0
    history: list[tuple[int, int]] = []
    expected: list[tuple[int, str, int, int]] = []
    for _ in range(250):
        frame = rng.randbytes(rng.randrange(30, 150))
        shift = rng.choice([0, 0, 4])
        data = bytes(shift) + frame
        blocks = [
            (data[k : k + 8].ljust(8, b"\0"), 8 * (k // 8) - shift) for k in range(0, len(data), 8)
        ]
        schedule: list[tuple[bytes, int] | None] = []
        for blk in blocks:
            schedule += [None] * rng.choice([0, 0, 0, 1, 2])
            schedule.append(blk)
        schedule += [None] * 6
        start = cycle
        arrivals = [start + i for i, s in enumerate(schedule) if s is not None]
        frame_blocks = list(zip(arrivals, (b[1] for b in blocks), strict=True))
        everything = history + frame_blocks
        msgs = sorted(rng.sample(range(0, len(frame) - 8), rng.randrange(1, 4)))
        refs: dict[int, tuple[int, int, int]] = {}  # cycle -> (pos, len, sel)
        for pos in msgs:
            first = next(a for a, (_, i) in zip(arrivals, blocks, strict=True) if i + 8 > pos)
            when = max(arrivals[0], first + rng.choice([-2, -1, 0, 0, 1, 4]))
            while when in refs:
                when += 1
            length = min(rng.choice([rng.randrange(1, 30), 30, 40]), len(frame) - pos)
            refs[when] = (pos, length, rng.randrange(4))  # inside the frame, as the framer gives
        order = sorted(refs)
        for n, when in enumerate(order):
            pos, length, sel = refs[when]
            nxt = order[n + 1] if n + 1 < len(order) else None
            for f in range(4):
                off = OFFS[sel][f] if sel < 3 else -1
                if off < 0 or off + WIDTHS[f] > length:
                    continue
                kind, at = outcome(everything, pos + off, WIDTHS[f], when)
                if nxt is not None and at > nxt + 1:
                    continue  # still open at the next reference: dropped
                value = int.from_bytes(frame[pos + off : pos + off + WIDTHS[f]], "big")
                expected.append((f, kind, at, value if kind == "valid" else 0))
        history = everything
        for i, item in enumerate(schedule):
            dut.blk_valid.value = int(item is not None)
            if item is not None:
                dut.blk.value = int.from_bytes(item[0], "little")
                dut.blk_idx.value = item[1]
            ref = refs.get(start + i)
            dut.ref_valid.value = int(ref is not None)
            if ref is not None:
                dut.ref_pos.value, dut.ref_len.value, dut.sel.value = ref
            await FallingEdge(dut.clk)
            cycle += 1
            if ref is not None:
                want = sum(
                    1 << f
                    for f in range(4)
                    if ref[2] < 3 and OFFS[ref[2]][f] >= 0 and OFFS[ref[2]][f] + WIDTHS[f] <= ref[1]
                )
                presents.append((int(dut.present.value), want))
        dut.blk_valid.value = dut.ref_valid.value = 0
    for _ in range(4):
        await FallingEdge(dut.clk)
    assert all(g == w for g, w in presents), presents[:5]
    got = sorted(pulses, key=lambda p: (p[2], p[0]))
    want = sorted(expected, key=lambda p: (p[2], p[0]))
    first = next((i for i, (g, e) in enumerate(zip(got, want, strict=False)) if g != e), None)
    assert first is None and len(got) == len(want), (
        first,
        got[first : first + 3] if first else len(got),
        want[first : first + 3] if first else len(want),
    )
    kinds = {k for _, k, _, _ in want}
    assert kinds == {"valid", "missed"} and len(want) > 300, (kinds, len(want))


def test_byte_tap() -> None:
    harness = Path(__file__).with_name("byte_tap_itchlike.sv")
    run("byte_tap_itchlike", __file__, extra_sources=[harness])
