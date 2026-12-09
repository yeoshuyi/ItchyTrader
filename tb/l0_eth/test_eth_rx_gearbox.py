"""cocotb tests for eth_rx_gearbox."""

from __future__ import annotations

import itertools
import random
from typing import Any

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge

from tb.lib.baser import SYNC_CTRL, SYNC_DATA, Block, bits_of
from tb.runner import run


def _random_blocks(rng: random.Random, n: int) -> list[Block]:
    return [(rng.choice((SYNC_DATA, SYNC_CTRL)), rng.getrandbits(64)) for _ in range(n)]


def _blocks_from_bits(bits: list[int]) -> list[Block]:
    out = []
    for i in range(0, len(bits) - 65, 66):
        chunk = bits[i : i + 66]
        header = chunk[0] | chunk[1] << 1
        payload = sum(b << k for k, b in enumerate(chunk[2:]))
        out.append((header, payload))
    return out


async def _reset(dut: Any) -> None:
    Clock(dut.clk, 6.206, unit="ns").start()
    dut.rst.value = 1
    dut.slip.value = 0
    dut.in_data.value = 0
    await FallingEdge(dut.clk)
    await FallingEdge(dut.clk)
    dut.rst.value = 0


async def _drive(
    dut: Any, bits: list[int], slips: frozenset[int] = frozenset()
) -> tuple[list[Block], list[int]]:
    """Drive `bits` as 64-bit words; return the output blocks and the cycles at which each came."""
    blocks: list[Block] = []
    valid_cycles: list[int] = []
    words = [
        sum(b << k for k, b in enumerate(bits[i : i + 64])) for i in range(0, len(bits) - 63, 64)
    ]
    for cycle, word in enumerate(words):
        dut.in_data.value = word
        dut.slip.value = int(cycle in slips)
        await FallingEdge(dut.clk)
        if int(dut.out_valid.value):
            blocks.append((int(dut.out_header.value), int(dut.out_payload.value)))
            valid_cycles.append(cycle)
    dut.slip.value = 0
    return blocks, valid_cycles


@cocotb.test()
async def blocks_come_out_in_order_32_of_33_cycles(dut: Any) -> None:
    await _reset(dut)
    sent = _random_blocks(random.Random(1), 400)
    got, cycles = await _drive(dut, list(bits_of(sent)))
    assert got == sent[: len(got)] and len(got) >= 380
    gaps = [b - a for a, b in itertools.pairwise(cycles)]
    assert set(gaps) <= {1, 2}, "never more than one empty cycle in a row"
    window = [c for c in cycles if 100 <= c < 133]
    assert len(window) == 32, "exactly 32 blocks in any 33 cycles"


@cocotb.test()
async def output_follows_the_completing_word_by_one_cycle(dut: Any) -> None:
    await _reset(dut)
    sent = _random_blocks(random.Random(2), 40)
    got, cycles = await _drive(dut, list(bits_of(sent)))
    # Block n ends at bit 66n+65, which arrives in word (66n+65)//64; it is valid after that edge.
    for n, cycle in enumerate(cycles):
        assert cycle == (66 * n + 65) // 64, f"block {n} late or early"
    assert got == sent[: len(got)]


@cocotb.test()
async def slip_drops_exactly_one_bit(dut: Any) -> None:
    await _reset(dut)
    sent = _random_blocks(random.Random(3), 200)
    bits = list(bits_of(sent))
    slip_cycle = 50
    got, cycles = await _drive(dut, bits, frozenset({slip_cycle}))
    before = sum(1 for c in cycles if c < slip_cycle)
    dropped = 66 * before  # the oldest unconsumed bit is dropped on the slip cycle
    expected = _blocks_from_bits(bits[:dropped] + bits[dropped + 1 :])
    assert got[:before] == sent[:before]
    assert got == expected[: len(got)]


@cocotb.test()
async def reset_mid_stream_restarts_alignment(dut: Any) -> None:
    await _reset(dut)
    sent = _random_blocks(random.Random(4), 100)
    await _drive(dut, list(bits_of(sent))[:3000])
    dut.rst.value = 1
    await FallingEdge(dut.clk)
    assert not int(dut.out_valid.value)
    dut.rst.value = 0
    got, _ = await _drive(dut, list(bits_of(sent)))
    assert got == sent[: len(got)]


def test_eth_rx_gearbox() -> None:
    run("eth_rx_gearbox", __file__)
