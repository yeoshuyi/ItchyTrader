"""Baseline: cycle-by-cycle latency of the unmodified BSP 10GBASE-R MAC/PCS (bsp_eth_mac_pcs).

AXI4-Stream -> TX MAC -> PCS -> serial loopback (bit offset) -> PCS -> RX MAC -> AXI4-Stream, one
clock for both directions. Every stage boundary is timestamped in clock cycles; the measured spans
are asserted against BASELINE so the numbers in docs/mac.md stay true.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Any

import cocotb
import pytest
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, ReadOnly, RisingEdge
from cocotbext.axi import AxiStreamBus, AxiStreamFrame, AxiStreamSink, AxiStreamSource

from tb.lib.serdes import serial_loopback
from tb.lib.stats import span
from tb.runner import run

XGMII_START = 0xFB
SYNC_CTRL = 0b01
BT_START_0 = 0x78
OBID_BEAT = 10  # the beat holding frame bytes 80..87

# Measured spans in cycles, (min, max), over random frame lengths, gaps and gearbox phases. The
# loopback model's own delay (see _line_cycles) is subtracted: the numbers cover only the MAC/PCS.
BASELINE: dict[str, tuple[int, int]] = {
    "tx_mac_start": (4, 6),  # AXIS beat 0 valid -> XGMII start word
    "tx_mac_beat0": (5, 7),  # AXIS beat 0 valid -> XGMII word carrying beat 0
    "tx_encoder": (1, 2),  # XGMII start word -> encoded start block
    "link": (5, 6),  # encoded start block -> descrambled start block (scrambler, gearboxes)
    "rx_decoder": (1, 1),  # descrambled start block -> XGMII start word
    "rx_mac_beat0": (7, 8),  # XGMII word with bytes 0..7 -> AXIS beat 0
    "rx_mac_beat10": (7, 8),  # XGMII word with bytes 80..87 -> AXIS beat 10
    "axis_to_axis_beat0": (19, 21),  # AXIS TX beat 0 valid -> AXIS RX beat 0
}


@dataclass
class Frame:
    """Cycle stamps of one frame at every boundary."""

    axis_tx_valid: int = -1
    axis_tx_last: int = -1
    xgmii_tx_start: int = -1
    xgmii_tx_beat0: int = -1
    enc_start: int = -1
    dsc_start: int = -1
    xgmii_rx_start: int = -1
    xgmii_rx_words: list[int] = field(default_factory=list)
    axis_rx_beats: list[int] = field(default_factory=list)
    rx_tuser: int = 0


class Probe:
    """Samples every boundary after each clock edge and stamps frames in order."""

    def __init__(self, dut: Any) -> None:
        self.dut = dut
        self.frames: list[Frame] = []
        self.cycle = 0
        self._tx_in_frame = False
        self._tx_idx = -1
        self._xtx_idx = self._enc_idx = self._dsc_idx = self._xrx_idx = self._arx_idx = -1
        self._prev_xtx_start = self._prev_enc = self._prev_dsc = False
        self._xtx_wait_beat0 = False
        self._xrx_in_frame = False
        self._arx_in_frame = False

    def _frame(self, idx: int) -> Frame:
        while len(self.frames) <= idx:
            self.frames.append(Frame())
        return self.frames[idx]

    async def run(self) -> None:
        d = self.dut
        while True:
            await RisingEdge(d.tx_clk)
            await ReadOnly()
            self.cycle += 1
            c = self.cycle
            # AXIS TX: beat 0 is the first valid cycle of a frame.
            if int(d.s_axis_tx_tvalid.value):
                if not self._tx_in_frame:
                    self._tx_in_frame = True
                    self._tx_idx += 1
                    self._frame(self._tx_idx).axis_tx_valid = c
                if int(d.s_axis_tx_tready.value) and int(d.s_axis_tx_tlast.value):
                    self._frame(self._tx_idx).axis_tx_last = c
                    self._tx_in_frame = False
            # XGMII TX start word, then the word after it carries beat 0.
            txd, txc = int(d.xgmii_txd.value), int(d.xgmii_txc.value)
            is_start = bool(txc & 1) and (txd & 0xFF) == XGMII_START
            if self._xtx_wait_beat0 and not is_start:
                self._frame(self._xtx_idx).xgmii_tx_beat0 = c
                self._xtx_wait_beat0 = False
            if is_start and not self._prev_xtx_start:
                self._xtx_idx += 1
                self._frame(self._xtx_idx).xgmii_tx_start = c
                self._xtx_wait_beat0 = True
            self._prev_xtx_start = is_start
            # Encoder output and descrambler output: the start block.
            enc = (
                int(d.pcs_i.enc_header.value) == SYNC_CTRL
                and (int(d.pcs_i.enc_payload.value) & 0xFF) == BT_START_0
            )
            if enc and not self._prev_enc:
                self._enc_idx += 1
                self._frame(self._enc_idx).enc_start = c
            self._prev_enc = enc
            dsc = (
                int(d.pcs_i.dsc_header.value) == SYNC_CTRL
                and (int(d.pcs_i.dsc_payload.value) & 0xFF) == BT_START_0
            )
            if dsc and not self._prev_dsc:
                self._dsc_idx += 1
                self._frame(self._dsc_idx).dsc_start = c
            self._prev_dsc = dsc
            # XGMII RX: count valid words after the start word.
            if int(d.rx_valid.value):
                rxd, rxc = int(d.xgmii_rxd.value), int(d.xgmii_rxc.value)
                if bool(rxc & 1) and (rxd & 0xFF) == XGMII_START:
                    self._xrx_idx += 1
                    self._frame(self._xrx_idx).xgmii_rx_start = c
                    self._xrx_in_frame = True
                elif self._xrx_in_frame:
                    if rxc == 0:
                        self._frame(self._xrx_idx).xgmii_rx_words.append(c)
                    else:
                        self._xrx_in_frame = False
            # AXIS RX beats.
            if int(d.m_axis_rx_tvalid.value):
                if not self._arx_in_frame:
                    self._arx_in_frame = True
                    self._arx_idx += 1
                f = self._frame(self._arx_idx)
                f.axis_rx_beats.append(c)
                if int(d.m_axis_rx_tlast.value):
                    f.rx_tuser = int(d.m_axis_rx_tuser.value)
                    self._arx_in_frame = False


async def _setup(dut: Any, offset_bits: int) -> tuple[AxiStreamSource, AxiStreamSink, Probe]:
    Clock(dut.tx_clk, 6.206, unit="ns").start()
    Clock(dut.rx_clk, 6.206, unit="ns").start()
    dut.serdes_rx_data.value = 0
    source = AxiStreamSource(AxiStreamBus.from_prefix(dut, "s_axis_tx"), dut.tx_clk, dut.tx_rst)
    sink = AxiStreamSink(AxiStreamBus.from_prefix(dut, "m_axis_rx"), dut.rx_clk, dut.rx_rst)
    cocotb.start_soon(
        serial_loopback(dut.tx_clk, dut.serdes_tx_data, dut.serdes_rx_data, offset_bits)
    )
    dut.tx_rst.value = 1
    dut.rx_rst.value = 1
    await ClockCycles(dut.tx_clk, 4)
    dut.tx_rst.value = 0
    dut.rx_rst.value = 0
    for _ in range(20_000):
        await RisingEdge(dut.rx_clk)
        if int(dut.rx_block_lock.value):
            break
    else:
        raise AssertionError("no block lock")
    probe = Probe(dut)
    cocotb.start_soon(probe.run())
    return source, sink, probe


def _line_cycles(offset_bits: int) -> int:
    """Cycles the loopback model adds: one register, plus a word per 64 bits of offset."""
    return 1 + offset_bits // 64


def _spans(frames: list[Frame], line: int) -> dict[str, tuple[int, int]]:
    good = [f for f in frames if len(f.axis_rx_beats) > OBID_BEAT]
    return {
        "tx_mac_start": span(f.xgmii_tx_start - f.axis_tx_valid for f in good),
        "tx_mac_beat0": span(f.xgmii_tx_beat0 - f.axis_tx_valid for f in good),
        "tx_encoder": span(f.enc_start - f.xgmii_tx_start for f in good),
        "link": span(f.dsc_start - f.enc_start - line for f in good),
        "rx_decoder": span(f.xgmii_rx_start - f.dsc_start for f in good),
        "rx_mac_beat0": span(f.axis_rx_beats[0] - f.xgmii_rx_words[0] for f in good),
        "rx_mac_beat10": span(
            f.axis_rx_beats[OBID_BEAT] - f.xgmii_rx_words[OBID_BEAT] for f in good
        ),
        "axis_to_axis_beat0": span(f.axis_rx_beats[0] - f.axis_tx_valid - line for f in good),
    }


@cocotb.test(timeout_time=20, timeout_unit="ms")
async def stage_latencies_match_the_baseline(dut: Any) -> None:
    offset = int(cocotb.plusargs.get("offset", "23"))
    source, sink, probe = await _setup(dut, offset)
    rng = random.Random(offset)
    sent = []
    for _ in range(200):
        payload = bytes(rng.getrandbits(8) for _ in range(rng.randint(96, 300)))
        sent.append(payload)
        await source.send(AxiStreamFrame(payload))
        await source.wait()
        await ClockCycles(dut.tx_clk, rng.randint(0, 40))
    for payload in sent:
        frame = await sink.recv()
        assert bytes(frame.tdata) == payload
    await ClockCycles(dut.tx_clk, 50)
    spans = _spans(probe.frames, _line_cycles(offset))
    for name, measured in spans.items():
        dut._log.info("%-20s %s cycles", name, measured)
    assert spans == BASELINE


def _last_tuser(frame: AxiStreamFrame) -> int:
    tuser = frame.tuser
    return int(tuser[-1]) if isinstance(tuser, list) else int(tuser or 0)


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def mac_properties_hold(dut: Any) -> None:
    """RX streams, TX cuts through, TX poison arrives as a bad FCS on the RX last beat."""
    source, sink, probe = await _setup(dut, 7)
    long_frame = bytes(range(256)) * 6  # 1536 bytes
    await source.send(AxiStreamFrame(long_frame))
    await source.send(AxiStreamFrame(bytes(100), tuser=1))
    await source.send(AxiStreamFrame(bytes(100)))
    first = await sink.recv()
    poisoned = await sink.recv()
    clean = await sink.recv()
    await ClockCycles(dut.tx_clk, 20)
    f = probe.frames[0]
    assert f.xgmii_tx_start < f.axis_tx_last, "TX must start before the frame's last beat arrives"
    assert f.axis_rx_beats[0] < f.xgmii_rx_words[-1], "RX must stream before the frame ends"
    assert bytes(first.tdata) == long_frame and not _last_tuser(first)
    assert _last_tuser(poisoned), "a TX tuser frame must arrive with a bad FCS"
    assert not _last_tuser(clean)


@pytest.mark.parametrize("offset", [0, 23, 65])
def test_bsp_mac_baseline(offset: int) -> None:
    run(
        "bsp_eth_mac_pcs",
        __file__,
        {"DATA_W": 64},
        tag=f"offset{offset}",
        plusargs=[f"+offset={offset}"],
    )
