"""cocotb tests for csr_axil: AXI-Lite transactions become one-cycle register reads and writes."""

from __future__ import annotations

import random
from typing import Any

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge
from cocotbext.axi import AxiLiteBus, AxiLiteMaster

from tb.runner import run

AW = 8
ERROR_WORD = 0x3C  # the model flags reads and writes of this address
SLVERR = 2


class RegisterModel:
    """The register side: a word memory that answers reg_rd in the same cycle."""

    def __init__(self, dut: Any) -> None:
        self.dut = dut
        self.words: dict[int, int] = {}
        self.writes: list[tuple[int, int, int]] = []

    async def serve(self) -> None:
        dut = self.dut
        while True:
            await FallingEdge(dut.clk)
            raddr = int(dut.reg_raddr.value) if int(dut.reg_rd.value) else None
            dut.reg_rdata.value = self.words.get(raddr, 0) if raddr is not None else 0
            dut.reg_rerr.value = int(raddr == ERROR_WORD)
            dut.reg_werr.value = int(int(dut.reg_waddr.value) == ERROR_WORD)
            if int(dut.reg_wr.value):
                addr, data = int(dut.reg_waddr.value), int(dut.reg_wdata.value)
                strb = int(dut.reg_wstrb.value)
                self.writes.append((addr, data, strb))
                if addr != ERROR_WORD:
                    word = self.words.get(addr, 0)
                    for b in range(4):
                        if strb >> b & 1:
                            word = (word & ~(0xFF << 8 * b)) | (data & (0xFF << 8 * b))
                    self.words[addr] = word


async def _setup(dut: Any) -> RegisterModel:
    Clock(dut.clk, 10, unit="ns").start()
    for sig in ("reg_rdata", "reg_rerr", "reg_werr"):
        getattr(dut, sig).value = 0
    dut.rst.value = 1
    await ClockCycles(dut.clk, 3)
    dut.rst.value = 0
    model = RegisterModel(dut)
    cocotb.start_soon(model.serve())
    return model


def _pauses(rng: random.Random) -> Any:
    while True:
        yield rng.random() < 0.4


@cocotb.test()
async def random_traffic_with_back_pressure(dut: Any) -> None:
    model = await _setup(dut)
    master = AxiLiteMaster(AxiLiteBus.from_prefix(dut, "s_axil"), dut.clk, dut.rst)
    rng = random.Random(7)
    for ch in (master.write_if.b_channel, master.read_if.r_channel):
        ch.set_pause_generator(_pauses(rng))
    shadow: dict[int, int] = {}
    for _ in range(300):
        addr = rng.randrange(0, 1 << AW, 4)
        if addr == ERROR_WORD:
            continue
        if rng.random() < 0.5:
            value = rng.getrandbits(32)
            offset = rng.choice([0, 1, 2, 3])
            length = rng.choice([n for n in (1, 2, 4) if offset + n <= 4])
            data = value.to_bytes(4, "little")[offset : offset + length]
            await master.write(addr + offset, data)
            word = shadow.get(addr, 0)
            for i, byte in enumerate(data):
                word = (word & ~(0xFF << 8 * (offset + i))) | (byte << 8 * (offset + i))
            shadow[addr] = word
        else:
            resp = await master.read(addr, 4)
            assert int.from_bytes(resp.data, "little") == shadow.get(addr, 0), hex(addr)
    assert model.words == {a: w for a, w in shadow.items() if a in model.words}
    assert all(addr % 4 == 0 for addr, _, _ in model.writes), "addresses are word-aligned"


@cocotb.test()
async def flagged_addresses_answer_slverr(dut: Any) -> None:
    await _setup(dut)
    master = AxiLiteMaster(AxiLiteBus.from_prefix(dut, "s_axil"), dut.clk, dut.rst)
    write = await master.write(ERROR_WORD, b"\x01\x02\x03\x04")
    assert write.resp == SLVERR
    read = await master.read(ERROR_WORD, 4)
    assert read.resp == SLVERR
    ok = await master.write(0x10, b"\x01\x02\x03\x04")
    assert ok.resp == 0


async def _edge_count_until(dut: Any, signal: Any) -> int:
    edges = 0
    while True:
        await RisingEdge(dut.clk)
        edges += 1
        await FallingEdge(dut.clk)
        if int(signal.value):
            return edges


@cocotb.test()
async def latency_matches_the_header(dut: Any) -> None:
    model = await _setup(dut)
    model.words[0x20] = 0xDEADBEEF
    dut.s_axil_bready.value = 1
    dut.s_axil_rready.value = 1
    dut.s_axil_wvalid.value = 0
    dut.s_axil_arvalid.value = 0
    await FallingEdge(dut.clk)
    # AW first, W two cycles later: reg_wr in the cycle after the W handshake, B valid 1 edge later.
    dut.s_axil_awaddr.value = 0x24
    dut.s_axil_awvalid.value = 1
    await RisingEdge(dut.clk)
    await FallingEdge(dut.clk)
    dut.s_axil_awvalid.value = 0
    await ClockCycles(dut.clk, 2, rising=False)
    dut.s_axil_wdata.value = 0x12345678
    dut.s_axil_wstrb.value = 0xF
    dut.s_axil_wvalid.value = 1
    assert int(dut.s_axil_wready.value)
    assert await _edge_count_until(dut, dut.reg_wr) == 1
    dut.s_axil_wvalid.value = 0
    assert await _edge_count_until(dut, dut.s_axil_bvalid) == 1
    # Read: R valid 2 edges after the AR handshake, with the data of that cycle.
    dut.s_axil_araddr.value = 0x20
    dut.s_axil_arvalid.value = 1
    assert int(dut.s_axil_arready.value)
    await RisingEdge(dut.clk)
    await FallingEdge(dut.clk)
    dut.s_axil_arvalid.value = 0
    assert await _edge_count_until(dut, dut.s_axil_rvalid) == 1
    assert int(dut.s_axil_rdata.value) == 0xDEADBEEF


def test_csr_axil() -> None:
    run("csr_axil", __file__, {"AW": AW})
