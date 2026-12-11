"""cocotb tests for nic_core: a pcap round trip through the host rings over AXI-Lite, both cages.

A cable joins the cages: what port 0 sends arrives on port 1 and the other way round. The host
sends every frame of a pcap out of one cage and reads it back from the other cage's receive ring,
byte for byte. The host side is the host software itself, `sw.hal.nic.Nic`, run in a thread over
the simulated AXI-Lite bus (`sw.hal.sim.SimBus`). The mock card in `sw.hal.mock_nic` must answer
the host as this RTL does.
"""

from __future__ import annotations

import random
from pathlib import Path
from typing import Any

import cocotb
from cocotb.clock import Clock
from cocotb.task import bridge, resume
from cocotb.triggers import ClockCycles, RisingEdge, Timer
from cocotbext.axi import AxiLiteBus, AxiLiteMaster

from sw.hal.csr import BusError, CsrBlock, CsrBus
from sw.hal.mock_nic import MockNic
from sw.hal.nic import HEADER_BYTES, SLOTS, Nic, Ring, RxFrame, window
from sw.hal.regmaps.nic import BLOCK
from sw.hal.sim import SimBus
from sw.pktio import pcap
from tb.lib.frames import mixed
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


async def _start(dut: Any) -> SimBus:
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
            return SimBus(master)
    raise AssertionError("no block lock")


# Addresses that must answer with an error: an unmapped register, past a header ring, past the map.
ERROR_ADDRESSES = (0x3FC, window(0, Ring.RX_HEADER) + SLOTS * HEADER_BYTES, 9 * 0x20000)


def _answers(bus: CsrBus) -> list[int | str]:
    """What every register reads after reset (link status aside), and which probes fail."""
    out: list[int | str] = [
        bus.read32(r.address(i))
        for r in BLOCK.registers
        if r.name != "status"
        for i in range(r.count)
    ]
    for address in ERROR_ADDRESSES:
        try:
            bus.read32(address)
            out.append(f"{address:#x} read")
        except BusError:
            out.append(f"{address:#x} error")
    return out


@cocotb.test()
async def registers_answer_as_the_mock_card_does(dut: Any) -> None:
    bus = await _start(dut)

    @bridge
    def host() -> list[int | str]:
        nic = Nic(bus)  # checks identity and version
        regs = CsrBlock(bus, BLOCK)
        regs.write("scratch", 0x12345678)
        assert regs.read("scratch") == 0x12345678
        assert nic.link().block_lock == (True, True), (
            "block lock on both cages, as the host sees it"
        )
        regs.write("scratch", 0)
        return _answers(bus)

    assert await host() == _answers(MockNic())


@cocotb.test()
async def pcap_round_trip_on_both_cages(dut: Any) -> None:
    bus = await _start(dut)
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

    async def _wait(cycles: int) -> None:
        await ClockCycles(dut.host_clk, cycles)

    wait = resume(_wait)

    @bridge
    def host() -> dict[int, list[RxFrame]]:
        nic = Nic(bus)
        got: dict[int, list[RxFrame]] = {0: [], 1: []}
        for p in (0, 1):
            for frame in to_send[p]:
                while not nic.send(p, [frame]):
                    got[1 - p] += nic.receive(1 - p)
                got[1 - p] += nic.receive(1 - p)
        for _ in range(50):
            wait(200)
            for p in (0, 1):
                got[p] += nic.receive(p)
            if all(len(got[1 - p]) == len(to_send[p]) for p in (0, 1)):
                break
        for p in (0, 1):
            counters = nic.counters(p)
            assert counters.rx_drops == 0 and counters.tx_bad == 0
        return got

    got = await host()
    for p in (0, 1):
        frames = got[1 - p]
        assert [f.data for f in frames] == to_send[p], f"port {p} to port {1 - p}, intact"
        assert all(not f.bad and f.port == 1 - p for f in frames), "good, right port"
        stamps = [f.ts_sof for f in frames]
        assert stamps == sorted(stamps), "start times rise"
    assert len(to_send[0]) > 10 and len(to_send[1]) > 10


def test_nic_core() -> None:
    run("nic_core", __file__)
