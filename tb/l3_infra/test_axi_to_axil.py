"""cocotb tests for axi_to_axil: AXI4 bursts through 32-bit AXI-Lite lanes, in address order.

The AXI-Lite side is a word memory with random handshake delays. It answers SLVERR for the one lane
at ERR_BASE, so an error can sit in the middle of a burst, and records the order its lanes are
written in.
"""

from __future__ import annotations

import random
from typing import Any

import cocotb
import pytest
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, RisingEdge
from cocotbext.axi import AxiBus, AxiMaster, AxiResp

from tb.runner import run

ERR_BASE = 0x8000  # the lane that answers SLVERR
SLVERR = 2


class LiteSlave:
    """AXI-Lite slave on the m_axil_ port: 32-bit words, byte strobes, random delays."""

    def __init__(self, dut: Any, rng: random.Random) -> None:
        self.dut, self.rng = dut, rng
        self.mem: dict[int, int] = {}
        self.writes: list[int] = []  # lane addresses in the order they were written
        self.reads = 0
        for s in ("awready", "wready", "bvalid", "arready", "rvalid"):
            getattr(dut, f"m_axil_{s}").value = 0
        dut.m_axil_bresp.value = dut.m_axil_rresp.value = dut.m_axil_rdata.value = 0
        cocotb.start_soon(self._write())
        cocotb.start_soon(self._read())

    async def _delay(self) -> None:
        await ClockCycles(self.dut.clk, self.rng.choice((0, 0, 1, 3)) + 1)

    async def _accept(self, valid: Any, ready: Any) -> None:
        while True:
            await self._delay()
            if int(valid.value):
                ready.value = 1
                await RisingEdge(self.dut.clk)
                ready.value = 0
                return

    async def _write(self) -> None:
        d = self.dut
        while True:
            addr_task = cocotb.start_soon(self._accept(d.m_axil_awvalid, d.m_axil_awready))
            data_task = cocotb.start_soon(self._accept(d.m_axil_wvalid, d.m_axil_wready))
            # Sample address and data as each is taken.
            addr = data = strb = None
            while addr is None or data is None:
                await RisingEdge(d.clk)
                if addr is None and int(d.m_axil_awvalid.value) and int(d.m_axil_awready.value):
                    addr = int(d.m_axil_awaddr.value)
                if data is None and int(d.m_axil_wvalid.value) and int(d.m_axil_wready.value):
                    data, strb = int(d.m_axil_wdata.value), int(d.m_axil_wstrb.value)
            await addr_task
            await data_task
            assert strb is not None and addr % 4 == 0
            self.writes.append(addr)
            old = self.mem.get(addr, 0)
            mask = sum(0xFF << (8 * b) for b in range(4) if strb >> b & 1)
            if addr != ERR_BASE:
                self.mem[addr] = (old & ~mask) | (data & mask)
            await self._delay()
            d.m_axil_bresp.value = SLVERR if addr == ERR_BASE else 0
            d.m_axil_bvalid.value = 1
            await RisingEdge(d.clk)
            while not int(d.m_axil_bready.value):
                await RisingEdge(d.clk)
            d.m_axil_bvalid.value = 0

    async def _read(self) -> None:
        d = self.dut
        while True:
            await self._delay()
            if not int(d.m_axil_arvalid.value):
                continue
            addr = int(d.m_axil_araddr.value)
            d.m_axil_arready.value = 1
            await RisingEdge(d.clk)
            d.m_axil_arready.value = 0
            self.reads += 1
            await self._delay()
            d.m_axil_rdata.value = self.mem.get(addr, 0)
            d.m_axil_rresp.value = SLVERR if addr == ERR_BASE else 0
            d.m_axil_rvalid.value = 1
            await RisingEdge(d.clk)
            while not int(d.m_axil_rready.value):
                await RisingEdge(d.clk)
            d.m_axil_rvalid.value = 0


async def _start(dut: Any, seed: int) -> tuple[AxiMaster, LiteSlave, int]:
    Clock(dut.clk, 4, unit="ns").start()
    dut.rst.value = 1
    rng = random.Random(seed)
    master = AxiMaster(AxiBus.from_prefix(dut, "s_axi"), dut.clk, dut.rst)
    slave = LiteSlave(dut, rng)
    await ClockCycles(dut.clk, 3)
    dut.rst.value = 0
    return master, slave, int(dut.DATA_W.value) // 8


def _memory_bytes(slave: LiteSlave, address: int, length: int) -> bytes:
    words = b"".join(slave.mem.get(a, 0).to_bytes(4, "little") for a in range(0, ERR_BASE, 4))
    return words[address : address + length]


@cocotb.test(timeout_time=2, timeout_unit="ms")
async def bursts_land_byte_exact_lane_by_lane_in_address_order(dut: Any) -> None:
    master, slave, beat = await _start(dut, 1)
    rng = random.Random(2)
    shadow = bytearray(ERR_BASE)
    for _ in range(25):
        length = rng.choice((beat, 2 * beat, rng.randrange(1, 9 * beat)))
        address = rng.randrange(0, ERR_BASE - length)
        if rng.random() < 0.6:
            address -= address % beat  # whole beats, as the XDMA sends most of the time
        data = rng.randbytes(length)
        slave.writes.clear()
        resp = await master.write(address, data)
        assert resp.resp == AxiResp.OKAY
        shadow[address : address + length] = data
        first, last = address - address % 4, address + length - 1
        assert slave.writes == list(range(first, last - last % 4 + 4, 4)), (
            "every touched lane once, ascending; no lane without strobes"
        )
        assert _memory_bytes(slave, 0, ERR_BASE) == bytes(shadow)
        back = await master.read(address, length)
        assert back.resp == AxiResp.OKAY and back.data == data


@cocotb.test(timeout_time=2, timeout_unit="ms")
async def errors_reach_the_burst_that_met_them(dut: Any) -> None:
    master, _, beat = await _start(dut, 3)
    across = ERR_BASE - beat  # the failing lane opens the second beat, mid-burst
    resp = await master.write(across, bytes(range(2 * beat)))
    assert resp.resp == AxiResp.SLVERR, "a write burst answers its worst lane, not its last"
    assert (await master.read(across, beat)).resp == AxiResp.OKAY
    assert (await master.read(across, 2 * beat)).resp == AxiResp.SLVERR
    assert (await master.read(across, 3 * beat)).resp == AxiResp.SLVERR
    assert (await master.read(0, beat)).resp == AxiResp.OKAY, "the next burst starts clean"
    assert (await master.write(0, b"\x01")).resp == AxiResp.OKAY


@cocotb.test(timeout_time=2, timeout_unit="ms")
async def reads_and_writes_waiting_together_take_turns(dut: Any) -> None:
    master, _, beat = await _start(dut, 4)
    for i in range(8):
        await master.write(i * 4 * beat, bytes([i]) * 4 * beat)
    reads = [master.init_read(i * 4 * beat, 4 * beat) for i in range(8)]
    writes = [master.init_write(i * 4 * beat, bytes([0x80 | i]) * 4 * beat) for i in range(8, 16)]
    for event in reads + writes:
        await event.wait()
    for i, event in enumerate(reads):
        assert event.data.data == bytes([i]) * 4 * beat
    for i in range(8, 16):
        assert (await master.read(i * 4 * beat, 4 * beat)).data == bytes([0x80 | i]) * 4 * beat


@pytest.mark.parametrize("width", [32, 64, 256])
def test_axi_to_axil(width: int) -> None:
    run(
        "axi_to_axil",
        __file__,
        {"DATA_W": width, "ADDR_W": 64, "ID_W": 4, "AXIL_ADDR_W": 32},
        tag=f"w{width}",
    )
