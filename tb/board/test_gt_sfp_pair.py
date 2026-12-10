"""cocotb tests for gt_sfp_pair: done and error reporting with and without the transceiver buffers.

The transceiver IP and the BUFG_GTs are port stubs here, so the tests drive the IP's outputs and the
RX user-clock-active flags directly and check what the wrapper derives from them; the transceivers
themselves are tested on the board.
"""

from __future__ import annotations

from typing import Any

import cocotb
import pytest
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, Timer

from tb.runner import BOARD_STUBS, run

SYNC_CYCLES = 4  # 2-flop synchroniser + combining register, plus one for the sampling edge


async def _start(dut: Any, ip: Any) -> None:
    Clock(dut.freerun_clk, 10, unit="ns").start()
    ip.rxpmaresetdone_out.value = 0b11
    ip.gtwiz_userclk_tx_active_out.value = 1
    ip.gtwiz_reset_tx_done_out.value = 0
    ip.gtwiz_reset_rx_done_out.value = 0
    # Verilator does not clock internal flops from VPI writes, so mark both recovered clocks as
    # running directly instead of toggling the stubbed BUFG_GT outputs.
    for g in range(2):
        dut.g_rx_userclk[g].active_sr.value = 0b11
    await ClockCycles(dut.freerun_clk, SYNC_CYCLES)


async def _after_sync(dut: Any) -> None:
    await ClockCycles(dut.freerun_clk, SYNC_CYCLES)


@cocotb.test()
async def buffered_done_follows_the_reset_controller(dut: Any) -> None:
    ip = dut.g_buf.ip_i
    await _start(dut, ip)
    assert int(ip.gtwiz_userclk_rx_active_in.value) == 1, "both RX user clocks run"
    assert int(dut.tx_done.value) == 0
    assert int(dut.rx_done.value) == 0
    ip.gtwiz_reset_tx_done_out.value = 1
    await _after_sync(dut)
    assert int(dut.tx_done.value) == 1
    assert int(dut.rx_done.value) == 0
    ip.gtwiz_reset_rx_done_out.value = 1
    await _after_sync(dut)
    assert int(dut.rx_done.value) == 0b11
    assert int(dut.align_error.value) == 0
    ip.gtwiz_reset_tx_done_out.value = 0
    await _after_sync(dut)
    assert int(dut.tx_done.value) == 0, "follows the reset controller back down"


@cocotb.test()
async def bypassed_done_waits_for_alignment(dut: Any) -> None:
    ip = dut.g_byp.ip_i
    ip.gtwiz_buffbypass_tx_done_out.value = 0
    ip.gtwiz_buffbypass_rx_done_out.value = 0
    await _start(dut, ip)
    assert int(ip.gtwiz_userclk_rx_active_in.value) == 0b11, "per-channel RX clock active"
    ip.gtwiz_reset_tx_done_out.value = 1
    ip.gtwiz_reset_rx_done_out.value = 1
    await _after_sync(dut)
    assert int(dut.tx_done.value) == 0, "TX not ready before phase alignment"
    assert int(dut.rx_done.value) == 0, "RX not ready before phase alignment"
    ip.gtwiz_buffbypass_tx_done_out.value = 1
    ip.gtwiz_buffbypass_rx_done_out.value = 0b10
    await _after_sync(dut)
    assert int(dut.tx_done.value) == 1
    assert int(dut.rx_done.value) == 0b10, "each RX channel is ready on its own alignment"
    ip.gtwiz_reset_rx_done_out.value = 0
    await _after_sync(dut)
    assert int(dut.rx_done.value) == 0, "and only after the reset controller is done"


@cocotb.test()
async def bypassed_alignment_errors_and_resets(dut: Any) -> None:
    ip = dut.g_byp.ip_i
    ip.gtwiz_userclk_tx_active_out.value = 0
    for g in range(2):
        dut.g_rx_userclk[g].active_sr.value = 0
    await Timer(1, unit="ns")
    assert int(ip.gtwiz_buffbypass_tx_reset_in.value) == 1, "TX alignment held in reset"
    assert int(ip.gtwiz_buffbypass_rx_reset_in.value) == 0b11, "RX alignment held in reset"
    await _start(dut, ip)
    assert int(ip.gtwiz_buffbypass_tx_reset_in.value) == 0, "released once the TX clock runs"
    assert int(ip.gtwiz_buffbypass_rx_reset_in.value) == 0, "released once the RX clocks run"
    for tx_err, rx_err in [(1, 0b00), (0, 0b01), (0, 0b10), (1, 0b11)]:
        ip.gtwiz_buffbypass_tx_error_out.value = tx_err
        ip.gtwiz_buffbypass_rx_error_out.value = rx_err
        await Timer(1, unit="ns")
        assert int(dut.align_error.value) == (rx_err << 1) | tx_err


@pytest.mark.parametrize(("bypass", "tests"), [(0, "buffered_.*"), (1, "bypassed_.*")])
def test_gt_sfp_pair(bypass: int, tests: str) -> None:
    run(
        "gt_sfp_pair",
        __file__,
        {"BUFFER_BYPASS": bypass},
        extra_sources=list(BOARD_STUBS),
        test_filter=tests,
    )
