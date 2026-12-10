"""cocotb tests for pkt_inject: the stored frame, count times, gap cycles apart, without bubbles."""

from __future__ import annotations

import random
from typing import Any

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge

from tb.runner import run

WORDS = 32


async def _setup(dut: Any) -> None:
    Clock(dut.clk, 6, unit="ns").start()
    Clock(dut.wr_clk, 10, unit="ns").start()
    dut.wr_en.value = 0
    dut.start.value = 0
    dut.m_axis_tready.value = 1
    dut.rst.value = 1
    await ClockCycles(dut.clk, 2)
    await FallingEdge(dut.clk)
    dut.rst.value = 0


async def _load(dut: Any, frame: bytes) -> None:
    padded = frame.ljust(-(-len(frame) // 8) * 8, b"\0")
    for i in range(0, len(padded), 8):
        await FallingEdge(dut.wr_clk)
        dut.wr_addr.value = i // 8
        dut.wr_data.value = int.from_bytes(padded[i : i + 8], "little")
        dut.wr_en.value = 1
    await FallingEdge(dut.wr_clk)
    dut.wr_en.value = 0


async def _send(
    dut: Any, length: int, count: int, gap: int, rng: random.Random
) -> tuple[list[bytes], list[int]]:
    """Start the injector; returns the frames received and the idle cycles between them."""
    dut.len.value = length
    dut.count.value = count
    dut.gap.value = gap
    await FallingEdge(dut.clk)
    dut.start.value = 1
    await FallingEdge(dut.clk)
    dut.start.value = 0
    frames: list[bytes] = []
    gaps: list[int] = []
    current = b""
    in_frame = False
    idle = 0
    while int(dut.busy.value) or int(dut.m_axis_tvalid.value):
        dut.m_axis_tready.value = int(rng.random() < 0.7)
        await RisingEdge(dut.clk)
        valid = int(dut.m_axis_tvalid.value)
        assert valid or not in_frame, "tvalid dropped inside a frame"
        if not valid and frames:
            idle += 1
        if valid and int(dut.m_axis_tready.value):
            if not in_frame and frames:
                gaps.append(idle)
            in_frame = True
            keep = int(dut.m_axis_tkeep.value)
            data = int(dut.m_axis_tdata.value).to_bytes(8, "little")
            current += bytes(b for i, b in enumerate(data) if keep >> i & 1)
            if int(dut.m_axis_tlast.value):
                frames.append(current)
                current, in_frame, idle = b"", False, 0
        await FallingEdge(dut.clk)
    return frames, gaps


@cocotb.test()
async def frames_repeat_with_the_gap(dut: Any) -> None:
    await _setup(dut)
    rng = random.Random(9)
    frame = bytes(rng.getrandbits(8) for _ in range(WORDS * 8))
    await _load(dut, frame)
    for length, count, gap in [(60, 3, 0), (61, 2, 1), (64, 4, 5), (1, 2, 2), (WORDS * 8, 2, 3)]:
        frames, gaps = await _send(dut, length, count, gap, rng)
        assert frames == [frame[:length]] * count, f"len {length}"
        assert gaps == [gap] * (count - 1), f"len {length}: idle cycles {gaps}, want {gap}"


@cocotb.test()
async def start_is_ignored_while_busy(dut: Any) -> None:
    await _setup(dut)
    await _load(dut, bytes(range(64)))
    dut.len.value = 64
    dut.count.value = 2
    dut.gap.value = 0
    dut.m_axis_tready.value = 1
    beats = 0
    for _ in range(40):
        dut.start.value = 1
        await RisingEdge(dut.clk)
        beats += int(dut.m_axis_tvalid.value)
        await FallingEdge(dut.clk)
        dut.start.value = 0
        if not int(dut.busy.value):
            break
    assert beats == 16, "one start sends exactly count frames of 8 beats"


@cocotb.test()
async def a_length_beyond_the_buffer_is_ignored(dut: Any) -> None:
    """The beat counter only spans the buffer; a longer frame would never reach its last beat."""
    await _setup(dut)
    rng = random.Random(10)
    frame = bytes(rng.getrandbits(8) for _ in range(WORDS * 8))
    await _load(dut, frame)
    for length in (WORDS * 8 + 1, 4000, 0xFFFF, 0):
        dut.len.value = length
        dut.count.value = 1
        dut.gap.value = 0
        await FallingEdge(dut.clk)
        dut.start.value = 1
        await FallingEdge(dut.clk)
        dut.start.value = 0
        for _ in range(4):
            assert not int(dut.busy.value) and not int(dut.m_axis_tvalid.value), f"len {length}"
            await FallingEdge(dut.clk)
    frames, _ = await _send(dut, 100, 1, 0, rng)
    assert frames == [frame[:100]], "a valid length still runs afterwards"


def test_pkt_inject() -> None:
    run("pkt_inject", __file__, {"WORDS": WORDS})
