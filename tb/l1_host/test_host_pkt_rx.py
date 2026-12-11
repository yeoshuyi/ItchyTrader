"""cocotb tests for host_pkt_rx: frames into the ring, drained by a host in its own clock."""

from __future__ import annotations

import random
from typing import Any

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge

from tb.lib.frames import beats
from tb.runner import run

SLOTS, SLOT_WORDS = 8, 32  # 256-byte slots keep the test short


async def _host_read(dut: Any, port: str, addr: int) -> int:
    getattr(dut, f"host_{port}_en").value = 1
    getattr(dut, f"host_{port}_addr").value = addr
    await RisingEdge(dut.host_clk)
    await FallingEdge(dut.host_clk)
    getattr(dut, f"host_{port}_en").value = 0
    return int(getattr(dut, f"host_{port}_data").value)


@cocotb.test()
async def frames_and_headers_reach_the_host(dut: Any) -> None:
    rng = random.Random(10)
    Clock(dut.clk, 6, unit="ns").start()
    Clock(dut.host_clk, 10, unit="ns").start()
    dut.rst.value = dut.host_rst.value = 1
    dut.frame_rst.value = 0
    dut.s_axis_tvalid.value = 0
    dut.host_rd_en.value = dut.host_hdr_rd_en.value = 0
    dut.host_tail.value = 0
    await ClockCycles(dut.host_clk, 3)
    dut.rst.value = dut.host_rst.value = 0
    sent: list[tuple[bytes, bool, int, int]] = []  # data, bad, port, ts
    total = 120

    async def line() -> None:
        cycle = 0
        for n in range(total):
            length = rng.choice(
                [60, 61, 64, rng.randrange(60, SLOT_WORDS * 8 + 1), SLOT_WORDS * 8 + 9]
            )
            frame = bytes(rng.getrandbits(8) for _ in range(length))
            bad, port = rng.random() < 0.2, rng.randrange(4)
            ts = 0
            for i, (data, keep, last) in enumerate(beats(frame)):
                await FallingEdge(dut.clk)
                cycle += 1
                if i == 0:
                    ts = (n << 32) | cycle
                dut.s_axis_tvalid.value = 1
                dut.s_axis_tdata.value, dut.s_axis_tkeep.value = data, keep
                dut.s_axis_tlast.value, dut.s_axis_tuser.value = int(last), int(bad and last)
                dut.port.value, dut.ts_sof.value = port, ts if i == 0 else rng.getrandbits(64)
            sent.append((frame, bad, port, ts))
            await FallingEdge(dut.clk)
            dut.s_axis_tvalid.value = 0
            for _ in range(rng.choice([0, 2, 30])):
                await FallingEdge(dut.clk)

    producer = cocotb.start_soon(line())
    got: list[tuple[bytes, bool, int, int]] = []
    tail = 0
    quiet = 0
    while quiet < 300:
        await FallingEdge(dut.host_clk)
        head = int(dut.host_head.value)
        if head == tail:
            quiet += 1 if producer.done() else 0
            continue
        quiet = 0
        slot = tail % SLOTS
        h = await _host_read(dut, "hdr_rd", slot)
        length, bad, port, ts = h & 0xFFFF, bool(h >> 16 & 1), h >> 18 & 3, h >> 64
        data = b""
        for k in range((length + 7) // 8):
            data += (await _host_read(dut, "rd", slot * SLOT_WORDS + k)).to_bytes(8, "little")
        got.append((data[:length], bad, port, ts))
        tail = (tail + 1) % (2 * SLOTS)
        dut.host_tail.value = tail
        if rng.random() < 0.2:
            await ClockCycles(dut.host_clk, 200)  # a slow host: the ring fills
    fits = [s for s in sent if len(s[0]) <= SLOT_WORDS * 8]
    drops, oversize = int(dut.host_drops.value), int(dut.host_oversize.value)
    assert len(got) + drops + oversize == total
    it = iter(fits)
    assert all(any(g == s for s in it) for g in got), "frames and headers arrive intact, in order"
    assert drops > 0 and oversize > 0 and len(got) > 30


def test_host_pkt_rx() -> None:
    run("host_pkt_rx", __file__, {"SLOTS": SLOTS, "SLOT_WORDS": SLOT_WORDS})
