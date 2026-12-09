"""cocotb tests for eth_tx_frame: framing, FCS, padding, poison, gap, abort and early start."""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Any

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, Timer

from tb.lib.baser import START, decode
from tb.lib.eth import RxFrame, fcs, fcs_ok, parse_chars
from tb.runner import run


@dataclass
class TxFrame:
    payload: bytes
    poison: bool = False
    tstart: bool = False
    gap_after_beat: int = -1  # drop tvalid for one cycle after this beat (abort test)


@dataclass
class Trace:
    chars: list[tuple[int, int]] = field(default_factory=list)
    start_cycles: list[int] = field(default_factory=list)  # cycles a start block was taken
    tstart_cycles: list[int] = field(default_factory=list)  # cycles `started` pulsed
    beat_cycles: list[list[int]] = field(default_factory=list)  # per frame, cycle of each beat
    aborts: int = 0


async def _run(dut: Any, frames: list[TxFrame], idle_between: int = 0, seed: int = 0) -> Trace:
    rng = random.Random(seed)
    Clock(dut.clk, 6.206, unit="ns").start()
    dut.rst.value = 1
    for s in ("en", "s_axis_tvalid", "s_axis_tstart", "s_axis_tlast", "s_axis_tuser"):
        getattr(dut, s).value = 0
    await FallingEdge(dut.clk)
    dut.rst.value = 0
    trace = Trace()
    cycle = 0
    for f in frames:
        beats = [f.payload[i : i + 8] for i in range(0, len(f.payload), 8)]
        k = 0
        started = not f.tstart
        dropped_once = False
        cycles: list[int] = []
        while k < len(beats):
            en = cycle % 33 != 32
            dut.en.value = int(en)
            gap = started and k == f.gap_after_beat + 1 and not dropped_once and k > 0
            dut.s_axis_tstart.value = int(not started)
            valid = started and not gap
            dut.s_axis_tvalid.value = int(valid)
            beat = beats[k]
            dut.s_axis_tdata.value = int.from_bytes(beat.ljust(8, b"\0"), "little")
            dut.s_axis_tkeep.value = (1 << len(beat)) - 1
            last = k == len(beats) - 1
            dut.s_axis_tlast.value = int(last)
            dut.s_axis_tuser.value = int(last and f.poison)
            await Timer(1, unit="ns")
            if en:
                h, p = int(dut.blk_header.value), int(dut.blk_payload.value)
                chars = decode(h, p)
                if chars[0] == (START, 1):
                    trace.start_cycles.append(cycle)
                trace.chars += chars
                trace.aborts += int(dut.aborted.value)
            if int(dut.started.value):
                trace.tstart_cycles.append(cycle)
                started = True
            if valid and int(dut.s_axis_tready.value):
                cycles.append(cycle)
                k += 1
            if gap and en:
                dropped_once = True
            await FallingEdge(dut.clk)
            cycle += 1
        trace.beat_cycles.append(cycles)
        dut.s_axis_tvalid.value = 0
        dut.s_axis_tstart.value = 0
        for _ in range(idle_between + rng.randint(0, 3) + 4):
            en = cycle % 33 != 32
            dut.en.value = int(en)
            await Timer(1, unit="ns")
            if en:
                trace.chars += decode(int(dut.blk_header.value), int(dut.blk_payload.value))
            await FallingEdge(dut.clk)
            cycle += 1
    return trace


def _padded(payload: bytes) -> bytes:
    return payload.ljust(60, b"\0")


def _check(frames: list[TxFrame], got: list[RxFrame]) -> None:
    assert len(got) == len(frames)
    for f, g in zip(frames, got, strict=True):
        assert g.start_lane == 0 and g.preamble_ok and not g.error
        body = _padded(f.payload)
        assert g.data[:-4] == body
        assert fcs_ok(g.data) != f.poison
        if f.poison:
            assert g.data[-4:] == bytes(b ^ 0xFF for b in fcs(body))
    for g in got[1:]:
        assert g.gap_before >= 12, f"inter-frame gap {g.gap_before} bytes"


@cocotb.test()
async def frames_of_every_length_with_and_without_poison(dut: Any) -> None:
    rng = random.Random(1)
    frames = [
        TxFrame(bytes(rng.getrandbits(8) for _ in range(n)), poison=rng.random() < 0.3)
        for n in [*range(1, 80), 120, 171, 1514]
    ]
    trace = await _run(dut, frames, seed=1)
    _check(frames, parse_chars(trace.chars))


@cocotb.test()
async def back_to_back_frames_keep_a_12_byte_gap(dut: Any) -> None:
    rng = random.Random(2)
    frames = [TxFrame(bytes(rng.getrandbits(8) for _ in range(n))) for n in range(60, 76)]
    trace = await _run(dut, frames, idle_between=-4, seed=2)
    _check(frames, parse_chars(trace.chars))


@cocotb.test()
async def early_start_sends_the_preamble_the_cycle_before_beat_0(dut: Any) -> None:
    rng = random.Random(3)
    frames = [
        TxFrame(bytes(rng.getrandbits(8) for _ in range(171)), tstart=True) for _ in range(10)
    ]
    trace = await _run(dut, frames, seed=3)
    _check(frames, parse_chars(trace.chars))
    assert trace.tstart_cycles == trace.start_cycles, "the start block goes out as tstart is taken"
    for start, beats in zip(trace.start_cycles, trace.beat_cycles, strict=True):
        assert beats[0] == start + 1 or (beats[0] == start + 2 and (start + 1) % 33 == 32)


@cocotb.test()
async def a_gap_inside_a_frame_aborts_it(dut: Any) -> None:
    rng = random.Random(4)
    frames = [
        TxFrame(bytes(rng.getrandbits(8) for _ in range(100))),
        TxFrame(bytes(rng.getrandbits(8) for _ in range(100)), gap_after_beat=3),
        TxFrame(bytes(rng.getrandbits(8) for _ in range(100))),
    ]
    trace = await _run(dut, frames, seed=4)
    got = parse_chars(trace.chars)
    assert trace.aborts == 1
    assert len(got) == 3 and got[1].error and not got[0].error and not got[2].error
    assert fcs_ok(got[0].data) and fcs_ok(got[2].data)


def test_eth_tx_frame() -> None:
    run("eth_tx_frame", __file__)
