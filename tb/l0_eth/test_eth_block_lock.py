"""cocotb tests for eth_block_lock, driven by a bit-exact Python gearbox that obeys slip."""

from __future__ import annotations

import random
from typing import Any

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge

from tb.lib.baser import SYNC_CTRL, SYNC_DATA
from tb.runner import run


class HeaderStream:
    """Sync headers seen at a bit pointer into a valid block stream; slip moves the pointer by 1."""

    def __init__(self, rng: random.Random, offset: int) -> None:
        self.rng = rng
        self.bits: list[int] = []
        self.ptr = offset

    def _extend(self) -> None:
        header = self.rng.choice((SYNC_DATA, SYNC_CTRL))
        self.bits += [header & 1, header >> 1] + [self.rng.getrandbits(1) for _ in range(64)]

    def next_header(self, slip: bool) -> int:
        if slip:
            self.ptr += 1
        while len(self.bits) < self.ptr + 66:
            self._extend()
        header = self.bits[self.ptr] | self.bits[self.ptr + 1] << 1
        self.ptr += 66
        return header


async def _reset(dut: Any) -> None:
    dut.rst.value = 1
    dut.valid.value = 0
    dut.header.value = 0
    await FallingEdge(dut.clk)
    await FallingEdge(dut.clk)
    dut.rst.value = 0


async def _run_link(dut: Any, stream: HeaderStream, cycles: int) -> int:
    """Run until locked or `cycles` pass; return the cycle count at lock (or -1)."""
    slip = False
    for cycle in range(cycles):
        dut.header.value = stream.next_header(slip)
        dut.valid.value = 1
        await FallingEdge(dut.clk)
        slip = bool(int(dut.slip.value))
        if int(dut.locked.value):
            return cycle
    return -1


@cocotb.test()
async def locks_from_every_bit_offset(dut: Any) -> None:
    Clock(dut.clk, 6.206, unit="ns").start()
    worst = 0
    for offset in range(66):
        await _reset(dut)
        stream = HeaderStream(random.Random(offset), offset)
        locked_at = await _run_link(dut, stream, 2000)
        assert locked_at >= 0, f"no lock from bit offset {offset}"
        worst = max(worst, locked_at)
    dut._log.info("worst-case lock time: %d cycles", worst)


@cocotb.test()
async def lock_survives_15_errors_and_drops_at_16(dut: Any) -> None:
    Clock(dut.clk, 6.206, unit="ns").start()
    await _reset(dut)
    stream = HeaderStream(random.Random(99), 0)
    assert await _run_link(dut, stream, 200) >= 0
    for bad_count, expect_locked in ((15, True), (16, False)):
        # Align to a fresh 64-header window, then put bad_count invalid headers in it.
        await _reset(dut)
        assert await _run_link(dut, stream, 200) >= 0
        for i in range(64):
            dut.header.value = 0b11 if i < bad_count else SYNC_DATA
            dut.valid.value = 1
            await FallingEdge(dut.clk)
        dut.valid.value = 0
        await FallingEdge(dut.clk)
        assert bool(int(dut.locked.value)) == expect_locked, f"{bad_count} errors in a window"


@cocotb.test()
async def invalid_cycles_change_nothing(dut: Any) -> None:
    Clock(dut.clk, 6.206, unit="ns").start()
    await _reset(dut)
    dut.header.value = 0b00
    dut.valid.value = 0
    for _ in range(100):
        await FallingEdge(dut.clk)
        assert not int(dut.slip.value) and not int(dut.locked.value)


def test_eth_block_lock() -> None:
    run("eth_block_lock", __file__)
