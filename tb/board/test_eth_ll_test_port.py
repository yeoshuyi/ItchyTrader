"""cocotb tests for eth_ll_test_port: the generator's frames come back intact over a serial loop."""

from __future__ import annotations

import random
from typing import Any

import cocotb
from cocotb.clock import Clock
from cocotb.task import Task
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge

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


class Port:
    """The clocks and the serial loop for one test; reset() restarts the loop at a new offset."""

    def __init__(self, dut: Any) -> None:
        self.dut = dut
        self.loop: Task[None] | None = None
        Clock(dut.clk, 6206, unit="ps").start()
        Clock(dut.rx_clk, 6206, unit="ps").start()

    async def reset(self, offset: int, corrupt_every: int = 0) -> None:
        dut = self.dut
        if self.loop is not None:
            self.loop.cancel()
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
        self.loop = cocotb.start_soon(_loop(dut, offset, corrupt_every))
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
    await Port(dut).reset(random.Random(1).randint(0, 63))
    for length in (60, 61, 64, 67, 1514):
        tx, ok, bad, seq = await _traffic(dut, length, 3000)
        assert tx > 0 and ok == tx and bad == 0 and seq == 0, (length, tx, ok, bad, seq)
    assert not int(dut.cdc_overflow.value)


@cocotb.test()
async def corrupted_frames_count_as_bad(dut: Any) -> None:
    await Port(dut).reset(5, corrupt_every=997)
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
    port = Port(dut)
    for offset in (0, 1, 13, 31, 32, 47, 63):
        await port.reset(offset)
        gaps = await _loop_cycles(dut, 1500)
        assert len(gaps) > 50
        seen |= set(gaps)
        dut._log.info("bit offset %d: tx_started -> rx_sof %s cycles", offset, sorted(set(gaps)))
    assert seen == FABRIC_LOOP_CYCLES, f"fabric loop took {sorted(seen)} cycles"


async def _checked_frames(dut: Any, frames: list[tuple[bytes, bool]]) -> None:
    """Collect what reaches the checker: frame bytes (FCS removed) and tuser."""
    current = b""
    while True:
        await FallingEdge(dut.clk)
        if int(dut.chk_tvalid.value):
            keep = int(dut.chk_tkeep.value)
            data = int(dut.chk_tdata.value).to_bytes(8, "little")
            current += bytes(b for i, b in enumerate(data) if keep >> i & 1)
            if int(dut.chk_tlast.value):
                frames.append((current, bool(int(dut.chk_tuser.value))))
                current = b""


@cocotb.test()
async def injected_frames_replace_the_generator(dut: Any) -> None:
    await Port(dut).reset(9)
    rng = random.Random(2)
    sent = [bytes(rng.getrandbits(8) for _ in range(n)) for n in (64, 61, 300)]
    received: list[tuple[bytes, bool]] = []
    cocotb.start_soon(_checked_frames(dut, received))
    dut.inj_sel.value = 1
    before = int(dut.rx_bad.value)
    for frame in sent:
        for i in range(0, len(frame), 8):
            beat = frame[i : i + 8]
            dut.inj_tdata.value = int.from_bytes(beat.ljust(8, b"\0"), "little")
            dut.inj_tkeep.value = (1 << len(beat)) - 1
            dut.inj_tlast.value = int(i + 8 >= len(frame))
            dut.inj_tvalid.value = 1
            await RisingEdge(dut.clk)
            while not int(dut.inj_tready.value):
                await RisingEdge(dut.clk)
        dut.inj_tvalid.value = 0
        await ClockCycles(dut.clk, 20)
    await ClockCycles(dut.clk, 200)
    assert received == [(f, False) for f in sent], "injected frames arrive intact, FCS good"
    # The checker wants generator frames, so the injected ones count as bad content.
    assert int(dut.rx_bad.value) - before == len(sent)
    assert int(dut.tx_frames.value) == 0, "the generator sent nothing"


def test_eth_ll_test_port() -> None:
    run("eth_ll_test_port", __file__)
