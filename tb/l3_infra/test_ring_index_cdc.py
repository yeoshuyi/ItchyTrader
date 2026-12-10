"""cocotb tests for ring_index_cdc: an index that jumps ahead crosses without false values."""

from __future__ import annotations

import random
from typing import Any

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge

from tb.runner import run

W = 6


@cocotb.test()
async def never_shows_a_value_the_source_did_not_pass(dut: Any) -> None:
    rng = random.Random(6)
    Clock(dut.src_clk, 10, unit="ns").start()
    Clock(dut.dst_clk, 6, unit="ns").start()
    dut.src_rst.value = 1
    dut.src_index.value = 0
    await ClockCycles(dut.src_clk, 2)
    dut.src_rst.value = 0
    await ClockCycles(dut.dst_clk, 8)
    distance = 0  # how far the source has moved in total (the index itself wraps)
    last_seen = 0
    seen_total = 0

    async def watch() -> None:
        nonlocal last_seen, seen_total
        while True:
            await RisingEdge(dut.dst_clk)
            value = int(dut.dst_index.value)
            step = (value - last_seen) % (1 << W)
            seen_total += step
            assert seen_total <= distance, "the crossed index ran ahead of the source"
            last_seen = value

    cocotb.start_soon(watch())
    for _ in range(200):
        await FallingEdge(dut.src_clk)
        jump = rng.choice([0, 1, 1, 3, 17, (1 << W) - 1 - 1])
        jump = min(jump, (1 << W) - 1 - (distance - seen_total))  # stay within one lap
        distance += jump
        dut.src_index.value = distance % (1 << W)
        await ClockCycles(dut.src_clk, rng.randrange(1, 4))
    await ClockCycles(dut.src_clk, 1 << W)
    await ClockCycles(dut.dst_clk, 8)
    assert seen_total == distance, "the crossed index catches up"


def test_ring_index_cdc() -> None:
    run("ring_index_cdc", __file__, {"W": W})
