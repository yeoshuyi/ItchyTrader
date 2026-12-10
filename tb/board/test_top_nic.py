"""Smoke test for top_nic: it elaborates with the Xilinx port stubs and its system clock runs.

The transceivers and the JTAG-to-AXI master are IP cores without simulation models here; the
datapath behind them is tested in tb/nic/test_nic_core.py (a pcap round trip) and on the board.
"""

from __future__ import annotations

from typing import Any

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, Timer

from tb.runner import BOARD_STUBS, run


@cocotb.test()
async def power_on_reset_releases_and_heartbeat_counts(dut: Any) -> None:
    Clock(dut.clk_100m_p, 10, unit="ns").start()
    await Timer(1, unit="ns")
    assert int(dut.rst.value), "held in power-on reset at start"
    await ClockCycles(dut.clk_100m_p, 20)
    assert not int(dut.rst.value), "power-on reset releases after 16 cycles"
    before = int(dut.div.value)
    await ClockCycles(dut.clk_100m_p, 100)
    assert int(dut.div.value) - before == 100


def test_top_nic() -> None:
    run("top_nic", __file__, extra_sources=list(BOARD_STUBS))
