"""cocotb tests for cdc_hold_bus: a held value appears in the destination clock 2-3 cycles later."""

from __future__ import annotations

import random
from typing import Any

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, RisingEdge, Timer

from tb.runner import run


@cocotb.test()
async def held_values_cross(dut: Any) -> None:
    Clock(dut.dst_clk, 6, unit="ns").start()
    rng = random.Random(4)
    dut.d.value = 0
    await ClockCycles(dut.dst_clk, 4)
    for _ in range(50):
        value = rng.getrandbits(16)
        await Timer(rng.randrange(1, 6), unit="ns")  # change at any phase of dst_clk
        dut.d.value = value
        edges = 0
        while int(dut.q.value) != value:
            await RisingEdge(dut.dst_clk)
            await Timer(1, unit="ns")
            edges += 1
            assert edges <= 3, "q follows within 3 destination edges"
        assert edges >= 2, "two flops between d and q"
        await ClockCycles(dut.dst_clk, 3)
        assert int(dut.q.value) == value, "and stays"


def test_cdc_hold_bus() -> None:
    run("cdc_hold_bus", __file__, {"W": 16})
