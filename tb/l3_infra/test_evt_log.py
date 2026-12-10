"""cocotb tests for evt_log: records logged in one clock, drained by a host in another."""

from __future__ import annotations

import random
from typing import Any

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge

from tb.runner import run

SLOTS = 16


def _record(n: int, rng: random.Random) -> int:
    """A 64-byte record: its number in the low word, random bytes after."""
    return n | (rng.getrandbits(448) << 64)


@cocotb.test()
async def host_drains_every_record_or_it_is_counted(dut: Any) -> None:
    rng = random.Random(8)
    Clock(dut.clk, 6, unit="ns").start()
    Clock(dut.host_clk, 10, unit="ns").start()
    dut.rst.value = 1
    dut.host_rst.value = 1
    dut.log_valid.value = 0
    dut.host_rd_en.value = 0
    dut.host_tail.value = 0
    await ClockCycles(dut.host_clk, 3)
    dut.rst.value = 0
    dut.host_rst.value = 0
    logged: list[int] = []
    total = 600

    async def produce() -> None:
        for n in range(total):
            await FallingEdge(dut.clk)
            dut.log_valid.value = 1
            dut.log_record.value = _record(n, rng)
            logged.append(int(dut.log_record.value))
            if rng.random() < 0.7:  # mostly bursts, sometimes pauses
                await FallingEdge(dut.clk)
                dut.log_valid.value = 0
                for _ in range(rng.choice([0, 0, 5, 40])):
                    await FallingEdge(dut.clk)
        await FallingEdge(dut.clk)
        dut.log_valid.value = 0

    producer = cocotb.start_soon(produce())
    got: list[int] = []
    tail = 0
    idle = 0
    while idle < 200:
        await FallingEdge(dut.host_clk)
        head = int(dut.host_head.value)
        if head == tail:
            idle += 1 if producer.done() else 0
            continue
        idle = 0
        batch = (head - tail) % (2 * SLOTS)
        for _ in range(batch):  # read each pending record, 8 words of 64 bits
            slot = tail % SLOTS
            value = 0
            for k in range(8):
                dut.host_rd_en.value, dut.host_rd_addr.value = 1, slot * 8 + k
                await RisingEdge(dut.host_clk)
                await FallingEdge(dut.host_clk)
                dut.host_rd_en.value = 0
                value |= int(dut.host_rd_data.value) << (64 * k)
            got.append(value)
            tail = (tail + 1) % (2 * SLOTS)
        dut.host_tail.value = tail  # many records at once
        await ClockCycles(dut.host_clk, rng.choice([0, 30, 200]))  # a slow host, now and then
    drops = int(dut.host_drops.value)
    assert len(got) + drops == total, f"{len(got)} read, {drops} dropped, {total} logged"
    it = iter(logged)
    assert all(any(g == r for r in it) for g in got), "records arrive whole and in order"
    assert drops > 0 and len(got) > 100


def test_evt_log() -> None:
    run("evt_log", __file__, {"SLOTS": SLOTS})
