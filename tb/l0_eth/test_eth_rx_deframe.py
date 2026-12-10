"""cocotb tests for eth_rx_deframe: aligned stream, early view, latency and malformed frames."""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Any

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, Timer

from tb.lib.baser import ERROR, IDLE, Block, encode
from tb.lib.eth import LaneStream, with_fcs
from tb.runner import run

Beat = tuple[int, bytes, bool, bool]  # cycle, bytes kept, tlast, tuser


@dataclass
class Seen:
    frames: list[list[Beat]] = field(default_factory=list)
    early: list[dict[int, int]] = field(default_factory=list)  # frame byte position -> value
    arrival: list[dict[int, int]] = field(default_factory=list)  # block number -> input cycle
    shift: list[int] = field(default_factory=list)
    prev_mismatches: int = 0


class Bench:
    def __init__(self, dut: Any) -> None:
        self.dut = dut
        self.cycle = 0
        self.seen = Seen()
        self._beats: list[Beat] = []
        self._last_early: int | None = None
        self.bad_blocks = 0
        Clock(dut.clk, 6.206, unit="ns").start()
        dut.in_valid.value = 0
        dut.rst.value = 0
        dut.lock.value = 1

    def _sample_registered(self) -> None:
        d = self.dut
        if not int(d.m_axis_tvalid.value):
            return
        keep = int(d.m_axis_tkeep.value)
        data = int(d.m_axis_tdata.value).to_bytes(8, "little")
        kept = bytes(b for i, b in enumerate(data) if keep >> i & 1)
        assert keep & (keep + 1) == 0, "tkeep must be contiguous from lane 0"
        beat = (self.cycle, kept, bool(int(d.m_axis_tlast.value)), bool(int(d.m_axis_tuser.value)))
        self._beats.append(beat)
        if beat[2]:
            self.seen.frames.append(self._beats)
            self._beats = []

    def _sample_early(self) -> None:
        d, s = self.dut, self.seen
        self.bad_blocks += int(d.bad_block.value)
        if int(d.sof.value):
            s.early.append({})
            s.arrival.append({})
            s.shift.append(-1)
            self._last_early = None
        if not int(d.early_valid.value):
            return
        blk, shift = int(d.early_blk.value), int(d.early_shift.value)
        data = int(d.early_bytes.value)
        lanes = int(d.early_n.value) if int(d.early_last.value) else 8
        s.shift[-1] = shift
        s.arrival[-1][blk] = self.cycle
        for i in range(lanes):
            s.early[-1][8 * blk + i - 4 * shift] = (data >> (8 * i)) & 0xFF
        if self._last_early is not None and int(d.early_prev.value) != self._last_early:
            s.prev_mismatches += 1
        self._last_early = data

    def drop_partial(self) -> None:
        self._beats = []

    async def step(self, block: Block | None) -> None:
        """One clock: sample what the last edge registered, then present `block` (or a gap)."""
        await FallingEdge(self.dut.clk)
        self.cycle += 1
        self._sample_registered()
        if block is not None:
            self.dut.in_header.value, self.dut.in_payload.value = block
        self.dut.in_valid.value = int(block is not None)
        await Timer(1, unit="ns")
        self._sample_early()

    async def feed(self, blocks: list[Block], gap_rate: float, seed: int) -> None:
        rng = random.Random(seed)
        queue = list(blocks)
        while queue:
            gap = self.cycle % 33 == 32 or rng.random() < gap_rate
            await self.step(None if gap else queue.pop(0))
        for _ in range(8):
            await self.step(None)


def _stream(seed: int, count: int) -> LaneStream:
    rng = random.Random(seed)
    s = LaneStream()
    for _ in range(count):
        payload = bytes(rng.getrandbits(8) for _ in range(rng.randint(60, 300)))
        s.add(with_fcs(payload), start_lane=rng.choice((0, 4)), gap=rng.randint(5, 20))
    return s


def _check_latency(seen: Seen) -> None:
    """Beat k leaves 1 cycle after block k (lane-0 start) or block k + 1 (lane-4 start)."""
    for beats, arrival, shift in zip(seen.frames, seen.arrival, seen.shift, strict=True):
        last_blk = max(arrival)
        for k, (cycle, _, last, _) in enumerate(beats):
            src = k + shift
            if src <= last_blk:
                assert cycle == arrival[src] + 1, (
                    f"beat {k} at {cycle}, block {src} at {arrival[src]}"
                )
            else:
                assert last and cycle == arrival[last_blk] + 2, (
                    "only a lane-4 tail beat comes later"
                )


@cocotb.test()
async def frames_early_view_and_latency(dut: Any) -> None:
    bench = Bench(dut)
    stream = _stream(1, 120)
    await bench.feed(stream.blocks(), gap_rate=0.15, seed=1)
    seen = bench.seen
    assert len(seen.frames) == len(stream.frames)
    for placed, beats, early in zip(stream.frames, seen.frames, seen.early, strict=True):
        assert b"".join(b[1] for b in beats) == placed.data
        assert not any(b[3] for b in beats)
        assert {p: v for p, v in early.items() if 0 <= p < len(placed.data)} == dict(
            enumerate(placed.data)
        ), "the early view must show every frame byte at its position"
    assert seen.prev_mismatches == 0
    assert set(seen.shift) == {0, 1}, "both start lanes must be exercised"
    _check_latency(seen)


@cocotb.test()
async def every_frame_end_alignment(dut: Any) -> None:
    """Frame lengths covering all 8 end lanes, for both start lanes, back to back."""
    bench = Bench(dut)
    s = LaneStream()
    rng = random.Random(2)
    for start in (0, 4):
        for length in range(60, 76):
            s.add(with_fcs(bytes(rng.getrandbits(8) for _ in range(length))), start, gap=5)
    await bench.feed(s.blocks(), gap_rate=0.0, seed=2)
    assert [b"".join(b[1] for b in f) for f in bench.seen.frames] == [p.data for p in s.frames]
    _check_latency(bench.seen)


def _word(lanes: list[int]) -> int:
    return sum(b << (8 * i) for i, b in enumerate(lanes))


@cocotb.test()
async def a_start_or_error_inside_a_frame_cuts_it_short(dut: Any) -> None:
    bench = Bench(dut)
    rng = random.Random(3)
    first = LaneStream()
    first.add(with_fcs(bytes(rng.getrandbits(8) for _ in range(100))), 0, gap=8)
    cut = first.blocks()[:6]  # start block and some data, no terminate
    second = LaneStream()
    good = with_fcs(bytes(rng.getrandbits(8) for _ in range(80)))
    second.add(good, 4, gap=0)
    blocks = cut + [b for b in second.blocks() if b != encode(_word([IDLE] * 8), 0xFF)]
    error_frame = LaneStream()
    error_frame.add(with_fcs(bytes(100)), 0, gap=8)
    eblocks = error_frame.blocks()
    eblocks[5] = encode(_word([ERROR] * 8), 0xFF)
    await bench.feed(blocks + eblocks, gap_rate=0.1, seed=3)
    frames = bench.seen.frames
    assert frames[0][-1][2:] == (True, True) and frames[0][-1][1] == b"", "cut frame ends in error"
    assert b"".join(b[1] for b in frames[1]) == good and not frames[1][-1][3]
    assert frames[2][-1][3], "an error block inside a frame marks it"


@cocotb.test()
async def reset_mid_frame_drops_it(dut: Any) -> None:
    bench = Bench(dut)
    s = LaneStream()
    s.add(with_fcs(bytes(range(200))), 0, gap=8)
    blocks = s.blocks()
    for b in blocks[:10]:
        await bench.step(b)
    dut.rst.value = 1
    await bench.step(None)
    dut.rst.value = 0
    bench.drop_partial()  # downstream resets with the deframer; its partial frame is gone too
    before = len(bench.seen.frames)
    rest = LaneStream()
    data = with_fcs(bytes(range(90)))
    rest.add(data, 0, gap=8)
    # The rest of the interrupted frame (data and terminate) arrives first and must be ignored.
    await bench.feed(blocks[10:] + rest.blocks(), 0.0, 4)
    assert [b"".join(b[1] for b in f) for f in bench.seen.frames[before:]] == [data]


@cocotb.test()
async def losing_block_lock_cuts_the_frame(dut: Any) -> None:
    """A receive reset drops lock with no invalid block; the blocks after relock are another
    frame's and must not be appended."""
    bench = Bench(dut)
    rng = random.Random(5)
    s = LaneStream()
    first = with_fcs(bytes(rng.getrandbits(8) for _ in range(300)))
    second = with_fcs(bytes(rng.getrandbits(8) for _ in range(100)))
    s.add(first, 0, gap=8)
    s.add(second, 4, gap=12)
    blocks = s.blocks()
    start = s.frames[0].start_char // 8
    for b in blocks[: start + 12]:
        await bench.step(b)
    dut.lock.value = 0
    for _ in range(6):
        await bench.step(None)
    dut.lock.value = 1
    await bench.feed(blocks[start + 25 :], 0.0, 5)  # the first frame's last blocks, then the next
    frames = bench.seen.frames
    assert len(frames) == 2, f"{len(frames)} frames"
    assert frames[0][-1][1:] == (b"", True, True), "the cut frame ends in a null beat with tuser"
    assert first.startswith(b"".join(b[1] for b in frames[0]))
    assert b"".join(b[1] for b in frames[1]) == second and not frames[1][-1][3]


@cocotb.test()
async def a_start_right_after_a_lane4_tail_is_dropped(dut: Any) -> None:
    """A lane-4 frame ending in lanes 5..7 sends a tail beat one cycle late; a lane-0 start in the
    next block (a gap of 1..3 bytes) would bring its frame too close behind it."""
    bench = Bench(dut)
    rng = random.Random(7)
    s = LaneStream()
    expected: list[bytes] = []
    dropped = 0
    for length in range(64, 72):  # FCS included; the terminate is in lane (4 + length) % 8
        a = with_fcs(bytes(rng.getrandbits(8) for _ in range(length - 4)))
        b = with_fcs(bytes(rng.getrandbits(8) for _ in range(60)))
        s.add(a, 4, gap=12)
        s.add(b, 0, gap=0)  # starts in the block after a's terminate
        expected.append(a)
        if length % 8 in (1, 2, 3):
            dropped += 1
        else:
            expected.append(b)
    await bench.feed(s.blocks(), gap_rate=0.2, seed=7)
    assert [b"".join(b[1] for b in f) for f in bench.seen.frames] == expected
    assert not any(f[-1][3] for f in bench.seen.frames)
    assert len(bench.seen.early) == len(expected), "a dropped start gives no sof"
    assert bench.bad_blocks == dropped, "each dropped start counts as a bad block"


def test_eth_rx_deframe() -> None:
    run("eth_rx_deframe", __file__)
