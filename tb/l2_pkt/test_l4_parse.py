"""cocotb tests for l4_parse against the model (tb/lib/l2l4.py), itself checked against scapy:
UDP, TCP with options, other protocols, fragments, headers cut short or too long for the window."""

from __future__ import annotations

import random
from typing import Any

import cocotb
from cocotb.triggers import Timer

from tb.lib.l2l4 import L4, cases, parse, unpack, window
from tb.runner import run


@cocotb.test()
async def headers_of_every_kind_at_every_length(dut: Any) -> None:
    rng = random.Random(3)
    seen = {"udp": 0, "tcp": 0, "tcp_options": 0}
    for frame, n in cases(rng, 2000):
        want = parse(frame, n)
        ip = want.ipv4
        dut.win.value = window(frame, n, rng)
        dut.nbytes.value = n
        dut.l4_valid.value = int(want.ipv4_valid and not ip["fragment"])
        dut.proto.value = ip.get("proto", rng.randrange(256))
        dut.l4_off.value = ip.get("l4_off", rng.randrange(34, 80))
        await Timer(1, unit="ns")
        assert bool(int(dut.valid.value)) == want.l4_valid, (frame.hex(), n)
        if want.l4_valid:
            assert unpack(int(dut.hdr.value), L4) == {**unpack(0, L4), **want.l4}, frame.hex()
            seen["udp"] += want.l4["udp"]
            seen["tcp"] += want.l4["tcp"]
            seen["tcp_options"] += want.l4.get("data_off", 0) > 5
    assert min(seen.values()) >= 20, seen


def test_l4_parse() -> None:
    run("l4_parse", __file__)
