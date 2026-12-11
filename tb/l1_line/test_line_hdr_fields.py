"""cocotb tests for line_hdr_fields: the header fields of every kind of frame, once per frame."""

from __future__ import annotations

import random
from typing import Any

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge, Timer

from sw.hal.match import parse
from tb.lib.frames import beats, mixed
from tb.runner import run


@cocotb.test()
async def fields_of_mixed_frames(dut: Any) -> None:
    rng = random.Random(3)
    frames = [mixed(rng) for _ in range(300)]
    Clock(dut.clk, 10, unit="ns").start()
    dut.rst.value = 1
    dut.tvalid.value = 0
    await RisingEdge(dut.clk)
    await FallingEdge(dut.clk)
    dut.rst.value = 0
    schedule: list[tuple[int, int, bool] | None] = []
    expect_done_at: list[int] = []  # schedule index whose cycle done follows (1 or 2 later)
    for frame in frames:
        for i, beat in enumerate(beats(frame)):
            if rng.random() < 0.2:
                schedule.append(None)  # input gap
            schedule.append(beat)
            if i == 4:
                expect_done_at.append(len(schedule) - 1 + 1)
        if len(frame) <= 32:
            expect_done_at.append(len(schedule) - 1 + 2)
        schedule += [None] * rng.randrange(0, 2)
    schedule += [None] * 4
    done_cycles: list[int] = []
    got = []
    for cycle, item in enumerate(schedule):
        dut.tvalid.value = int(item is not None)
        if item is not None:
            dut.tdata.value, dut.tkeep.value, dut.tlast.value = item[0], item[1], int(item[2])
        await Timer(1, unit="ns")
        if int(dut.done.value):
            done_cycles.append(cycle)
            got.append(
                (int(dut.fields.value), bool(int(dut.is_ipv4.value)), bool(int(dut.has_port.value)))
            )
        await FallingEdge(dut.clk)
    assert done_cycles == expect_done_at, "done once per frame, at the stated latency"
    want = [(p.fields.pack(), p.is_ipv4, p.has_port) for p in map(parse, frames)]
    for i, (g, w) in enumerate(zip(got, want, strict=True)):
        assert g == w, f"frame {i} ({len(frames[i])} bytes): got {g}, want {w}"
    kinds = {(p.is_ipv4, p.has_port) for p in map(parse, frames)}
    assert kinds == {(False, False), (True, False), (True, True)}


def test_line_hdr_fields() -> None:
    run("line_hdr_fields", __file__)
