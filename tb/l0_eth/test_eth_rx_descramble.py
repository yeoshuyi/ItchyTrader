"""cocotb tests for eth_rx_descramble, against the clause 49 scrambler model."""

from __future__ import annotations

import random
from typing import Any

import cocotb
import pytest
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, Timer

from tb.lib.baser import Descrambler, Scrambler
from tb.runner import run


async def _apply(dut: Any, header: int, payload: int, en: bool) -> tuple[int, int]:
    """Present one input for a cycle and return the output that belongs to it.

    OUT_REG = 0: the output a moment after the input settles, in the same cycle.
    OUT_REG = 1: the output after the next rising edge.
    """
    dut.in_header.value = header
    dut.in_payload.value = payload
    dut.en.value = int(en)
    if int(dut.OUT_REG.value):
        await FallingEdge(dut.clk)
        return int(dut.out_header.value), int(dut.out_payload.value)
    await Timer(1, unit="ns")
    out = int(dut.out_header.value), int(dut.out_payload.value)
    await FallingEdge(dut.clk)
    return out


@cocotb.test()
async def matches_the_model_cycle_for_cycle_with_random_enables(dut: Any) -> None:
    Clock(dut.clk, 6.206, unit="ns").start()
    await FallingEdge(dut.clk)
    rng = random.Random(6)
    model = Descrambler()  # the RTL state also starts at zero
    last: tuple[int, int] | None = None
    for _ in range(500):
        en = rng.random() < 0.8
        header, payload = rng.choice((0b01, 0b10)), rng.getrandbits(64)
        out = await _apply(dut, header, payload, en)
        if en:
            last = (header, model(payload))
            assert out == last
        elif int(dut.OUT_REG.value) and last is not None:
            assert out == last, "the registered output holds while en is low"


@cocotb.test()
async def recovers_the_plaintext_after_one_block(dut: Any) -> None:
    Clock(dut.clk, 6.206, unit="ns").start()
    await FallingEdge(dut.clk)
    rng = random.Random(7)
    scramble = Scrambler(rng.getrandbits(58))  # unknown to the receiver
    for n in range(200):
        plain = rng.getrandbits(64)
        _, out = await _apply(dut, 0b10, scramble(plain), True)
        if n > 0:
            assert out == plain, f"block {n} not recovered"


@pytest.mark.parametrize("out_reg", [0, 1])
def test_eth_rx_descramble(out_reg: int) -> None:
    run("eth_rx_descramble", __file__, {"OUT_REG": out_reg})
