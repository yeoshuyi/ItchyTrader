"""cocotb tests of the PCIe host path, wired as in top_nic_pcie (harness nic_pcie_path.sv).

The XDMA's two masters are plain ports: BAR 0 (AXI4-Lite) and DMA (AXI4, 256-bit). They take turns
through axil_arbiter in front of nic_core, whose host clock is the XDMA's 250 MHz AXI clock. The
host software drives it over `SimBus` with DMA, so registers go over the BAR and runs of ring words
as DMA bursts, as the PCIe backend will. A cable joins the two cages.
"""

from __future__ import annotations

import random
from pathlib import Path
from typing import Any

import cocotb
from cocotb.clock import Clock
from cocotb.task import bridge, resume
from cocotb.triggers import ClockCycles, RisingEdge
from cocotbext.axi import AxiBus, AxiLiteBus, AxiLiteMaster, AxiMaster

from sw.hal.csr import BusError, CsrBlock
from sw.hal.nic import Nic, Ring, RxFrame, window
from sw.hal.regmaps.nic import BLOCK
from sw.hal.sim import SimBus
from tb.lib.nic_bench import both_rx_clocks, feed_and_mixed_frames
from tb.lib.serdes import cable
from tb.runner import run


async def _start(dut: Any) -> SimBus:
    Clock(dut.clk, 6206, unit="ps").start()
    cocotb.start_soon(both_rx_clocks(dut))
    Clock(dut.host_clk, 4, unit="ns").start()
    dut.serdes_rx_data.value = 0
    dut.rst.value = dut.host_rst.value = 1
    dut.rx_rst.value = 0b11
    bar = AxiLiteMaster(AxiLiteBus.from_prefix(dut, "s_axil"), dut.host_clk, dut.host_rst)
    dma = AxiMaster(AxiBus.from_prefix(dut, "s_axi"), dut.host_clk, dut.host_rst)
    cocotb.start_soon(cable(dut.clk, dut.serdes_tx_data, dut.serdes_rx_data, (13, 41)))
    await ClockCycles(dut.host_clk, 4)
    dut.rst.value = dut.host_rst.value = 0
    dut.rx_rst.value = 0
    for _ in range(4000):
        await RisingEdge(dut.clk)
        if int(dut.block_lock.value) == 0b11:
            return SimBus(bar, dma)
    raise AssertionError("no block lock")


async def _count_bursts(dut: Any, counts: dict[str, int]) -> None:
    while True:
        await RisingEdge(dut.host_clk)
        for channel in ("aw", "ar"):
            if int(getattr(dut, f"s_axi_{channel}valid").value) and int(
                getattr(dut, f"s_axi_{channel}ready").value
            ):
                counts[channel] += 1


@cocotb.test()
async def pcap_round_trip_with_ring_runs_over_dma(dut: Any) -> None:
    bus = await _start(dut)
    bursts = {"aw": 0, "ar": 0}
    cocotb.start_soon(_count_bursts(dut, bursts))
    feed, other = feed_and_mixed_frames(random.Random(23))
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
            wait(500)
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
        assert all(not f.bad and f.port == 1 - p for f in frames)
    sent = len(feed) + len(other)
    assert bursts["aw"] >= 2 * sent, "each frame's data and header written by DMA"
    assert bursts["ar"] >= 2 * sent, "each frame's header and data read by DMA"


@cocotb.test()
async def bar_and_dma_reach_the_same_rings_and_share_them(dut: Any) -> None:
    """DMA reads whole 256-bit beats, so it is for the rings; the register block has holes."""
    bus = await _start(dut)
    dma_errors: list[str] = []

    async def _dma_reader() -> None:
        """DMA reads of a receive header ring, back to back, while the host uses the BAR."""
        for _ in range(60):
            resp = await bus.dma.read(window(1, Ring.RX_HEADER), 64)
            if int(resp.resp):
                dma_errors.append(f"resp {resp.resp}")

    reader = cocotb.start_soon(_dma_reader())

    async def _wait(cycles: int) -> None:
        await ClockCycles(dut.host_clk, cycles)

    wait = resume(_wait)

    @bridge
    def host() -> None:
        nic = Nic(bus)
        regs = CsrBlock(bus, BLOCK)
        for value in range(0, 1 << 32, 0x0F0F0F0F):
            regs.write("scratch", value)
            assert regs.read("scratch") == value
        assert nic.send(0, [bytes(range(256)) * 2]) == 1
        while not nic.rx_waiting(1):
            wait(100)
        base = window(1, Ring.RX_DATA)
        singles = [bus.read32(base + 4 * i) for i in range(16)]
        assert bus.read_words(base, 16) == singles, "a DMA run reads what the BAR reads"
        for address in (9 * 0x20000, 0x0):  # past the map; a beat with unmapped registers
            try:
                bus.read_words(address, 8)
            except BusError:
                continue
            raise AssertionError(f"a DMA read at {address:#x} answers an error")

    await host()
    await reader
    assert not dma_errors, dma_errors


def test_nic_pcie_path() -> None:
    harness = Path(__file__).with_name("nic_pcie_path.sv")
    run("nic_pcie_path", __file__, extra_sources=[harness])
