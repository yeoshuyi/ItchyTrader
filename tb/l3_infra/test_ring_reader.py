"""cocotb tests for ring_reader: records from model RAMs, streamed whole and with no gap."""

from __future__ import annotations

import random
from typing import Any

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge, Timer

from tb.runner import run

SLOTS, SLOT_WORDS = 8, 16  # 128-byte slots
HDR_W = 128


@cocotb.test()
async def streams_records_without_gaps(dut: Any) -> None:
    rng = random.Random(9)
    Clock(dut.clk, 10, unit="ns").start()
    dut.rst.value = 1
    dut.frame_rst.value = 0
    dut.head.value = 0
    dut.m_axis_tready.value = 1
    await RisingEdge(dut.clk)
    await FallingEdge(dut.clk)
    dut.rst.value = 0
    ram: dict[int, int] = {}
    hdr: dict[int, int] = {}
    records: list[bytes] = []
    for _ in range(150):
        length = rng.choice(
            [
                0,
                1,
                7,
                8,
                9,
                rng.randrange(1, SLOT_WORDS * 8 + 1),
                SLOT_WORDS * 8,
                SLOT_WORDS * 8 + 5,
            ]
        )
        records.append(bytes(rng.getrandbits(8) for _ in range(length)))
    good = [r for r in records if 0 < len(r) <= SLOT_WORDS * 8]
    head = written = 0
    got: list[bytes] = []
    current = b""
    in_frame = False
    pending_data = pending_hdr = None
    cycle = 0
    while (len(got) < len(good) or head != int(dut.tail.value)) and cycle < 20000:
        cycle += 1
        # The producer fills free slots and moves head on, in bursts.
        tail = int(dut.tail.value)
        while written < len(records) and (head - tail) % (2 * SLOTS) < SLOTS and rng.random() < 0.5:
            slot = head % SLOTS
            data = records[written].ljust(SLOT_WORDS * 8, b"\0")
            for k in range(SLOT_WORDS):
                ram[slot * SLOT_WORDS + k] = int.from_bytes(data[8 * k : 8 * k + 8], "little")
            hdr[slot] = len(records[written]) | (rng.getrandbits(64) << 64)
            head = (head + 1) % (2 * SLOTS)
            written += 1
        dut.head.value = head
        dut.ram_rd_data.value = pending_data if pending_data is not None else 0
        dut.hdr_rd_data.value = pending_hdr if pending_hdr is not None else 0
        dut.m_axis_tready.value = int(rng.random() < 0.7)
        await Timer(1, unit="ns")
        valid = int(dut.m_axis_tvalid.value)
        assert valid or not in_frame, f"cycle {cycle}: tvalid dropped inside a record"
        if valid and int(dut.m_axis_tready.value):
            keep = int(dut.m_axis_tkeep.value)
            raw = int(dut.m_axis_tdata.value).to_bytes(8, "little")
            current += bytes(b for i, b in enumerate(raw) if keep >> i & 1)
            in_frame = not int(dut.m_axis_tlast.value)
            if not in_frame:
                got.append(current)
                current = b""
        pending_data = (
            ram.get(int(dut.ram_rd_addr.value), 0) if int(dut.ram_rd_en.value) else pending_data
        )
        pending_hdr = (
            hdr.get(int(dut.hdr_rd_addr.value), 0) if int(dut.hdr_rd_en.value) else pending_hdr
        )
        await FallingEdge(dut.clk)
    assert got == good
    assert int(dut.bad_records.value) == len(records) - len(good)


@cocotb.test()
async def a_frame_reset_sends_the_record_in_progress_again_from_its_start(dut: Any) -> None:
    Clock(dut.clk, 10, unit="ns").start()
    dut.rst.value = 1
    dut.frame_rst.value = 0
    dut.head.value = 0
    dut.m_axis_tready.value = 1
    await RisingEdge(dut.clk)
    await FallingEdge(dut.clk)
    dut.rst.value = 0
    records = [bytes(range(100)), bytes(range(200, 220))]
    ram = {}
    hdr = {}
    for slot, record in enumerate(records):
        data = record.ljust(SLOT_WORDS * 8, b"\0")
        for k in range(SLOT_WORDS):
            ram[slot * SLOT_WORDS + k] = int.from_bytes(data[8 * k : 8 * k + 8], "little")
        hdr[slot] = len(record)
    dut.head.value = 2
    beats: list[tuple[bytes, bool]] = []
    pending_data = pending_hdr = 0
    reset_done = False
    for _ in range(200):
        dut.ram_rd_data.value, dut.hdr_rd_data.value = pending_data, pending_hdr
        cut = len(beats) == 3 and not reset_done  # three beats of the first record are out
        dut.frame_rst.value = int(cut)
        await Timer(1, unit="ns")
        if cut:
            assert not int(dut.m_axis_tvalid.value), "nothing leaves during a frame reset"
            reset_done = True
        if int(dut.m_axis_tvalid.value):
            keep = int(dut.m_axis_tkeep.value)
            raw = int(dut.m_axis_tdata.value).to_bytes(8, "little")
            beats.append(
                (
                    bytes(b for i, b in enumerate(raw) if keep >> i & 1),
                    bool(int(dut.m_axis_tlast.value)),
                )
            )
        if int(dut.ram_rd_en.value):
            pending_data = ram[int(dut.ram_rd_addr.value)]
        if int(dut.hdr_rd_en.value):
            pending_hdr = hdr[int(dut.hdr_rd_addr.value)]
        await FallingEdge(dut.clk)
    assert reset_done and not any(last for _, last in beats[:3]), "the cut record had no last beat"
    frames, current = [], b""
    for data, last in beats[3:]:
        current += data
        if last:
            frames.append(current)
            current = b""
    assert b"".join(d for d, _ in beats[:3]) == records[0][:24], "the cut record's first beats"
    assert frames == records, "then the cut record whole, and the next"
    assert int(dut.tail.value) == 2 and int(dut.bad_records.value) == 0


def test_ring_reader() -> None:
    run(
        "ring_reader", __file__, {"W": 64, "SLOTS": SLOTS, "SLOT_WORDS": SLOT_WORDS, "HDR_W": HDR_W}
    )
