"""cocotb tests for fifo_sync: first-word fall-through, full and overflow, simultaneous access."""

from __future__ import annotations

import random
from collections import deque
from typing import Any

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge, Timer

from tb.runner import run

DEPTH = 8


@cocotb.test()
async def matches_a_queue(dut: Any) -> None:
    rng = random.Random(1)
    Clock(dut.clk, 10, unit="ns").start()
    dut.rst.value = 1
    dut.wr_en.value = 0
    dut.rd_en.value = 0
    dut.wr_data.value = 0
    await RisingEdge(dut.clk)
    await FallingEdge(dut.clk)
    dut.rst.value = 0
    model: deque[int] = deque()
    overflows = full_rw = 0
    for cycle in range(3000):
        phase = (cycle // 200) % 3  # mostly writing, balanced, mostly reading
        wr = rng.random() < (0.8, 0.5, 0.2)[phase]
        rd = rng.random() < (0.2, 0.5, 0.8)[phase]
        value = rng.getrandbits(16)
        dut.wr_en.value = int(wr)
        dut.rd_en.value = int(rd)
        dut.wr_data.value = value
        await Timer(1, unit="ns")
        assert int(dut.empty.value) == (not model)
        assert int(dut.full.value) == (len(model) == DEPTH)
        assert int(dut.count.value) == len(model)
        if model:
            assert int(dut.rd_data.value) == model[0], f"cycle {cycle}"
        expect_overflow = wr and len(model) == DEPTH and not (rd and model)
        assert int(dut.overflow.value) == expect_overflow
        overflows += expect_overflow
        full_rw += wr and rd and len(model) == DEPTH
        took = rd and bool(model)
        if wr and not expect_overflow:
            model.append(value)
        if took:
            model.popleft()
        await FallingEdge(dut.clk)
    assert overflows > 10 and full_rw > 5, "the full cases were exercised"


def test_fifo_sync() -> None:
    run("fifo_sync", __file__, {"WIDTH": 16, "DEPTH": DEPTH})
