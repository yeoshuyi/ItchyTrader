"""cocotb tests for eth_tx_scramble against the clause 49 scrambler model."""

from __future__ import annotations

import random
from typing import Any

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge

from tb.lib.baser import Descrambler, Scrambler
from tb.runner import run


async def _reset(dut: Any) -> None:
    Clock(dut.clk, 6.206, unit="ns").start()
    dut.rst.value = 1
    dut.en.value = 0
    await FallingEdge(dut.clk)
    dut.rst.value = 0


@cocotb.test()
async def matches_the_model_and_holds_when_disabled(dut: Any) -> None:
    await _reset(dut)
    rng = random.Random(1)
    model = Scrambler()  # reset state: all ones
    last = (int(dut.out_header.value), int(dut.out_payload.value))
    for _ in range(600):
        en = rng.random() < 0.9
        header, payload = rng.choice((0b01, 0b10)), rng.getrandbits(64)
        dut.en.value = int(en)
        dut.in_header.value = header
        dut.in_payload.value = payload
        await FallingEdge(dut.clk)
        out = (int(dut.out_header.value), int(dut.out_payload.value))
        if en:
            last = (header, model(payload))
        assert out == last, "registered one cycle after en, held while en is low"


@cocotb.test()
async def a_descrambler_recovers_the_input(dut: Any) -> None:
    await _reset(dut)
    rng = random.Random(2)
    descramble = Descrambler()
    dut.en.value = 1
    for n in range(300):
        plain = rng.getrandbits(64)
        dut.in_header.value = 0b10
        dut.in_payload.value = plain
        await FallingEdge(dut.clk)
        got = descramble(int(dut.out_payload.value))
        if n > 0:
            assert got == plain


def test_eth_tx_scramble() -> None:
    run("eth_tx_scramble", __file__)
