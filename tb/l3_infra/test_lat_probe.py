"""cocotb tests for lat_probe: start/stop pairs in order give their distance in cycles."""

from __future__ import annotations

import random
from collections import deque
from typing import Any

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge

from tb.runner import run

DEPTH = 4


async def _setup(dut: Any) -> None:
    Clock(dut.clk, 10, unit="ns").start()
    dut.start.value = 0
    dut.stop.value = 0
    dut.clear.value = 0
    dut.rst.value = 1
    await ClockCycles(dut.clk, 2)
    await FallingEdge(dut.clk)
    dut.rst.value = 0


async def _drive(dut: Any, events: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """Drive (start, stop) in cycle i of `events`; returns (cycle, sample) for every sample_valid.

    Inputs set before a rising edge belong to the cycle that edge ends, so what is seen at the
    following falling edge is already the next cycle.
    """
    samples: list[tuple[int, int]] = []
    for cycle, (start, stop) in enumerate([*events, (0, 0), (0, 0)]):
        dut.start.value = start
        dut.stop.value = stop
        await FallingEdge(dut.clk)
        if int(dut.sample_valid.value):
            samples.append((cycle + 1, int(dut.sample.value)))
    return samples


@cocotb.test()
async def random_pairs_match_the_model(dut: Any) -> None:
    await _setup(dut)
    rng = random.Random(3)
    events: list[tuple[int, int]] = []
    pending: deque[int] = deque()
    expected: list[tuple[int, int]] = []
    for cycle in range(3000):
        start = int(rng.random() < 0.3 and len(pending) < DEPTH - 1)
        stop = int(rng.random() < 0.35 and (len(pending) > 0 or start == 1))
        if start:
            pending.append(cycle)
        if stop:
            expected.append((cycle + 1, cycle - pending.popleft()))
        events.append((start, stop))
    got = await _drive(dut, events)
    assert got == expected, "one sample per stop, in the cycle after it, with the right distance"
    assert any(s == 0 for _, s in got), "a stop matched its own start in the same cycle"
    assert not int(dut.unmatched.value)


@cocotb.test()
async def stray_stop_and_overflow_are_flagged_until_clear(dut: Any) -> None:
    await _setup(dut)
    await _drive(dut, [(0, 1)])
    assert int(dut.unmatched.value), "stop with no start"
    dut.clear.value = 1
    await FallingEdge(dut.clk)
    dut.clear.value = 0
    assert not int(dut.unmatched.value)
    got = await _drive(dut, [(1, 0)] * DEPTH + [(1, 1)])
    assert got == [(DEPTH + 1, DEPTH)], "a start and a stop together when full: pop, then push"
    assert not int(dut.unmatched.value)
    await _drive(dut, [(1, 0)])
    assert int(dut.unmatched.value), "a start with the FIFO full"


def test_lat_probe() -> None:
    run("lat_probe", __file__, {"DEPTH": DEPTH, "W": 16})
