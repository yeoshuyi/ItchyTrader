"""cocotb tests for ram_dp: written in one clock, read back in another."""

from __future__ import annotations

import random
from typing import Any

import cocotb
import pytest
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge

from tb.runner import run

DEPTH = 64


@cocotb.test()
async def reads_what_was_written(dut: Any) -> None:
    rng = random.Random(1)
    Clock(dut.wr_clk, 10, unit="ns").start()
    Clock(dut.rd_clk, 6, unit="ns").start()
    dut.wr_en.value = 0
    dut.rd_en.value = 0
    model: dict[int, int] = {}
    for _ in range(300):
        await FallingEdge(dut.wr_clk)
        addr, value = rng.randrange(DEPTH), rng.getrandbits(40)
        dut.wr_en.value, dut.wr_addr.value, dut.wr_data.value = 1, addr, value
        model[addr] = value
    await FallingEdge(dut.wr_clk)
    dut.wr_en.value = 0
    await ClockCycles(dut.rd_clk, 2)
    for addr, value in model.items():
        await FallingEdge(dut.rd_clk)
        dut.rd_en.value, dut.rd_addr.value = 1, addr
        await RisingEdge(dut.rd_clk)
        await FallingEdge(dut.rd_clk)
        dut.rd_en.value = 0
        assert int(dut.rd_data.value) == value, f"address {addr}"


@pytest.mark.parametrize("block", [1, 0])
def test_ram_dp(block: int) -> None:
    run("ram_dp", __file__, {"W": 40, "DEPTH": DEPTH, "BLOCK": block}, tag=f"block{block}")
