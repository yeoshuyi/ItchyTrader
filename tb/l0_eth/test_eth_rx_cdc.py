"""cocotb tests for eth_rx_cdc at offset clocks."""

from __future__ import annotations

import random
from collections import Counter
from typing import Any

import cocotb
import pytest
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge

from tb.runner import run

WR_PS = 6206  # 161.13 MHz


def _even(ps: int) -> int:
    """cocotb clocks need an even period."""
    return ps + (ps & 1)


class Bench:
    """Writes blocks in a gearbox-like pattern and checks what the read side consumes."""

    def __init__(self, dut: Any, rd_ps: int, seed: int) -> None:
        self.dut = dut
        self.rng = random.Random(seed)
        self.rd_edges = 0
        self.sent: list[tuple[int, int, int]] = []  # (header, payload, rd edges seen at write)
        self.got: list[tuple[int, int]] = []
        self.latency: Counter[int] = Counter()
        Clock(dut.wr_clk, WR_PS, unit="ps").start()
        Clock(dut.rd_clk, _even(rd_ps), unit="ps").start()
        dut.wr_rst.value = 0
        dut.rd_rst.value = 0
        dut.wr_valid.value = 0
        cocotb.start_soon(self._count_rd_edges())
        cocotb.start_soon(self._reader())

    async def _count_rd_edges(self) -> None:
        while True:
            await RisingEdge(self.dut.rd_clk)
            self.rd_edges += 1

    async def _reader(self) -> None:
        d = self.dut
        while True:
            await FallingEdge(d.rd_clk)
            if int(d.rd_valid.value):
                block = (int(d.rd_header.value), int(d.rd_payload.value))
                index = len(self.got)
                self.got.append(block)
                if index < len(self.sent):
                    # Consumed by the register on the next rising read edge.
                    self.latency[self.rd_edges + 1 - self.sent[index][2]] += 1

    async def write(self, cycles: int, extra_gap: float = 0.0) -> None:
        """Write for `cycles` write clocks: idle 1 cycle in 33, plus random extra gaps."""
        d = self.dut
        for cycle in range(cycles):
            await FallingEdge(d.wr_clk)
            valid = cycle % 33 != 32 and self.rng.random() >= extra_gap
            d.wr_valid.value = int(valid)
            if valid:
                header, payload = self.rng.choice((0b01, 0b10)), self.rng.getrandbits(64)
                d.wr_header.value = header
                d.wr_payload.value = payload
            await RisingEdge(d.wr_clk)
            if valid and not int(d.wr_rst.value):
                self.sent.append((header, payload, self.rd_edges))
        await FallingEdge(d.wr_clk)
        d.wr_valid.value = 0


async def _offset_clock_run(dut: Any, rd_ps: int, extra_gap: float) -> Counter[int]:
    bench = Bench(dut, rd_ps, seed=rd_ps)
    await ClockCycles(dut.wr_clk, 5)
    await bench.write(20_000, extra_gap)
    await ClockCycles(dut.rd_clk, 10)
    assert [b[:2] for b in bench.sent] == bench.got, "blocks lost, duplicated or reordered"
    assert not int(dut.overflow.value)
    dut._log.info("rd %d ps: consume latency in read edges %s", rd_ps, dict(bench.latency))
    return bench.latency


@cocotb.test()
async def read_clock_1pct_faster(dut: Any) -> None:
    stages = int(dut.SYNC_STAGES.value)
    latency = await _offset_clock_run(dut, WR_PS * 99 // 100, 0.1)
    assert set(latency) <= {stages + 1, stages + 2}
    assert latency[stages + 1] > 0.9 * sum(latency.values()), "a backlog should be rare"


@cocotb.test()
async def read_clock_2pct_slower_still_keeps_up(dut: Any) -> None:
    # 32 blocks in 33 cycles is 3 % below the write clock, so even a 2 % slower read clock drains.
    stages = int(dut.SYNC_STAGES.value)
    latency = await _offset_clock_run(dut, WR_PS * 102 // 100, 0.0)
    assert max(latency) <= stages + 3


@cocotb.test()
async def read_clock_320ppm_slower(dut: Any) -> None:
    stages = int(dut.SYNC_STAGES.value)
    latency = await _offset_clock_run(dut, WR_PS + 2, 0.0)
    assert set(latency) <= {stages + 1, stages + 2}


@cocotb.test()
async def overflow_is_sticky_until_write_reset(dut: Any) -> None:
    bench = Bench(dut, WR_PS * 3, seed=1)
    await ClockCycles(dut.wr_clk, 5)
    await bench.write(400)
    assert int(dut.overflow.value), "a read clock 3x slower must overflow"
    await ClockCycles(dut.wr_clk, 50)
    assert int(dut.overflow.value), "overflow is sticky"
    dut.wr_rst.value = 1
    await ClockCycles(dut.wr_clk, 2)
    dut.wr_rst.value = 0
    await ClockCycles(dut.wr_clk, 2)
    assert not int(dut.overflow.value)


@cocotb.test()
async def read_reset_flushes_and_resumes_cleanly(dut: Any) -> None:
    bench = Bench(dut, WR_PS * 99 // 100, seed=2)
    await ClockCycles(dut.wr_clk, 5)
    await bench.write(300)
    dut.rd_rst.value = 1
    await bench.write(50)
    dut.rd_rst.value = 0
    await ClockCycles(dut.rd_clk, 10)
    bench.sent.clear()
    bench.got.clear()
    await bench.write(500)
    await ClockCycles(dut.rd_clk, 10)
    assert [b[:2] for b in bench.sent] == bench.got


@pytest.mark.parametrize(("depth", "sync_stages"), [(16, 2), (16, 1), (8, 2), (8, 1)])
def test_eth_rx_cdc(depth: int, sync_stages: int) -> None:
    run("eth_rx_cdc", __file__, {"DEPTH": depth, "SYNC_STAGES": sync_stages})
