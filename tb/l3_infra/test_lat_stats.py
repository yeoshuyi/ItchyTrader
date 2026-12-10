"""cocotb tests for lat_stats: min, max, count, sum and histogram against a model."""

from __future__ import annotations

import random
from collections import Counter
from typing import Any

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge

from tb.runner import run

W = 12
BINS = 32


async def _setup(dut: Any) -> None:
    Clock(dut.clk, 10, unit="ns").start()
    dut.sample_valid.value = 0
    dut.sample.value = 0
    dut.freeze.value = 0
    dut.clear.value = 0
    dut.bin_sel.value = 0
    dut.rst.value = 1
    await ClockCycles(dut.clk, 2)
    await FallingEdge(dut.clk)
    dut.rst.value = 0
    await _idle(dut)


async def _idle(dut: Any) -> None:
    while int(dut.busy.value):
        await FallingEdge(dut.clk)
    await FallingEdge(dut.clk)


async def _feed(dut: Any, samples: list[int | None]) -> None:
    for s in samples:
        dut.sample_valid.value = int(s is not None)
        dut.sample.value = s or 0
        await FallingEdge(dut.clk)
    dut.sample_valid.value = 0
    await ClockCycles(dut.clk, 3, rising=False)


async def _histogram(dut: Any) -> list[int]:
    dut.freeze.value = 1
    counts = []
    for b in range(BINS):
        dut.bin_sel.value = b
        await FallingEdge(dut.clk)
        await FallingEdge(dut.clk)
        counts.append(int(dut.bin_count.value))
    dut.freeze.value = 0
    return counts


def _expected_bins(values: list[int]) -> list[int]:
    hist = Counter(min(v, BINS - 1) for v in values)
    return [hist[b] for b in range(BINS)]


@cocotb.test()
async def statistics_match_the_model(dut: Any) -> None:
    await _setup(dut)
    rng = random.Random(5)
    stream: list[int | None] = []
    for _ in range(2000):
        r = rng.random()
        if r < 0.3:
            stream.append(None)
        elif r < 0.6 and stream and stream[-1] is not None:
            stream.append(stream[-1])  # same bin in back-to-back cycles
        else:
            stream.append(rng.choice([rng.randrange(BINS), rng.randrange(1 << W)]))
    await _feed(dut, stream)
    values = [s for s in stream if s is not None]
    assert int(dut.count.value) == len(values)
    assert int(dut.sum.value) == sum(values)
    assert int(dut.min.value) == min(values)
    assert int(dut.max.value) == max(values)
    assert await _histogram(dut) == _expected_bins(values)


@cocotb.test()
async def freeze_ignores_samples_and_clear_empties(dut: Any) -> None:
    await _setup(dut)
    await _feed(dut, [3, 3, 40])
    dut.freeze.value = 1
    await _feed(dut, [5, 6])
    dut.freeze.value = 0
    assert int(dut.count.value) == 3
    assert await _histogram(dut) == _expected_bins([3, 3, 40])
    dut.clear.value = 1
    await FallingEdge(dut.clk)
    dut.clear.value = 0
    assert int(dut.busy.value), "clear sweeps the bins"
    await _feed(dut, [7])
    await _idle(dut)
    assert int(dut.count.value) == 0, "samples during the sweep are not counted"
    assert int(dut.min.value) == (1 << W) - 1
    assert int(dut.max.value) == 0
    assert await _histogram(dut) == [0] * BINS
    await _feed(dut, [1])
    assert await _histogram(dut) == _expected_bins([1])


def test_lat_stats() -> None:
    run("lat_stats", __file__, {"W": W, "BINS": BINS, "CW": 32, "SW": 48})
