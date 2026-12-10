"""cocotb tests for nic_core: a pcap round trip through the host rings over AXI-Lite, both cages.

A cable joins the cages: what port 0 sends arrives on port 1 and the other way round. The host
sends every frame of a pcap out of one cage and reads it back from the other cage's receive ring,
byte for byte, through the registers and windows host software uses.
"""

from __future__ import annotations

import random
from pathlib import Path
from typing import Any

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, RisingEdge, Timer
from cocotbext.axi import AxiLiteBus, AxiLiteMaster

from sw.pktio import pcap
from tb.lib.frames import mixed
from tb.lib.nic import NicHost
from tb.lib.serdes import cable
from tb.runner import run
from tools.synth_titan_feed.feed import Config, build, records


async def _both_rx_clocks(dut: Any) -> None:
    """Both recovered clocks ([1:0]), at the line rate; Clock would toggle only bit 0."""
    while True:
        dut.rx_clk.value = 0b11
        await Timer(3103, unit="ps")
        dut.rx_clk.value = 0b00
        await Timer(3103, unit="ps")


async def _start(dut: Any) -> NicHost:
    Clock(dut.clk, 6206, unit="ps").start()
    cocotb.start_soon(_both_rx_clocks(dut))
    Clock(dut.host_clk, 10, unit="ns").start()
    for name in (
        "hot_tx_tvalid",
        "hot_tx_tstart",
        "hot_tx_tlast",
        "hot_tx_tuser",
        "serdes_rx_data",
        "qpll0_lock",
        "tx_done",
        "rx_done",
        "power_good",
        "mod_abs",
        "los",
        "tx_fault",
    ):
        getattr(dut, name).value = 0
    dut.rst.value = dut.host_rst.value = 1
    dut.rx_rst.value = 0b11
    master = AxiLiteMaster(AxiLiteBus.from_prefix(dut, "s_axil"), dut.host_clk, dut.host_rst)
    cocotb.start_soon(cable(dut.clk, dut.serdes_tx_data, dut.serdes_rx_data, (13, 41)))
    await ClockCycles(dut.host_clk, 4)
    dut.rst.value = dut.host_rst.value = 0
    dut.rx_rst.value = 0
    for _ in range(4000):
        await RisingEdge(dut.clk)
        if int(dut.block_lock.value) == 0b11:
            return NicHost(master)
    raise AssertionError("no block lock")


@cocotb.test()
async def identity_and_registers(dut: Any) -> None:
    host = await _start(dut)
    assert await host.reg("id") == 0x41533032
    assert await host.reg("design") == 0x4E494331
    await host.set_reg("scratch", 0x12345678)
    assert await host.reg("scratch") == 0x12345678
    status = await host.reg("status")
    assert status >> 4 & 3 == 0b11, "block lock on both cages, as the host sees it"


@cocotb.test()
async def pcap_round_trip_on_both_cages(dut: Any) -> None:
    host = await _start(dut)
    rng = random.Random(17)
    config = Config(seed=17, events=400)  # about 20 MoldUDP64 packets
    path = Path(f"build/sim/nic_core_feed_{rng.randrange(1 << 30)}.pcap")
    path.parent.mkdir(parents=True, exist_ok=True)
    pcap.write(path, records(build(config), config))
    feed = [r.frame for r in pcap.read(path)]
    path.unlink()
    other: list[bytes] = []
    while len(other) < 20:  # frames of every kind, but none below the Ethernet minimum
        frame = mixed(rng)
        if len(frame) >= 60:
            other.append(frame)
    to_send = {0: feed, 1: other}
    got: dict[int, list[tuple[bytes, int]]] = {0: [], 1: []}
    for p in (0, 1):
        for frame in to_send[p]:
            await host.send(p, frame)
            got[1 - p] += await host.receive(1 - p)
    for _ in range(50):
        await ClockCycles(dut.host_clk, 200)
        for p in (0, 1):
            got[p] += await host.receive(p)
        if all(len(got[1 - p]) == len(to_send[p]) for p in (0, 1)):
            break
    for p in (0, 1):
        frames = [f for f, _ in got[1 - p]]
        assert frames == to_send[p], f"frames sent from port {p} arrive at port {1 - p} intact"
        headers = [h for _, h in got[1 - p]]
        assert all(h >> 16 & 1 == 0 and h >> 18 & 3 == 1 - p for h in headers), "good, right port"
        stamps = [h >> 64 for h in headers]
        assert stamps == sorted(stamps), "start times rise"
        assert await host.reg("rx_drops", 1 - p) == 0 and await host.reg("tx_bad", p) == 0
    assert len(to_send[0]) > 10 and len(to_send[1]) > 10


def test_nic_core() -> None:
    run("nic_core", __file__)
