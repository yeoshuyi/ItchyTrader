"""cocotb tests for eth_ll_test_port: the generator's frames come back intact over a serial loop."""

from __future__ import annotations

import random
from typing import Any

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, RisingEdge

from tb.runner import run


async def _loop(dut: Any, offset: int, corrupt_every: int) -> None:
    """Serial loopback with a bit offset; optionally flips one bit every `corrupt_every` words."""
    width, pending, count, n = 64, 0, offset, 0
    while True:
        await RisingEdge(dut.clk)
        pending |= int(dut.serdes_tx_data.value) << count
        word = pending & ((1 << width) - 1)
        n += 1
        if corrupt_every and n % corrupt_every == 0:
            word ^= 1 << 40
        dut.serdes_rx_data.value = word
        pending >>= width


async def _setup(dut: Any, offset: int, corrupt_every: int = 0) -> None:
    Clock(dut.clk, 6206, unit="ps").start()
    Clock(dut.rx_clk, 6206, unit="ps").start()
    dut.serdes_rx_data.value = 0
    dut.gen_enable.value = 0
    dut.gen_len.value = 60
    dut.rst.value = 1
    dut.rx_rst.value = 1
    cocotb.start_soon(_loop(dut, offset, corrupt_every))
    await ClockCycles(dut.clk, 4)
    dut.rst.value = 0
    dut.rx_rst.value = 0
    for _ in range(3000):
        await RisingEdge(dut.clk)
        if int(dut.block_lock.value):
            return
    raise AssertionError("no block lock")


async def _traffic(dut: Any, length: int, cycles: int) -> tuple[int, int, int, int]:
    before = [int(getattr(dut, s).value) for s in ("tx_frames", "rx_ok", "rx_bad", "rx_seq_err")]
    dut.gen_len.value = length
    dut.gen_enable.value = 1
    await ClockCycles(dut.clk, cycles)
    dut.gen_enable.value = 0
    await ClockCycles(dut.clk, 200)
    after = [int(getattr(dut, s).value) for s in ("tx_frames", "rx_ok", "rx_bad", "rx_seq_err")]
    tx, ok, bad, seq = (a - b for a, b in zip(after, before, strict=True))
    return tx, ok, bad, seq


@cocotb.test()
async def every_generated_frame_arrives_good(dut: Any) -> None:
    await _setup(dut, random.Random(1).randint(0, 63))
    for length in (60, 61, 64, 67, 1514):
        tx, ok, bad, seq = await _traffic(dut, length, 3000)
        assert tx > 0 and ok == tx and bad == 0 and seq == 0, (length, tx, ok, bad, seq)
    assert not int(dut.cdc_overflow.value)


@cocotb.test()
async def corrupted_frames_count_as_bad(dut: Any) -> None:
    await _setup(dut, 5, corrupt_every=997)
    tx, ok, bad, _ = await _traffic(dut, 200, 5000)
    assert bad > 0 and ok + bad <= tx and ok > 0


def test_eth_ll_test_port() -> None:
    run("eth_ll_test_port", __file__)
