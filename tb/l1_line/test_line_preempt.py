"""cocotb tests for line_preempt: the cut sequence against the sink's frame state."""

from __future__ import annotations

from typing import Any

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge, Timer

from tb.runner import run

INPUTS = ("start", "sink_started", "sink_aborted", "last_taken")


async def _reset(dut: Any) -> None:
    Clock(dut.clk, 10, unit="ns").start()
    dut.rst.value = 1
    for name in INPUTS:
        getattr(dut, name).value = 0
    await RisingEdge(dut.clk)
    await FallingEdge(dut.clk)
    dut.rst.value = 0


async def _cycle(dut: Any, **pulses: int) -> tuple[int, int, int]:
    """Drive one cycle's inputs; return (active, send_last, done) as seen during it."""
    for name in INPUTS:
        getattr(dut, name).value = pulses.get(name, 0)
    await Timer(1, unit="ns")
    seen = (int(dut.active.value), int(dut.send_last.value), int(dut.done.value))
    await FallingEdge(dut.clk)
    return seen


@cocotb.test()
async def nothing_to_cut_when_the_sink_never_started(dut: Any) -> None:
    await _reset(dut)
    assert await _cycle(dut, start=1) == (0, 0, 0)
    assert await _cycle(dut) == (1, 0, 0)
    assert await _cycle(dut) == (0, 0, 1)
    assert await _cycle(dut) == (0, 0, 0)


@cocotb.test()
async def cut_waits_for_the_abort_then_sends_one_last_beat(dut: Any) -> None:
    await _reset(dut)
    await _cycle(dut, sink_started=1)  # the sink is inside a frame
    assert await _cycle(dut, start=1) == (0, 0, 0)
    for _ in range(3):  # the sink is paused: no abort yet
        assert await _cycle(dut) == (1, 0, 0)
    assert await _cycle(dut, sink_aborted=1) == (1, 0, 0)
    for _ in range(2):  # the dummy beat waits for the sink's tready
        assert await _cycle(dut) == (1, 1, 0)
    assert await _cycle(dut, last_taken=1) == (1, 1, 0)
    assert await _cycle(dut) == (0, 0, 1)
    assert await _cycle(dut) == (0, 0, 0)


@cocotb.test()
async def a_frame_that_ends_normally_leaves_nothing_to_cut(dut: Any) -> None:
    await _reset(dut)
    await _cycle(dut, sink_started=1)
    await _cycle(dut, last_taken=1)  # the frame ended
    assert await _cycle(dut, start=1) == (0, 0, 0)
    assert await _cycle(dut) == (1, 0, 0)
    assert await _cycle(dut) == (0, 0, 1)


def test_line_preempt() -> None:
    run("line_preempt", __file__)
