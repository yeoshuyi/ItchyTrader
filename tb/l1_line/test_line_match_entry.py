"""cocotb tests for line_match_entry against the Python model, around real frames' fields."""

from __future__ import annotations

import random
from typing import Any

import cocotb
from cocotb.triggers import Timer

from sw.hal.match import Fields, Key, Parsed, parse
from tb.lib.frames import mixed
from tb.runner import run

WIDTHS = {"dst_mac": 48, "ethertype": 16, "ip_proto": 8, "dst_ip": 32, "dst_port": 16}


def _key(rng: random.Random, p: Parsed) -> Key:
    """A key that matches the frame on some fields and differs on some."""
    value: dict[str, int] = {}
    mask: dict[str, int] = {}
    for name, bits in WIDTHS.items():
        full = (1 << bits) - 1
        mask[name] = rng.choice([0, 0, full, full, rng.getrandbits(bits)])
        actual = getattr(p.fields, name)
        value[name] = actual if rng.random() < 0.85 else actual ^ (1 << rng.randrange(bits))
    return Key(Fields(**value), Fields(**mask), enable=rng.random() < 0.95)


@cocotb.test()
async def matches_the_model(dut: Any) -> None:
    rng = random.Random(5)
    outcomes = set()
    for _ in range(3000):
        p = parse(mixed(rng))
        if rng.random() < 0.1:  # field values with the frame's flags overridden
            p = Parsed(p.fields, rng.random() < 0.5, rng.random() < 0.5)
        key = _key(rng, p)
        dut.key.value = key.pack()
        dut.fields.value = p.fields.pack()
        dut.is_ipv4.value = int(p.is_ipv4)
        dut.has_port.value = int(p.has_port)
        await Timer(1, unit="ns")
        want = key.matches(p)
        assert bool(int(dut.match.value)) == want, (key, p)
        outcomes.add(want)
    assert outcomes == {True, False}


def test_line_match_entry() -> None:
    run("line_match_entry", __file__)
