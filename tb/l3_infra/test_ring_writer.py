"""cocotb tests for ring_writer: records through a model RAM to a model reader, with drops."""

from __future__ import annotations

import random
from typing import Any

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge, Timer

from tb.runner import run

SLOTS, SLOT_WORDS, HDR_W = 8, 8, 12


@cocotb.test()
async def records_reach_the_reader_whole_and_in_order(dut: Any) -> None:
    rng = random.Random(4)
    Clock(dut.clk, 10, unit="ns").start()
    dut.rst.value = 1
    dut.frame_rst.value = 0
    dut.in_valid.value = 0
    dut.tail.value = 0
    await RisingEdge(dut.clk)
    await FallingEdge(dut.clk)
    dut.rst.value = 0
    ram: dict[int, int] = {}
    hdr: dict[int, int] = {}
    sent: list[tuple[list[int], int]] = []  # (words, header) of every record offered
    got: list[tuple[list[int], int]] = []
    tail = 0
    schedule: list[tuple[int, bool, int] | None] = []
    for n in range(400):
        length = rng.choice([1, 2, rng.randrange(1, SLOT_WORDS + 1), SLOT_WORDS, SLOT_WORDS + 2])
        words = [(n << 16) | k for k in range(length)]
        header = rng.getrandbits(HDR_W)
        sent.append((words, header))
        for k, w in enumerate(words):
            schedule.append((w, k == length - 1, header))
            if rng.random() < 0.1:
                schedule.append(None)
        if rng.random() < 0.5:
            schedule += [None] * rng.randrange(1, 6)
    schedule += [None] * 40
    reader_busy = 0
    for cycle, item in enumerate(schedule):
        dut.tail.value = tail  # the reader's progress so far; it changes only between cycles
        dut.in_valid.value = int(item is not None)
        if item is not None:
            dut.in_data.value, dut.in_last.value, dut.in_hdr.value = item[0], int(item[1]), item[2]
        await Timer(1, unit="ns")
        if int(dut.ram_we.value):
            ram[int(dut.ram_addr.value)] = int(dut.ram_data.value)
        if int(dut.hdr_we.value):
            hdr[int(dut.hdr_addr.value)] = int(dut.hdr_data.value)
        # A slow reader with pauses, so the ring fills now and then.
        head = int(dut.head.value)
        if head != tail and reader_busy == 0 and rng.random() < 0.3:
            slot = tail % SLOTS
            header = hdr[slot]
            n = int(ram[slot * SLOT_WORDS]) >> 16
            length = len(sent[n][0])
            got.append(([ram[slot * SLOT_WORDS + k] for k in range(length)], header))
            tail = (tail + 1) % (2 * SLOTS)
            reader_busy = rng.randrange(0, 30) if cycle < len(schedule) // 2 else 0
        elif reader_busy:
            reader_busy -= 1
        await FallingEdge(dut.clk)
    drops, oversize = int(dut.drops.value), int(dut.oversize.value)
    # A record is read, dropped (the ring was full when it started) or oversize (kept, too long).
    assert len(got) + drops + oversize == len(sent), (len(got), drops, oversize, len(sent))
    assert oversize <= sum(len(w) > SLOT_WORDS for w, _ in sent)
    it = iter(sent)
    assert all(any(g == r for r in it) for g in got), "kept records arrive whole and in order"
    assert drops > 0 and oversize > 0 and len(got) > 100


@cocotb.test()
async def a_frame_reset_drops_the_record_in_progress_and_keeps_the_ring(dut: Any) -> None:
    Clock(dut.clk, 10, unit="ns").start()
    dut.rst.value = 1
    dut.frame_rst.value = 0
    dut.in_valid.value = 0
    dut.tail.value = 0
    await RisingEdge(dut.clk)
    await FallingEdge(dut.clk)
    dut.rst.value = 0
    ram: dict[int, int] = {}
    hdr: dict[int, int] = {}

    async def word(data: int, last: bool, header: int = 0, frame_rst: bool = False) -> None:
        dut.in_valid.value, dut.in_data.value = 1, data
        dut.in_last.value, dut.in_hdr.value = int(last), header
        dut.frame_rst.value = int(frame_rst)
        await Timer(1, unit="ns")
        if int(dut.ram_we.value):
            ram[int(dut.ram_addr.value)] = int(dut.ram_data.value)
        if int(dut.hdr_we.value):
            hdr[int(dut.hdr_addr.value)] = int(dut.hdr_data.value)
        await FallingEdge(dut.clk)
        dut.in_valid.value = dut.frame_rst.value = 0

    for n in range(2):  # two whole records
        await word(0xA0 + n, False)
        await word(0xB0 + n, True, header=n + 1)
    await word(0xC0, False)  # a record cut off after two words
    await word(0xC1, False)
    dut.frame_rst.value = 1
    await FallingEdge(dut.clk)
    dut.frame_rst.value = 0
    await word(0xD0, False)  # the next record takes its slot
    await word(0xD1, True, header=4)
    await word(0xE0, True, header=5, frame_rst=True)  # its last word meets a frame reset
    assert int(dut.head.value) == 3, "the cut records are not published; the ring is kept"
    assert [ram[2 * SLOT_WORDS + k] for k in range(2)] == [0xD0, 0xD1]
    assert hdr[2] == 4
    assert int(dut.drops.value) == 0 and int(dut.oversize.value) == 0
    await word(0xF0, True, header=6)
    assert int(dut.head.value) == 4 and ram[3 * SLOT_WORDS] == 0xF0


def test_ring_writer() -> None:
    run(
        "ring_writer", __file__, {"W": 32, "SLOTS": SLOTS, "SLOT_WORDS": SLOT_WORDS, "HDR_W": HDR_W}
    )
