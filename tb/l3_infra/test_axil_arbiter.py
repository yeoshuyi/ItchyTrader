"""cocotb tests for axil_arbiter: three masters share one AXI-Lite RAM.

The harness (axil_arbiter_three.sv) gives each master its own port. Every grant is checked against
the round-robin rule: the master granted is the first asking, counting round from the last served.
"""

from __future__ import annotations

import random
from pathlib import Path
from typing import Any

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, RisingEdge
from cocotbext.axi import AxiLiteBus, AxiLiteMaster, AxiLiteRam

from tb.runner import run

MASTERS = 3
REGION = 0x1000  # master i works in [i * REGION, (i + 1) * REGION)


async def _start(dut: Any) -> list[AxiLiteMaster]:
    Clock(dut.clk, 4, unit="ns").start()
    dut.rst.value = 1
    AxiLiteRam(AxiLiteBus.from_prefix(dut, "m_axil"), dut.clk, dut.rst, size=1 << 16)
    masters = [
        AxiLiteMaster(AxiLiteBus.from_prefix(dut, f"s{i}_axil"), dut.clk, dut.rst)
        for i in range(MASTERS)
    ]
    await ClockCycles(dut.clk, 3)
    dut.rst.value = 0
    return masters


async def _check_grants(dut: Any, grants: list[int]) -> None:
    """Record every grant and check it against the requests seen when it was made."""
    arb = dut.arb_i
    while True:
        await RisingEdge(dut.clk)
        if int(arb.busy.value):
            continue
        asking = [
            bool(int(getattr(dut, f"s{i}_axil_awvalid").value))
            or bool(int(getattr(dut, f"s{i}_axil_arvalid").value))
            for i in range(MASTERS)
        ]
        if not any(asking):
            continue
        last = int(arb.last.value)
        want = next(i % MASTERS for i in range(last + 1, last + 1 + MASTERS) if asking[i % MASTERS])
        write = bool(int(getattr(dut, f"s{want}_axil_awvalid").value))
        await RisingEdge(dut.clk)
        assert int(arb.busy.value) and int(arb.grant.value) == want, f"asking {asking}"
        assert bool(int(arb.writing.value)) == write, "a master asking both ways writes first"
        grants.append(want)


async def _traffic(master: AxiLiteMaster, index: int, rng: random.Random) -> None:
    shadow: dict[int, bytes] = {}
    for _ in range(40):
        address = index * REGION + 4 * rng.randrange(REGION // 4)
        if shadow and rng.random() < 0.4:
            address = rng.choice(list(shadow))
            assert (await master.read(address, 4)).data == shadow[address]
        else:
            data = rng.randbytes(4)
            await master.write(address, data)
            shadow[address] = data


@cocotb.test(timeout_time=1, timeout_unit="ms")
async def three_masters_share_the_slave_in_turn(dut: Any) -> None:
    masters = await _start(dut)
    grants: list[int] = []
    cocotb.start_soon(_check_grants(dut, grants))
    rng = random.Random(5)
    tasks = [
        cocotb.start_soon(_traffic(m, i, random.Random(rng.random())))
        for i, m in enumerate(masters)
    ]
    for t in tasks:
        await t
    assert len(grants) == 3 * 40
    assert {grants.count(i) for i in range(MASTERS)} == {40}


@cocotb.test(timeout_time=1, timeout_unit="ms")
async def a_master_with_a_read_and_a_write_waiting_gets_both(dut: Any) -> None:
    masters = await _start(dut)
    grants: list[int] = []
    cocotb.start_soon(_check_grants(dut, grants))
    await masters[1].write(0x1100, b"\x11\x22\x33\x44")
    write = masters[1].init_write(0x1104, b"\xaa\xbb\xcc\xdd")
    read = masters[1].init_read(0x1100, 4)
    other = masters[2].init_read(0x1100, 4)
    for event in (write, read, other):
        await event.wait()
    assert read.data.data == other.data.data == b"\x11\x22\x33\x44"
    assert (await masters[0].read(0x1104, 4)).data == b"\xaa\xbb\xcc\xdd"
    assert grants[1:4].count(1) == 2 and 2 in grants[1:4], "master 2 is not starved"


def test_axil_arbiter() -> None:
    harness = Path(__file__).with_name("axil_arbiter_three.sv")
    run("axil_arbiter_three", __file__, extra_sources=[harness])
