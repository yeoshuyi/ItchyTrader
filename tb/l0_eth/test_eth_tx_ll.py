"""cocotb tests for eth_tx_ll: transmitted words checked three ways.

1. `tx_to_reference_decoder` (on eth_tx_ll): sends frames, decodes the raw words with the clause 49
   reference models, checks latency, and saves the words.
2. `bsp_rx_decodes_capture` (on bsp_eth_mac_pcs): the unmodified BSP receiver decodes them.
3. `ll_rx_decodes_capture` (on eth_rx_ll): our receiver decodes them.
"""

from __future__ import annotations

import json
import os
import random
from pathlib import Path
from typing import Any

import cocotb
import pytest
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge, Timer
from cocotbext.axi import AxiStreamBus, AxiStreamSink

from tb.lib.baser import START, Descrambler, bits_from_words, blocks_of, decode
from tb.lib.eth import fcs, fcs_ok, parse_chars
from tb.runner import build_dir_for, run

CAPTURE_ENV = "ETH_TX_LL_CAPTURE"
PS = 6206


def _frames(seed: int) -> list[tuple[bytes, bool, bool]]:
    """(payload, poison, tstart) for a mix of host-style and hot-path-style frames."""
    rng = random.Random(seed)
    out = []
    for _ in range(80):
        n = rng.choice([rng.randint(1, 80), rng.randint(60, 400), 171])
        out.append(
            (bytes(rng.getrandbits(8) for _ in range(n)), rng.random() < 0.2, rng.random() < 0.5)
        )
    return out


def _aligned_blocks(words: list[int]) -> list[tuple[int, int]]:
    bits = bits_from_words(words)
    for offset in range(66):
        blocks = blocks_of(bits[offset:])
        if all(h in (0b01, 0b10) for h, _ in blocks[:-1]):
            return blocks
    raise AssertionError("no block alignment with valid sync headers")


@cocotb.test()
async def tx_to_reference_decoder(dut: Any) -> None:
    Clock(dut.clk, PS, unit="ps").start()
    for s in ("s_axis_tvalid", "s_axis_tstart", "s_axis_tlast", "s_axis_tuser"):
        getattr(dut, s).value = 0
    dut.rst.value = 1
    await ClockCycles(dut.clk, 2)
    await FallingEdge(dut.clk)
    dut.rst.value = 0
    frames = _frames(1)
    words: list[int] = []
    started_cycles: list[int] = []
    enables: list[int] = []
    cycle = 0

    async def tick() -> None:
        nonlocal cycle
        await Timer(1, unit="ns")
        words.append(int(dut.serdes_tx_data.value))
        enables.append(int(dut.en.value))
        if int(dut.started.value) and int(dut.s_axis_tstart.value):
            started_cycles.append(cycle)

    for _ in range(1500):  # idle words, so a receiver can lock first (up to ~500 cycles)
        await tick()
        await FallingEdge(dut.clk)
        cycle += 1
    for payload, poison, tstart in frames:
        beats = [payload[i : i + 8] for i in range(0, len(payload), 8)]
        k, started = 0, not tstart
        while k < len(beats):
            dut.s_axis_tstart.value = int(not started)
            dut.s_axis_tvalid.value = int(started)
            dut.s_axis_tdata.value = int.from_bytes(beats[k].ljust(8, b"\0"), "little")
            dut.s_axis_tkeep.value = (1 << len(beats[k])) - 1
            dut.s_axis_tlast.value = int(k == len(beats) - 1)
            dut.s_axis_tuser.value = int(k == len(beats) - 1 and poison)
            await tick()
            took = started and int(dut.s_axis_tready.value)
            started = started or bool(int(dut.started.value))
            await FallingEdge(dut.clk)
            cycle += 1
            k += int(took)
        dut.s_axis_tvalid.value = 0
        dut.s_axis_tstart.value = 0
        await tick()
        await FallingEdge(dut.clk)
        cycle += 1
    for _ in range(200):
        await tick()
        await FallingEdge(dut.clk)
        cycle += 1

    descramble = Descrambler()
    blocks = [(h, descramble(p)) for h, p in _aligned_blocks(words)]
    got = parse_chars([c for b in blocks[1:] for c in decode(*b)])
    assert len(got) == len(frames)
    for (payload, poison, _), g in zip(frames, got, strict=True):
        assert g.preamble_ok and not g.error and g.start_lane == 0
        assert g.data[:-4] == payload.ljust(60, b"\0")
        assert fcs_ok(g.data) != poison
    assert all(g.gap_before >= 12 for g in got[1:])

    # Early-start latency: the start block's first bit is in the word sampled 2 cycles after
    # `started` (scrambler register, then the gearbox register), 3 if the gearbox pauses between.
    bits = bits_from_words(words)
    offset = next(o for o in range(66) if all(h in (1, 2) for h, _ in blocks_of(bits[o:])[:-1]))
    start_words = [
        (offset + 66 * i) // 64 for i, b in enumerate(blocks) if decode(*b)[0] == (START, 1)
    ]
    tstart_frames = [i for i, f in enumerate(frames) if f[2]]
    for i, cyc in zip(tstart_frames, started_cycles, strict=True):
        expected = 2 + (1 - enables[cyc + 1])
        assert start_words[i] - cyc == expected, f"frame {i}: {start_words[i] - cyc} cycles"

    Path(os.environ[CAPTURE_ENV]).write_text(
        json.dumps({"words": words, "frames": [[p.hex(), x, s] for p, x, s in frames]})
    )


def _capture() -> tuple[list[int], list[tuple[bytes, bool]]]:
    data = json.loads(Path(os.environ[CAPTURE_ENV]).read_text())
    return data["words"], [(bytes.fromhex(p), bool(x)) for p, x, _ in data["frames"]]


@cocotb.test()
async def bsp_rx_decodes_capture(dut: Any) -> None:
    words, frames = _capture()
    Clock(dut.rx_clk, PS, unit="ps").start()
    Clock(dut.tx_clk, PS, unit="ps").start()
    dut.rx_rst.value = 1
    dut.tx_rst.value = 1
    sink = AxiStreamSink(AxiStreamBus.from_prefix(dut, "m_axis_rx"), dut.rx_clk, dut.rx_rst)
    await ClockCycles(dut.rx_clk, 2)
    dut.rx_rst.value = 0
    for w in words:
        await RisingEdge(dut.rx_clk)
        dut.serdes_rx_data.value = w
    await ClockCycles(dut.rx_clk, 20)
    for payload, poison in frames:
        frame = await sink.recv()
        assert bytes(frame.tdata) == payload.ljust(60, b"\0")
        tuser = frame.tuser[-1] if isinstance(frame.tuser, list) else frame.tuser
        assert bool(tuser) == poison


@cocotb.test()
async def ll_rx_decodes_capture(dut: Any) -> None:
    words, frames = _capture()
    Clock(dut.rx_clk, PS, unit="ps").start()
    Clock(dut.clk, PS - 62, unit="ps").start()
    dut.rx_rst.value = 1
    dut.rst.value = 1
    await ClockCycles(dut.rx_clk, 2)
    dut.rx_rst.value = 0
    dut.rst.value = 0
    got: list[bytes] = []
    verdicts: list[bool] = []

    async def collect() -> None:
        current = b""
        while True:
            await FallingEdge(dut.clk)
            if int(dut.fcs_valid.value):
                verdicts.append(bool(int(dut.fcs_bad.value)))
            if int(dut.m_axis_tvalid.value):
                keep = int(dut.m_axis_tkeep.value)
                data = int(dut.m_axis_tdata.value).to_bytes(8, "little")
                current += bytes(b for i, b in enumerate(data) if keep >> i & 1)
                if int(dut.m_axis_tlast.value):
                    got.append(current)
                    current = b""

    cocotb.start_soon(collect())
    for w in words:
        await RisingEdge(dut.rx_clk)
        dut.serdes_rx_data.value = w
    assert [g[:-4] for g in got] == [p.ljust(60, b"\0") for p, _ in frames]
    assert verdicts == [x for _, x in frames]
    assert all((g[-4:] == fcs(g[:-4])) != x for g, (_, x) in zip(got, frames, strict=True))


def test_eth_tx_ll(monkeypatch: pytest.MonkeyPatch) -> None:
    capture = build_dir_for("eth_tx_ll", {}) / "tx_capture.json"
    capture.parent.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv(CAPTURE_ENV, str(capture))
    run("eth_tx_ll", __file__, test_filter="tx_to_reference_decoder")
    run(
        "bsp_eth_mac_pcs",
        __file__,
        {"DATA_W": 64},
        test_filter="bsp_rx_decodes_capture",
        tag="txll",
    )
    run("eth_rx_ll", __file__, test_filter="ll_rx_decodes_capture", tag="txll")
