"""cocotb tests for lat_meter: latencies measured in one clock, read and cleared from another."""

from __future__ import annotations

from typing import Any

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge

from tb.runner import run

BINS = 64
LATENCIES = [5, 7, 7, 30, 200]  # 200 lands in the overflow bin


async def _host_settle(dut: Any) -> None:
    await ClockCycles(dut.host_clk, 6)


@cocotb.test()
async def measure_read_and_clear(dut: Any) -> None:
    Clock(dut.clk, 6, unit="ns").start()
    Clock(dut.host_clk, 10, unit="ns").start()
    dut.start.value = 0
    dut.stop.value = 0
    dut.host_freeze.value = 0
    dut.host_clear.value = 0
    dut.host_bin_sel.value = 0
    dut.rst.value = 1
    await ClockCycles(dut.clk, 2)
    dut.rst.value = 0
    await ClockCycles(dut.clk, BINS + 4)
    for latency in LATENCIES:
        await FallingEdge(dut.clk)
        dut.start.value = 1
        await FallingEdge(dut.clk)
        dut.start.value = 0
        await ClockCycles(dut.clk, latency - 1, rising=False)
        dut.stop.value = 1
        await FallingEdge(dut.clk)
        dut.stop.value = 0
    await ClockCycles(dut.clk, 4)
    dut.host_freeze.value = 1
    await _host_settle(dut)
    assert int(dut.host_count.value) == len(LATENCIES)
    assert int(dut.host_sum.value) == sum(LATENCIES)
    assert int(dut.host_min.value) == min(LATENCIES)
    assert int(dut.host_max.value) == max(LATENCIES)
    assert not int(dut.host_unmatched.value)
    for b, want in [(5, 1), (7, 2), (30, 1), (6, 0), (BINS - 1, 1)]:
        dut.host_bin_sel.value = b
        await _host_settle(dut)
        assert int(dut.host_bin_count.value) == want, f"bin {b}"
    dut.host_freeze.value = 0
    dut.host_clear.value = 1
    await _host_settle(dut)
    dut.host_clear.value = 0
    await _host_settle(dut)
    while int(dut.host_busy.value):
        await ClockCycles(dut.host_clk, 1)
    assert int(dut.host_count.value) == 0
    assert int(dut.host_max.value) == 0
    dut.host_freeze.value = 1
    for b in (5, 7, 30, BINS - 1):
        dut.host_bin_sel.value = b
        await _host_settle(dut)
        assert int(dut.host_bin_count.value) == 0, f"bin {b} after clear"
    dut.host_freeze.value = 0
    # A stop with no start waiting makes the pairs untrustworthy; the host sees it until clear.
    await FallingEdge(dut.clk)
    dut.stop.value = 1
    await FallingEdge(dut.clk)
    dut.stop.value = 0
    dut.host_freeze.value = 1
    await _host_settle(dut)
    assert int(dut.host_unmatched.value), "unmatched stop reaches the host"
    dut.host_freeze.value = 0
    dut.host_clear.value = 1
    await _host_settle(dut)
    dut.host_clear.value = 0
    await _host_settle(dut)
    assert not int(dut.host_unmatched.value), "clear resets unmatched"


def test_lat_meter() -> None:
    run("lat_meter", __file__, {"BINS": BINS})
