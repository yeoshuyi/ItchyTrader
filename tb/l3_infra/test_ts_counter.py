"""cocotb tests for ts_counter."""

from __future__ import annotations

from typing import Any

import cocotb
import pytest
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge

from tb.runner import run


async def _start(dut: Any) -> None:
    Clock(dut.clk, 6, unit="ns").start()
    dut.rst.value = 1
    dut.load.value = 0
    dut.load_value.value = 0
    dut.snap.value = 0
    await ClockCycles(dut.clk, 2)
    await FallingEdge(dut.clk)
    dut.rst.value = 0


@cocotb.test()
async def counts_one_per_cycle_from_reset(dut: Any) -> None:
    await _start(dut)
    first = int(dut.count.value)
    assert first == 0, "count must start at 0 after reset"
    for n in range(1, 50):
        await FallingEdge(dut.clk)
        assert int(dut.count.value) == n


@cocotb.test()
async def load_takes_effect_next_cycle_and_keeps_counting(dut: Any) -> None:
    await _start(dut)
    width = int(dut.WIDTH.value)
    value = (1 << width) - 3  # also checks wrap-around
    dut.load.value = 1
    dut.load_value.value = value
    await FallingEdge(dut.clk)
    dut.load.value = 0
    assert int(dut.count.value) == value
    expected = value
    for _ in range(5):
        await FallingEdge(dut.clk)
        expected = (expected + 1) % (1 << width)
        assert int(dut.count.value) == expected


@cocotb.test()
async def snap_captures_the_current_count(dut: Any) -> None:
    await _start(dut)
    await ClockCycles(dut.clk, 7)
    await FallingEdge(dut.clk)
    seen = int(dut.count.value)
    dut.snap.value = 1
    await RisingEdge(dut.clk)
    await FallingEdge(dut.clk)
    dut.snap.value = 0
    assert int(dut.snap_value.value) == seen
    await ClockCycles(dut.clk, 10)
    assert int(dut.snap_value.value) == seen, "snap_value must hold until the next snap"


@cocotb.test()
async def reset_mid_count_returns_to_zero(dut: Any) -> None:
    await _start(dut)
    await ClockCycles(dut.clk, 20)
    await FallingEdge(dut.clk)
    dut.rst.value = 1
    await FallingEdge(dut.clk)
    dut.rst.value = 0
    assert int(dut.count.value) == 0
    assert int(dut.snap_value.value) == 0


@pytest.mark.parametrize("width", [16, 64])
def test_ts_counter(width: int) -> None:
    run("ts_counter", __file__, {"WIDTH": width})
