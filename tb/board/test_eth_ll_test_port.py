"""cocotb tests for eth_ll_test_port: the generator's frames come back intact over a serial loop."""

from __future__ import annotations

import random
from typing import Any

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, RisingEdge

from tb.runner import run

# tx_started -> rx_sof with the testbench loop, over bit offsets (see fabric_loop_latency).
FABRIC_LOOP_CYCLES = {8, 9, 10}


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
    dut.inj_sel.value = 0
    dut.inj_tvalid.value = 0
    dut.inj_tdata.value = 0
    dut.inj_tkeep.value = 0
    dut.inj_tlast.value = 0
    dut.inj_tuser.value = 0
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


async def _loop_cycles(dut: Any, cycles: int) -> list[int]:
    """Cycles from each tx_started to the matching rx_sof while the generator runs."""
    sent: list[int] = []
    gaps: list[int] = []
    dut.gen_len.value = 60
    dut.gen_enable.value = 1
    for cycle in range(cycles):
        await RisingEdge(dut.clk)
        if int(dut.tx_started.value):
            sent.append(cycle)
        if int(dut.rx_sof.value):
            gaps.append(cycle - sent.pop(0))
    dut.gen_enable.value = 0
    await ClockCycles(dut.clk, 200)
    return gaps


@cocotb.test()
async def fabric_loop_latency(dut: Any) -> None:
    """tx_started to rx_sof through a loop with one cycle of wire and a bit offset.

    On the board the transceivers replace the loop, so their latency is the measured loop minus
    this fabric part.
    """
    seen: set[int] = set()
    for offset in (0, 1, 13, 31, 32, 47, 63):
        await _setup(dut, offset)
        gaps = await _loop_cycles(dut, 1500)
        assert len(gaps) > 50
        seen |= set(gaps)
        dut._log.info("bit offset %d: tx_started -> rx_sof %s cycles", offset, sorted(set(gaps)))
    assert seen == FABRIC_LOOP_CYCLES, f"fabric loop took {sorted(seen)} cycles"


@cocotb.test()
async def injected_frames_replace_the_generator(dut: Any) -> None:
    await _setup(dut, 9)
    frame = bytes(64)
    dut.inj_sel.value = 1
    before = int(dut.rx_bad.value)
    for _ in range(3):
        for i in range(0, len(frame), 8):
            dut.inj_tdata.value = int.from_bytes(frame[i : i + 8], "little")
            dut.inj_tkeep.value = 0xFF
            dut.inj_tlast.value = int(i + 8 == len(frame))
            dut.inj_tvalid.value = 1
            await RisingEdge(dut.clk)
            while not int(dut.inj_tready.value):
                await RisingEdge(dut.clk)
        dut.inj_tvalid.value = 0
        await ClockCycles(dut.clk, 20)
    await ClockCycles(dut.clk, 200)
    # The checker wants generator frames, so injected ones arrive intact but count as bad content.
    assert int(dut.rx_bad.value) - before == 3
    assert int(dut.tx_frames.value) == 0, "the generator sent nothing"


def test_eth_ll_test_port() -> None:
    run("eth_ll_test_port", __file__)
