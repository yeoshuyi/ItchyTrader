"""cocotb tests for ascii_counter against a Python counter and checksum (tb/lib/csum.py).

Steps and loads come at random once the counter is ready, with values near the wrap and loads
with characters that are not digits. The digits must change the cycle after, and ready must
return three cycles after, with the sum, the delta and both flags matching the model; the sum and
delta are also checked by what they are for: placing the token in a frame at the grid parity and
updating a checksum over it.
"""

from __future__ import annotations

import random
from typing import Any

import cocotb
import pytest
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge, Timer

from tb.lib.csum import checksum, ones_sum
from tb.runner import run


def digits_of(value: int, digits: int, base: int) -> bytes:
    text = format(value, "X" if base == 16 else "d").rjust(digits, "0")
    return text.encode()


@cocotb.test()
async def counts_and_sums_as_python_does(dut: Any) -> None:
    digits, base, odd = int(dut.DIGITS.value), int(dut.BASE.value), int(dut.ODD.value)
    rng = random.Random(digits * 100 + base + odd)
    top = base**digits
    Clock(dut.clk, 6206, unit="ps").start()
    dut.rst.value = 1
    dut.inc.value = dut.load.value = 0
    dut.load_ascii.value = 0
    await RisingEdge(dut.clk)
    await FallingEdge(dut.clk)
    dut.rst.value = 0
    value, wrapped, bad = 0, False, False
    for _ in range(3):  # out of reset
        await FallingEdge(dut.clk)
    seen = {"wraps": 0, "bad_loads": 0, "steps": 0}

    def grid(text: bytes) -> int:
        return ones_sum(bytes(odd) + text)  # a leading zero byte puts digit 0 at an odd position

    for _ in range(1500):
        old_text = digits_of(value, digits, base)
        if rng.random() < 0.15:
            value = rng.choice([rng.randrange(top), top - 1, top - 2, 0])
            text = digits_of(value, digits, base)
            if rng.random() < 0.15:
                where = rng.randrange(digits)
                text = text[:where] + bytes([rng.choice(b"G:/ a")]) + text[where + 1 :]
                value, bad = 0, True
                seen["bad_loads"] += 1
            else:
                bad = False
            wrapped = False
            dut.load.value, dut.inc.value = 1, 0
            dut.load_ascii.value = int.from_bytes(text, "big")
        else:
            dut.load.value, dut.inc.value = 0, 1
            if value == top - 1:
                wrapped = True
                seen["wraps"] += 1
            value = (value + 1) % top
            seen["steps"] += 1
        await FallingEdge(dut.clk)
        dut.load.value = dut.inc.value = 0
        text = digits_of(value, digits, base)
        await Timer(1, unit="ns")
        assert int(dut.ascii.value).to_bytes(digits, "big") == text, "the digits change at once"
        for settle in range(2):
            assert not int(dut.ready.value), f"not ready {settle + 1} cycle(s) after"
            await FallingEdge(dut.clk)
            await Timer(1, unit="ns")
        assert int(dut.ready.value), "ready three cycles after"
        assert int(dut.sum.value) == grid(text)
        assert bool(int(dut.wrapped.value)) == wrapped and bool(int(dut.load_bad.value)) == bad
        # What they are for, in a frame whose token starts at the grid parity ODD.
        head = rng.randbytes(2 * rng.randrange(1, 20) + odd)
        tail = rng.randbytes(rng.randrange(0, 20))
        frame = head + text + tail
        partial = ones_sum(head + bytes(digits) + tail)  # a template's sum without the token
        total = ones_sum(partial.to_bytes(2, "big") + int(dut.sum.value).to_bytes(2, "big"))
        assert ~total & 0xFFFF == checksum(frame), "template sum plus the token's sum"
        if old_text != text:
            hc = checksum(head + old_text + tail)
            delta = int(dut.delta.value)
            updated = ones_sum((~hc & 0xFFFF).to_bytes(2, "big") + delta.to_bytes(2, "big"))
            assert ~updated & 0xFFFF == checksum(frame), "the old checksum moved by delta"
        for _ in range(rng.choice([0, 0, 2])):
            await FallingEdge(dut.clk)
    assert seen["wraps"] >= 3 and seen["bad_loads"] >= 3, seen


@pytest.mark.parametrize(
    ("digits", "base", "odd"), [(14, 10, 0), (6, 16, 1), (1, 10, 1), (3, 16, 0)]
)
def test_ascii_counter(digits: int, base: int, odd: int) -> None:
    run(
        "ascii_counter",
        __file__,
        {"DIGITS": digits, "BASE": base, "ODD": odd},
        tag=f"d{digits}b{base}o{odd}",
    )
