"""cocotb tests for byte_tap_field: one field from a frame's blocks, at every alignment.

Frames arrive as 8-byte blocks, aligned (lane 0 is frame byte 8k) or as the deframer's early view
of a frame starting in lane 0 or lane 4 (lane 0 is frame byte 8k - 4). Blocks have random gaps.
Each frame arms one field at a random position, at a random time once the frame has begun: while
its bytes are still to come, while they are on the bus, a block late, after the frame has ended,
or too late. The model gives, from the cycles the blocks arrive, the cycle valid (or missed) must
pulse and the value.
"""

from __future__ import annotations

import random
from typing import Any

import cocotb
import pytest
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge, Timer

from tb.lib.taps import outcome
from tb.runner import run


@cocotb.test()
async def fields_at_every_alignment(dut: Any) -> None:
    width = int(dut.W.value)
    rng = random.Random(width)
    Clock(dut.clk, 6206, unit="ps").start()
    dut.rst.value = 1
    dut.blk_valid.value = dut.arm.value = dut.cancel.value = 0
    dut.blk_idx.value = dut.pos.value = 0
    await RisingEdge(dut.clk)
    await FallingEdge(dut.clk)
    dut.rst.value = 0
    cycle = 0
    pulses: list[tuple[str, int, int]] = []

    async def watch() -> None:
        n = 0
        while True:
            await RisingEdge(dut.clk)
            await Timer(1, unit="ns")
            n += 1
            if int(dut.valid.value):
                pulses.append(("valid", n, int(dut.value.value)))
            if int(dut.missed.value):
                pulses.append(("missed", n, 0))

    cocotb.start_soon(watch())
    expected: list[tuple[str, int, int]] = []
    history: list[tuple[int, int]] = []
    for _ in range(300):
        frame = rng.randbytes(rng.randrange(width, 120))
        shift = rng.choice([0, 0, 4])  # lane-4 start in the early view
        data = bytes(shift) + frame
        blocks = [
            (data[k : k + 8].ljust(8, b"\0"), 8 * (k // 8) - shift) for k in range(0, len(data), 8)
        ]
        schedule: list[tuple[bytes, int] | None] = []
        for blk in blocks:
            schedule += [None] * rng.choice([0, 0, 0, 1, 3])
            schedule.append(blk)
        schedule += [None] * rng.randrange(0, 4)
        start = cycle
        arrivals = [start + i for i, s in enumerate(schedule) if s is not None]
        frame_blocks = [(a, b[1]) for a, b in zip(arrivals, blocks, strict=True)]
        pos = rng.randrange(0, len(frame) - width + 1)
        first = next(a for a, (_, i) in zip(arrivals, blocks, strict=True) if i + 8 > pos)
        arm = max(arrivals[0], first + rng.choice([-3, -1, 0, 0, 1, 2, 6]))  # in the frame
        arm = min(arm, start + len(schedule) - 1)
        kind, when = outcome(history + frame_blocks, pos, width, arm)
        value = int.from_bytes(frame[pos : pos + width], "big") if kind == "valid" else 0
        expected.append((kind, when, value))
        history += frame_blocks
        for i, item in enumerate(schedule):
            dut.blk_valid.value = int(item is not None)
            if item is not None:
                dut.blk.value = int.from_bytes(item[0], "little")
                dut.blk_idx.value = item[1]
            dut.arm.value = int(start + i == arm)
            dut.pos.value = pos
            await FallingEdge(dut.clk)
            cycle += 1
        dut.blk_valid.value = dut.arm.value = 0
        for _ in range(4):  # the outcome comes before the next frame's arm
            await FallingEdge(dut.clk)
            cycle += 1
    got = pulses  # watch counts rising edges: the edge closing stimulus cycle c is edge c + 1
    first = next((i for i, (g, e) in enumerate(zip(got, expected, strict=False)) if g != e), None)
    assert first is None and len(got) == len(expected), (
        first,
        got[first - 1 : first + 2] if first else len(got),
        expected[first - 1 : first + 2] if first else len(expected),
    )
    assert sum(k == "missed" for k, _, _ in expected) >= 10
    assert sum(k == "valid" for k, _, _ in expected) >= 150


@pytest.mark.parametrize("width", [1, 4, 8])
def test_byte_tap_field(width: int) -> None:
    run("byte_tap_field", __file__, {"W": width}, tag=f"w{width}")
