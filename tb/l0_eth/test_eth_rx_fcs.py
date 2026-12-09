"""cocotb tests for eth_rx_fcs: verdicts, their timing, and frames ending in a null beat."""

from __future__ import annotations

import random
from typing import Any

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge

from tb.lib.eth import with_fcs
from tb.runner import run


def _beats(frame: bytes, null_last: bool) -> list[tuple[bytes, bool]]:
    """Lane-0 aligned beats of a frame (FCS included); optionally end with a null beat."""
    beats = [(frame[i : i + 8], False) for i in range(0, len(frame), 8)]
    if null_last and len(frame) % 8 == 0:
        beats.append((b"", True))
    else:
        beats[-1] = (beats[-1][0], True)
    return beats


async def _run(
    dut: Any, frames: list[tuple[bytes, bool, bool]], gap_rate: float
) -> list[tuple[int, bool]]:
    """Send (frame, null_last, cut) tuples; return (cycles after tlast, fcs_bad) per verdict."""
    rng = random.Random(len(frames))
    Clock(dut.clk, 6.206, unit="ns").start()
    dut.rst.value = 0
    dut.s_axis_tvalid.value = 0
    verdicts: list[tuple[int, bool]] = []
    last_cycles: list[int] = []
    cycle = 0
    queue = [(b, cut) for f, null_last, cut in frames for b in _beats(f, null_last)]
    tail = 10
    while queue or tail:
        await FallingEdge(dut.clk)
        cycle += 1
        if int(dut.fcs_valid.value):
            verdicts.append((cycle - last_cycles[len(verdicts)], bool(int(dut.fcs_bad.value))))
        if queue and rng.random() >= gap_rate:
            (data, last), cut = queue.pop(0)
            dut.s_axis_tdata.value = int.from_bytes(data.ljust(8, b"\0"), "little")
            dut.s_axis_tkeep.value = (1 << len(data)) - 1
            dut.s_axis_tlast.value = int(last)
            dut.s_axis_tuser.value = int(last and cut)
            dut.s_axis_tvalid.value = 1
            if last:
                last_cycles.append(cycle)
        else:
            dut.s_axis_tvalid.value = 0
            tail -= not queue
    return verdicts


@cocotb.test()
async def good_and_bad_frames_two_cycles_after_tlast(dut: Any) -> None:
    rng = random.Random(1)
    frames = []
    for _ in range(300):
        payload = bytes(rng.getrandbits(8) for _ in range(rng.randint(56, 200)))
        good = rng.random() < 0.7
        frames.append((with_fcs(payload, good), rng.random() < 0.5, False))
    verdicts = await _run(dut, frames, gap_rate=0.2)
    assert len(verdicts) == len(frames)
    assert all(delay == 2 for delay, _ in verdicts), (
        "the verdict comes exactly 2 cycles after tlast"
    )
    expected = [f[0][-4:] != with_fcs(f[0][:-4])[-4:] for f in frames]
    assert [bad for _, bad in verdicts] == expected


@cocotb.test()
async def every_last_beat_length_and_back_to_back(dut: Any) -> None:
    rng = random.Random(2)
    frames = [
        (with_fcs(bytes(rng.getrandbits(8) for _ in range(n))), True, False) for n in range(60, 76)
    ]
    verdicts = await _run(dut, frames, gap_rate=0.0)
    assert verdicts == [(2, False)] * len(frames)


@cocotb.test()
async def a_cut_frame_is_bad_even_with_a_valid_crc(dut: Any) -> None:
    frame = with_fcs(bytes(range(64)))
    verdicts = await _run(dut, [(frame, False, True), (frame, False, False)], gap_rate=0.0)
    assert [bad for _, bad in verdicts] == [True, False]


def test_eth_rx_fcs() -> None:
    run("eth_rx_fcs", __file__)
