"""cocotb tests for line_ts: each frame's stamp, at its first beat or its mark, held to its end."""

from __future__ import annotations

import random
from dataclasses import dataclass
from typing import Any

import cocotb
import pytest
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge, Timer

from tb.runner import run


@dataclass
class Cycle:
    mark: bool = False
    tvalid: bool = False
    tready: bool = True
    tlast: bool = False
    frame: int = -1  # the frame a taken beat belongs to


def _schedule(rng: random.Random, frames: int) -> tuple[list[Cycle], list[int]]:
    """Cycles of random frames with idles, tvalid gaps and back-pressure. Each frame's mark falls
    in its lead-in or on the cycle its first beat is taken. Returns the cycles and, per frame, the
    index of its mark cycle."""
    cycles: list[Cycle] = []
    marks: list[int] = []
    for f in range(frames):
        lead = [Cycle() for _ in range(rng.randrange(0, 3))]
        beats: list[Cycle] = []
        for b in range(rng.randrange(1, 7)):
            for _ in range(rng.randrange(0, 3)):  # waiting: no tvalid, or tvalid without tready
                beats.append(Cycle(tvalid=b == 0 and rng.random() < 0.5, tready=False))
            beats.append(Cycle(tvalid=True, tready=True, frame=f))
        beats[-1].tlast = True
        take = next(i for i, c in enumerate(beats) if c.frame == f)
        where = rng.randrange(0, len(lead) + take + 1)
        (lead + beats)[where].mark = True
        marks.append(len(cycles) + where)
        cycles += lead + beats
    return cycles, marks


@cocotb.test()
async def stamps_frames(dut: Any) -> None:
    use_mark = bool(int(dut.USE_MARK.value))
    rng = random.Random(7 + use_mark)
    cycles, marks = _schedule(rng, 80)
    Clock(dut.clk, 10, unit="ns").start()
    dut.rst.value = 1
    for name in ("tvalid", "tlast", "mark", "now"):
        getattr(dut, name).value = 0
    dut.tready.value = 1
    await RisingEdge(dut.clk)
    await FallingEdge(dut.clk)
    dut.rst.value = 0
    stamps: dict[int, int] = {}
    in_frame = False
    for i, c in enumerate(cycles):
        await FallingEdge(dut.clk)
        dut.now.value = 1000 + i
        dut.mark.value = int(c.mark)
        dut.tvalid.value = int(c.tvalid)
        dut.tready.value = int(c.tready)
        dut.tlast.value = int(c.tlast)
        await Timer(1, unit="ns")
        if c.tvalid:
            assert int(dut.first.value) == (not in_frame), f"cycle {i}: first"
        if c.frame >= 0:  # a beat is taken
            if not in_frame:
                stamps[c.frame] = 1000 + (marks[c.frame] if use_mark else i)
            assert int(dut.ts_sof.value) == stamps[c.frame], f"cycle {i}: frame {c.frame}"
            in_frame = not c.tlast
    assert len(stamps) == 80


@pytest.mark.parametrize("use_mark", [0, 1])
def test_line_ts(use_mark: int) -> None:
    run("line_ts", __file__, {"TS_W": 32, "USE_MARK": use_mark}, tag=f"mark{use_mark}")
