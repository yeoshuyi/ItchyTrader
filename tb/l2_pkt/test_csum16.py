"""cocotb tests for csum16: checksums of random byte ranges of streamed frames, vs Python.

Ranges start at every byte alignment and are armed at random times before their first beat,
between frames for the next frame, or with a frame's last beat. Beats have gaps.
"""

from __future__ import annotations

import random
from typing import Any

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge, Timer

from tb.lib.csum import checksum, ones_sum
from tb.runner import run


def _fold_carries(frame: bytes, start: int, length: int) -> bool:
    """Whether csum16's first fold carries: its words are on the frame's even-offset grid."""
    data = bytes(b if start <= i < start + length else 0 for i, b in enumerate(frame))
    data += bytes(len(data) % 2)
    v = sum(int.from_bytes(data[i : i + 2], "big") for i in range(0, len(data), 2))
    return (v & 0xFFFF) + (v >> 16) > 0xFFFF


@cocotb.test()
async def ranges_at_every_alignment(dut: Any) -> None:
    rng = random.Random(27)
    Clock(dut.clk, 6206, unit="ps").start()
    dut.rst.value = 1
    dut.s_axis_tvalid.value = dut.arm.value = 0
    dut.start.value = dut.len.value = dut.init.value = 0
    await RisingEdge(dut.clk)
    await FallingEdge(dut.clk)
    dut.rst.value = 0
    got: list[tuple[int, int]] = []

    async def watch() -> None:
        while True:
            await RisingEdge(dut.clk)
            await Timer(1, unit="ns")
            if int(dut.done.value):
                got.append((int(dut.sum.value), int(dut.csum.value)))

    cocotb.start_soon(watch())
    frames = []
    carries = 0
    while carries < 30:  # ranges whose word sum's fold carries: rare, so picked on purpose
        frame = bytes(b | 0xF0 for b in rng.randbytes(rng.randrange(40, 200)))
        start = rng.randrange(len(frame) // 2)
        length = rng.randrange(1, len(frame) - start + 1)
        if _fold_carries(frame, start, length):
            frames.append((frame, start, length, rng.randrange(1 << 16)))
            carries += 1
    for _ in range(400):
        frame = rng.randbytes(rng.randrange(1, 200))
        if rng.random() < 0.2:  # mostly ones: the folds carry
            frame = bytes(b | rng.choice([0xFF, 0xFF, 0xFF, 0x7F]) for b in frame)
        start = rng.randrange(len(frame))
        length = rng.randrange(1, len(frame) - start + 1)
        frames.append((frame, start, length, rng.randrange(1 << 16)))
    # Where each range is armed: between frames (-1), with a beat of its frame before the range's
    # first beat (k), or with the previous frame's last beat ("last").
    when: list[int | str] = []
    for i, (_, start, _, _) in enumerate(frames):
        options: list[int | str] = [-1, *range(start // 8)]
        if i > 0:
            options.append("last")
        when.append(rng.choice(options))
    want = [(ones_sum(f[s : s + n], i), checksum(f[s : s + n], i)) for f, s, n, i in frames]
    alignments = {s % 8 for _, s, _, _ in frames}

    def drive_arm(i: int) -> None:
        _, start, length, init = frames[i]
        dut.arm.value = 1
        dut.start.value, dut.len.value, dut.init.value = start, length, init

    for i, (frame, _, _, _) in enumerate(frames):
        if when[i] == -1:
            drive_arm(i)
            await FallingEdge(dut.clk)
            dut.arm.value = 0
        beats = [frame[j : j + 8] for j in range(0, len(frame), 8)]
        for k, data in enumerate(beats):
            while rng.random() < 0.2:
                dut.s_axis_tvalid.value = 0
                await FallingEdge(dut.clk)
            dut.s_axis_tdata.value = int.from_bytes(data.ljust(8, b"\x5a"), "little")
            dut.s_axis_tkeep.value = (1 << len(data)) - 1
            dut.s_axis_tlast.value = int(k == len(beats) - 1)
            dut.s_axis_tvalid.value = 1
            dut.arm.value = 0
            if when[i] == k:
                drive_arm(i)
            if k == len(beats) - 1 and i + 1 < len(frames) and when[i + 1] == "last":
                drive_arm(i + 1)
            await FallingEdge(dut.clk)
        dut.s_axis_tvalid.value = 0
        dut.arm.value = 0
        for _ in range(rng.choice([0, 1, 3])):
            await FallingEdge(dut.clk)
    for _ in range(3):
        await FallingEdge(dut.clk)
    assert got == want, next(
        (i, g, w) for i, (g, w) in enumerate(zip(got, want, strict=False)) if g != w
    )
    assert alignments == set(range(8))
    assert {w for w in when if not isinstance(w, int) or w < 0} == {-1, "last"}


def test_csum16() -> None:
    run("csum16", __file__)
