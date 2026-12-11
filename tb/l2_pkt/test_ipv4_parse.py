"""cocotb tests for ipv4_parse against the model (tb/lib/l2l4.py), itself checked against scapy:
options, fragments, bad checksums, headers cut short or too long for the window."""

from __future__ import annotations

import random
from typing import Any

import cocotb
from cocotb.triggers import Timer

from tb.lib.l2l4 import IPV4, cases, parse, raw_header_sum, unpack, window
from tb.runner import run


@cocotb.test()
async def headers_of_every_kind_at_every_length(dut: Any) -> None:
    rng = random.Random(2)
    seen = {"valid": 0, "csum_bad": 0, "options": 0, "fragment": 0}
    for frame, n in cases(rng, 2000):
        want = parse(frame, n)
        l3 = want.eth.get("l3_off", 14)
        dut.win.value = window(frame, n, rng)
        dut.nbytes.value = n
        dut.l3_valid.value = int(want.eth_valid and want.eth["ethertype"] == 0x0800)
        dut.l3_off.value = l3
        dut.hdr_sum.value = raw_header_sum(
            frame.ljust(l3 + 64, b"\0"), l3
        )  # as hdr_parse_l2l4 adds it
        await Timer(1, unit="ns")
        assert bool(int(dut.valid.value)) == want.ipv4_valid, (frame.hex(), n)
        if want.ipv4_valid:
            assert unpack(int(dut.hdr.value), IPV4) == want.ipv4, frame.hex()
            seen["valid"] += 1
            seen["csum_bad"] += not want.ipv4["csum_ok"]
            seen["options"] += want.ipv4["ihl"] > 5
            seen["fragment"] += want.ipv4["fragment"]
    assert min(seen.values()) >= 20, seen


def test_ipv4_parse() -> None:
    run("ipv4_parse", __file__)
