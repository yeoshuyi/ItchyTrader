"""Shared pieces of the NIC testbenches: clocks and the frames sent through the cages."""

from __future__ import annotations

import random
from pathlib import Path
from typing import Any

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, RisingEdge, Timer
from cocotbext.axi import AxiLiteBus, AxiLiteMaster

from sw.hal.sim import SimBus
from sw.pktio import pcap
from tb.lib.frames import mixed
from tb.lib.serdes import cable
from tools.synth_titan_feed.feed import Config, build, records


async def both_rx_clocks(dut: Any) -> None:
    """Both recovered clocks ([1:0]), at the line rate; Clock would toggle only bit 0."""
    while True:
        dut.rx_clk.value = 0b11
        await Timer(3103, unit="ps")
        dut.rx_clk.value = 0b00
        await Timer(3103, unit="ps")


def feed_and_mixed_frames(rng: random.Random) -> tuple[list[bytes], list[bytes]]:
    """About 20 synthetic market-data packets, read back from a pcap, and 20 frames of every kind
    (none below the Ethernet minimum)."""
    config = Config(seed=17, events=400)
    path = Path(f"build/sim/nic_feed_{rng.randrange(1 << 30)}.pcap")
    path.parent.mkdir(parents=True, exist_ok=True)
    pcap.write(path, records(build(config), config))
    feed = [r.frame for r in pcap.read(path)]
    path.unlink()
    other: list[bytes] = []
    while len(other) < 20:
        frame = mixed(rng)
        if len(frame) >= 60:
            other.append(frame)
    return feed, other


async def start_nic_core(dut: Any) -> SimBus:
    """Clocks, reset and a cable between nic_core's cages; returns once both have block lock."""
    Clock(dut.clk, 6206, unit="ps").start()
    cocotb.start_soon(both_rx_clocks(dut))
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
            return SimBus(master)
    raise AssertionError("no block lock")
