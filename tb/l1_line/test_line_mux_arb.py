"""cocotb tests for line_mux_arb: lowest input wins, and keeps the grant for its frame."""

from __future__ import annotations

import random
from typing import Any

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge, Timer

from tb.runner import run

N = 4


@cocotb.test()
async def grants_by_priority_and_holds_for_the_frame(dut: Any) -> None:
    rng = random.Random(2)
    Clock(dut.clk, 10, unit="ns").start()
    dut.rst.value = 1
    dut.req.value = 0
    dut.last_taken.value = 0
    dut.cut.value = 0
    await RisingEdge(dut.clk)
    await FallingEdge(dut.clk)
    dut.rst.value = 0
    held: int | None = None
    grants = set()
    for _ in range(4000):
        req = rng.getrandbits(N)
        last = rng.random() < 0.2
        cut = rng.random() < 0.03
        dut.req.value, dut.last_taken.value, dut.cut.value = req, int(last), int(cut)
        await Timer(1, unit="ns")
        want = 1 << held if held is not None else req & -req
        assert int(dut.grant.value) == want
        assert int(dut.busy.value) == (held is not None)
        if want:
            grants.add(want)
        if held is None:
            if want and not last:
                held = want.bit_length() - 1
        elif last or cut:
            held = None
        await FallingEdge(dut.clk)
    assert grants == {1 << i for i in range(N)}


def test_line_mux_arb() -> None:
    run("line_mux_arb", __file__, {"N": N})
