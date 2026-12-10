"""cocotb tests for eth_rx_strip_fcs: FCS removal at every end alignment, verdict on last beat."""

from __future__ import annotations

import random
from typing import Any

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge

from tb.lib.eth import with_fcs
from tb.runner import run

Frame = tuple[bytes, bool, bool]  # bytes with FCS, FCS bad, cut short


def _beats(data: bytes, null_last: bool) -> list[bytes]:
    beats = [data[i : i + 8] for i in range(0, len(data), 8)]
    if null_last and len(data) % 8 == 0:
        beats.append(b"")
    return beats


async def _run(
    dut: Any, frames: list[Frame], seed: int, stall: float = 0.2, gap: int = 3
) -> list[tuple[bytes, bool]]:
    """Drive `frames`; a frame cut short is followed by the next one at once, as when a start
    block cuts it, and other frames by `gap` idle cycles. `stall` is the chance of an idle cycle."""
    rng = random.Random(seed)
    Clock(dut.clk, 6.206, unit="ns").start()
    dut.rst.value = 0
    dut.s_axis_tvalid.value = 0
    dut.fcs_valid.value = 0
    out: list[tuple[bytes, bool]] = []
    current = b""
    verdict_at: dict[int, bool] = {}
    cycle = 0
    queue: list[tuple[bytes, bool, bool, bool] | None] = []
    for data, bad, cut in frames:
        beats = _beats(data, rng.random() < 0.5)
        for i, b in enumerate(beats):
            queue.append((b, i == len(beats) - 1, bad, cut))
        if not cut:
            queue += [None] * gap  # the inter-frame gap
    queue += [None] * 4  # time for the last frame's verdict and last beat
    while queue or verdict_at or cycle < 10:
        await FallingEdge(dut.clk)
        cycle += 1
        if int(dut.m_axis_tvalid.value):
            keep = int(dut.m_axis_tkeep.value)
            raw = int(dut.m_axis_tdata.value).to_bytes(8, "little")
            current += bytes(b for i, b in enumerate(raw) if keep >> i & 1)
            if int(dut.m_axis_tlast.value):
                out.append((current, bool(int(dut.m_axis_tuser.value))))
                current = b""
        bad_now = verdict_at.pop(cycle, None)
        dut.fcs_valid.value = int(bad_now is not None)
        dut.fcs_bad.value = int(bool(bad_now))
        item = queue.pop(0) if queue and rng.random() >= stall else None
        if item is None:
            dut.s_axis_tvalid.value = 0
            continue
        beat, last, bad, cut = item
        dut.s_axis_tvalid.value = 1
        dut.s_axis_tdata.value = int.from_bytes(beat.ljust(8, b"\0"), "little")
        dut.s_axis_tkeep.value = (1 << len(beat)) - 1
        dut.s_axis_tlast.value = int(last)
        dut.s_axis_tuser.value = int(last and cut)
        if last:
            verdict_at[cycle + 2] = bad or cut
    return out


@cocotb.test()
async def every_length_good_and_bad(dut: Any) -> None:
    rng = random.Random(1)
    frames: list[Frame] = []
    for n in [*range(60, 84), 200, 1514]:
        payload = bytes(rng.getrandbits(8) for _ in range(n))
        bad = rng.random() < 0.3
        frames.append((with_fcs(payload, not bad), bad, False))
    got = await _run(dut, frames, 1)
    assert got == [(f[0][:-4], f[1]) for f in frames]


@cocotb.test()
async def cut_frames_are_bad(dut: Any) -> None:
    frames: list[Frame] = [
        (with_fcs(bytes(range(70))), False, True),
        (with_fcs(bytes(range(64))), False, False),
    ]
    got = await _run(dut, frames, 2)
    assert got[0][1] and not got[1][1]
    assert got[1][0] == bytes(range(64))


@cocotb.test()
async def frame_right_after_a_cut_frame_is_intact(dut: Any) -> None:
    """A start block that cuts a frame brings the next frame's beats in the following cycles."""
    rng = random.Random(4)
    frames: list[Frame] = []
    for n in range(60, 76):
        frames.append((with_fcs(bytes(rng.getrandbits(8) for _ in range(n))), False, True))
        frames.append((with_fcs(bytes(rng.getrandbits(8) for _ in range(64))), False, False))
    got = await _run(dut, frames, 3, stall=0.0)
    assert [bad for _, bad in got] == [True, False] * 16, "cut frames bad, the others good"
    assert [data for data, _ in got[1::2]] == [f[0][:-4] for f in frames[1::2]]


@cocotb.test()
async def runt_right_after_a_cut_frame_still_comes_out(dut: Any) -> None:
    """A one-beat runt in the cycle a cut frame's last beat leaves is not lost."""
    frames: list[Frame] = [
        (with_fcs(bytes(range(70))), False, True),
        (bytes(range(3)), False, True),  # too short to hold an FCS
        (with_fcs(bytes(range(64))), False, False),
    ]
    got = await _run(dut, frames, 6, stall=0.0)
    assert [bad for _, bad in got] == [True, True, False]
    assert got[2][0] == bytes(range(64))


@cocotb.test()
async def frames_at_the_closest_spacing_the_deframer_sends(dut: Any) -> None:
    """After a frame that ends normally, the next frame's first beat comes 2 cycles after its
    last beat at the earliest."""
    rng = random.Random(8)
    frames: list[Frame] = []
    for n in [*range(60, 76), 200]:
        bad = rng.random() < 0.3
        frames.append((with_fcs(bytes(rng.getrandbits(8) for _ in range(n)), not bad), bad, False))
    got = await _run(dut, frames, 8, stall=0.0, gap=1)
    assert got == [(f[0][:-4], f[1]) for f in frames]


@cocotb.test()
async def short_frame_after_a_cut_frame_gets_its_own_verdict(dut: Any) -> None:
    """The cut frame's verdict comes while the next frame waits for its own; it must be skipped."""
    rng = random.Random(9)
    frames: list[Frame] = []
    for n in range(1, 4):  # 5..7 bytes with the FCS: one beat that holds the whole FCS
        frames.append((with_fcs(bytes(rng.getrandbits(8) for _ in range(70))), False, True))
        frames.append((with_fcs(bytes(rng.getrandbits(8) for _ in range(n))), False, False))
    got = await _run(dut, frames, 9, stall=0.0)
    assert [bad for _, bad in got] == [True, False] * 3
    assert [data for data, _ in got[1::2]] == [f[0][:-4] for f in frames[1::2]]


def test_eth_rx_strip_fcs() -> None:
    run("eth_rx_strip_fcs", __file__)
