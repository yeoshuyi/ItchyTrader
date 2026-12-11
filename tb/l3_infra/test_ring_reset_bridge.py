"""cocotb tests for ring_reset_bridge: a host reset resets the line side's ring indices too, and the
host side's ring reset covers the line side's from before it starts until after it ends.

Monitors record every interval each output is high. Every line interval must lie inside a host
interval. Each host interval must hold a line interval of at least three line cycles, so the host's
zeroed indices have crossed before the line side uses them, and must go on at least three host
cycles after the last line interval inside it began, so the line side's have crossed too. (A host
reset that lands while an earlier handshake is ending may add only a short line pulse; the host
side never left reset in between, so that is harmless.)
"""

from __future__ import annotations

import random
from typing import Any

import cocotb
from cocotb.triggers import ClockCycles, RisingEdge, Timer

from tb.runner import run

LINE_PS = 6206


class Clocks:
    def __init__(self, dut: Any, host_ps: int) -> None:
        self.line_running = True
        self.now_ps = 0
        cocotb.start_soon(self._clock(dut.host_clk, host_ps, lambda: True))
        cocotb.start_soon(self._clock(dut.line_clk, LINE_PS, lambda: self.line_running))

    @staticmethod
    async def _clock(sig: Any, period: int, running: Any) -> None:
        sig.value = 0
        while True:
            await Timer(period // 2, unit="ps")
            sig.value = int(running()) and (1 - int(sig.value))


async def _intervals(sig: Any, out: list[list[int]]) -> None:
    """[start_ps, end_ps] of every interval sig is high (end -1 while still high)."""
    from cocotb.utils import get_sim_time

    high = False
    while True:
        await Timer(100, unit="ps")
        value = bool(int(sig.value))
        t = int(get_sim_time("ps"))
        if value and not high:
            out.append([t, -1])
        if not value and high:
            out[-1][1] = t
        high = value


def _covered(host: list[list[int]], line: list[list[int]], host_ps: int) -> None:
    assert line and all(end >= 0 for _, end in line), "the line side was reset, and released"
    for start, end in line:
        assert any(hs <= start and (he < 0 or he > end) for hs, he in host), (
            f"line reset {start}..{end} ps lies inside a host reset that outlasts it: {host}"
        )
    for hs, he in host:
        if he < 0:
            continue
        inside = [(ls, le) for ls, le in line if hs <= ls and le < he]
        assert any(le - ls >= 3 * LINE_PS for ls, le in inside), f"host reset {hs}..{he} ps"
        assert he - inside[-1][0] >= 3 * host_ps, f"host reset {hs}..{he} ps outlasts the line's"


async def _setup(dut: Any, host_ps: int) -> tuple[Clocks, list[list[int]], list[list[int]]]:
    dut.host_rst.value = 0
    clocks = Clocks(dut, host_ps)
    host: list[list[int]] = []
    line: list[list[int]] = []
    cocotb.start_soon(_intervals(dut.host_ring_rst, host))
    cocotb.start_soon(_intervals(dut.line_ring_rst, line))
    return clocks, host, line


@cocotb.test()
async def power_up_holds_both_sides_until_the_handshake(dut: Any) -> None:
    _, host, line = await _setup(dut, 4000)
    await Timer(1, unit="ns")
    assert int(dut.host_ring_rst.value) and int(dut.line_ring_rst.value)
    await ClockCycles(dut.host_clk, 40)
    assert not int(dut.host_ring_rst.value) and not int(dut.line_ring_rst.value)
    _covered(host, line, 4000)


async def _host_resets(dut: Any, host_ps: int) -> None:
    rng = random.Random(host_ps)
    _, host, line = await _setup(dut, host_ps)
    await ClockCycles(dut.host_clk, 40)
    for _ in range(12):
        await RisingEdge(dut.host_clk)
        dut.host_rst.value = 1
        await ClockCycles(dut.host_clk, rng.choice((1, 1, 2, 7)))
        dut.host_rst.value = 0
        await ClockCycles(dut.host_clk, rng.randrange(1, 40))
    await ClockCycles(dut.host_clk, 40)
    assert not int(dut.host_ring_rst.value) and not int(dut.line_ring_rst.value)
    assert len(line) >= 4, "resets reach the line side"
    _covered(host, line, host_ps)


@cocotb.test()
async def host_resets_reach_the_line_side_with_a_faster_host_clock(dut: Any) -> None:
    await _host_resets(dut, 4000)


@cocotb.test()
async def host_resets_reach_the_line_side_with_a_slower_host_clock(dut: Any) -> None:
    await _host_resets(dut, 10000)


@cocotb.test()
async def a_stopped_line_clock_keeps_the_host_side_in_reset(dut: Any) -> None:
    clocks, host, line = await _setup(dut, 4000)
    await ClockCycles(dut.host_clk, 40)
    clocks.line_running = False
    await RisingEdge(dut.host_clk)
    dut.host_rst.value = 1
    await RisingEdge(dut.host_clk)
    dut.host_rst.value = 0
    await ClockCycles(dut.host_clk, 200)
    assert int(dut.host_ring_rst.value), "waits for the line side"
    clocks.line_running = True
    await ClockCycles(dut.host_clk, 40)
    assert not int(dut.host_ring_rst.value) and not int(dut.line_ring_rst.value)
    _covered(host, line, 4000)


def test_ring_reset_bridge() -> None:
    run("ring_reset_bridge", __file__)
