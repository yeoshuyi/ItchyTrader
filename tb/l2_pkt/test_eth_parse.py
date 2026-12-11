"""cocotb tests for eth_parse against the model (tb/lib/l2l4.py), itself checked against scapy."""

from __future__ import annotations

import random
from typing import Any

import cocotb
from cocotb.triggers import Timer

from tb.lib.l2l4 import ETH, cases, parse, unpack, window
from tb.runner import run


@cocotb.test()
async def headers_of_every_kind_at_every_length(dut: Any) -> None:
    rng = random.Random(1)
    for frame, n in cases(rng, 1500):
        dut.win.value = window(frame, n, rng)
        dut.nbytes.value = n
        await Timer(1, unit="ns")
        want = parse(frame, n)
        assert bool(int(dut.valid.value)) == want.eth_valid, (frame.hex(), n)
        if want.eth_valid:
            assert unpack(int(dut.hdr.value), ETH) == want.eth, frame.hex()


def test_eth_parse() -> None:
    run("eth_parse", __file__)
