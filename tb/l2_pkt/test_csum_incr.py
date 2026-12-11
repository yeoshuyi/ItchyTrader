"""cocotb tests for csum_incr: incremental checksum updates (RFC 1624) vs summing again."""

from __future__ import annotations

import random
from typing import Any

import cocotb
import pytest
from cocotb.triggers import Timer

from tb.lib.csum import checksum
from tb.runner import run


@cocotb.test()
async def updates_match_summing_again(dut: Any) -> None:
    n = int(dut.N.value)
    rng = random.Random(n)
    cases = 0
    for _ in range(3000):
        data = bytearray(rng.randbytes(2 * rng.randrange(n, 40)))
        if rng.random() < 0.1:  # sums near the edges: all ones, nearly all zeros
            data = bytearray(b"\xff" * len(data) if rng.random() < 0.5 else bytes(len(data)))
            data[rng.randrange(len(data))] = rng.randrange(256)
        hc = checksum(bytes(data))
        where = rng.sample(range(len(data) // 2), n)
        old = [int.from_bytes(data[2 * w : 2 * w + 2], "big") for w in where]
        new = [rng.choice([rng.randrange(1 << 16), 0, 0xFFFF, old[i]]) for i in range(n)]
        for w, v in zip(where, new, strict=True):
            data[2 * w : 2 * w + 2] = v.to_bytes(2, "big")
        dut.hc.value = hc
        dut.old_words.value = sum(v << (16 * i) for i, v in enumerate(old))
        dut.new_words.value = sum(v << (16 * i) for i, v in enumerate(new))
        await Timer(1, unit="ns")
        want = checksum(bytes(data))
        got = int(dut.hc_new.value)
        if any(data):
            assert got == want, (data.hex(), hc, old, new, got, want)
            cases += 1
        else:  # all zero: 0x0000 and 0xFFFF both stand for it
            assert got in (0x0000, 0xFFFF)
    assert cases > 2500


@pytest.mark.parametrize("n", [1, 4])
def test_csum_incr(n: int) -> None:
    run("csum_incr", __file__, {"N": n}, tag=f"n{n}")
