"""cocotb tests for eth_tx_gearbox."""

from __future__ import annotations

import random
from typing import Any

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, Timer

from tb.lib.baser import bits_from_words, blocks_of
from tb.runner import run


@cocotb.test()
async def blocks_leave_in_order_and_ready_drops_1_in_33(dut: Any) -> None:
    Clock(dut.clk, 6.206, unit="ns").start()
    dut.rst.value = 1
    await FallingEdge(dut.clk)
    dut.rst.value = 0
    rng = random.Random(1)
    sent: list[tuple[int, int]] = []
    words: list[int] = []
    ready_trace: list[int] = []
    taken_at: list[int] = []
    for cycle in range(1000):
        header, payload = rng.choice((0b01, 0b10)), rng.getrandbits(64)
        dut.in_header.value = header
        dut.in_payload.value = payload
        await Timer(1, unit="ns")
        ready = int(dut.in_ready.value)
        ready_trace.append(ready)
        if ready:
            sent.append((header, payload))
            taken_at.append(cycle)
        await FallingEdge(dut.clk)
        words.append(int(dut.out_data.value))
    got = blocks_of(bits_from_words(words))
    assert got[: len(sent) - 2] == sent[: len(sent) - 2]
    assert ready_trace[66:99].count(0) == 1, "in_ready is low exactly once in 33 cycles"
    # A block taken in cycle t starts in the word registered at the end of cycle t.
    for n, cycle in enumerate(taken_at[:200]):
        assert (66 * n) // 64 == cycle, f"block {n} taken in cycle {cycle}"


def test_eth_tx_gearbox() -> None:
    run("eth_tx_gearbox", __file__)
