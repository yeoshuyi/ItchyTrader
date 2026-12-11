"""cocotb tests for line_demux: every frame reaches exactly the sinks its table entry names."""

from __future__ import annotations

import random
from typing import Any

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge, Timer

from sw.hal.match import Entry, Fields, Key, pack_table, route
from tb.lib.frames import FEED_GROUP, FEED_PORT, beats, feed_frame, mixed
from tb.runner import run

ENTRIES, SINKS, HOST = 6, 4, 0
IP_FULL, PORT_FULL = 0xFFFFFFFF, 0xFFFF
FEED_IP = int.from_bytes(bytes(map(int, FEED_GROUP.split("."))), "big")
TABLE = [
    # Market data: to the hot-path sink, mirrored to the host.
    Entry(
        Key(Fields(dst_ip=FEED_IP, dst_port=FEED_PORT), Fields(dst_ip=IP_FULL, dst_port=PORT_FULL)),
        0b0010,
        mirror=True,
    ),
    # A TCP port: to sink 2 only.
    Entry(
        Key(Fields(ip_proto=6, dst_port=5000), Fields(ip_proto=0xFF, dst_port=PORT_FULL)), 0b0100
    ),
    # ARP: to sink 3.
    Entry(Key(Fields(ethertype=0x0806), Fields(ethertype=0xFFFF)), 0b1000),
    # Disabled: would take everything.
    Entry(Key(enable=False), 0b1110),
    # Broadcast that is not ARP: dropped.
    Entry(Key(Fields(dst_mac=0xFFFFFFFFFFFF), Fields(dst_mac=0xFFFFFFFFFFFF))),
    # Any UDP: to sink 1 without a copy (behind the market-data entry).
    Entry(Key(Fields(ip_proto=17), Fields(ip_proto=0xFF)), 0b0010),
]


async def _start(dut: Any) -> None:
    Clock(dut.clk, 10, unit="ns").start()
    dut.rst.value = 1
    dut.s_axis_tvalid.value = 0
    dut.s_meta.value = 0
    dut.entries.value = pack_table(TABLE)
    await RisingEdge(dut.clk)
    await FallingEdge(dut.clk)
    dut.rst.value = 0


async def _play(
    dut: Any, frames: list[tuple[bytes, bool]], gap: float, seed: int
) -> list[list[tuple[bytes, bool, int, int]]]:
    """Drive frames (bytes, bad) with random gaps, each frame's index as its metadata; return
    what each sink received (bytes, bad, class, metadata)."""
    rng = random.Random(seed)
    received: list[list[tuple[bytes, bool, int, int]]] = [[] for _ in range(SINKS)]
    current = [b""] * SINKS
    queue: list[tuple[int, int, bool, bool, int] | None] = []
    for n, (frame, bad) in enumerate(frames):
        for data, keep, last in beats(frame):
            while rng.random() < gap:
                queue.append(None)
            queue.append((data, keep, last, bad and last, n))
    queue += [None] * 40
    for item in queue:
        dut.s_axis_tvalid.value = int(item is not None)
        if item is not None:
            data, keep, last, user, meta = item
            dut.s_axis_tdata.value, dut.s_axis_tkeep.value = data, keep
            dut.s_axis_tlast.value, dut.s_axis_tuser.value = int(last), int(user)
            dut.s_meta.value = meta
        await Timer(1, unit="ns")
        valid = int(dut.m_axis_tvalid.value)
        if valid:
            keep = int(dut.m_axis_tkeep.value)
            raw = int(dut.m_axis_tdata.value).to_bytes(8, "little")
            chunk = bytes(b for i, b in enumerate(raw) if keep >> i & 1)
            for s in range(SINKS):
                if valid >> s & 1:
                    current[s] += chunk
                    if int(dut.m_axis_tlast.value):
                        received[s].append(
                            (
                                current[s],
                                bool(int(dut.m_axis_tuser.value)),
                                int(dut.m_class.value),
                                int(dut.m_meta.value),
                            )
                        )
                        current[s] = b""
        await FallingEdge(dut.clk)
    assert not int(dut.overflow.value)
    return received


def _expected(frames: list[tuple[bytes, bool]]) -> list[list[tuple[bytes, bool, int, int]]]:
    out: list[list[tuple[bytes, bool, int, int]]] = [[] for _ in range(SINKS)]
    for n, (frame, bad) in enumerate(frames):
        sinks, cls = route(TABLE, frame, HOST)
        for s in range(SINKS):
            if sinks >> s & 1:
                out[s].append((frame, bad, cls, n))
    return out


@cocotb.test()
async def routes_mixed_traffic(dut: Any) -> None:
    await _start(dut)
    rng = random.Random(11)
    frames = [(mixed(rng), rng.random() < 0.1) for _ in range(400)]
    got = await _play(dut, frames, gap=0.15, seed=1)
    want = _expected(frames)
    assert got == want
    assert all(want), "every sink received frames"
    classes = {cls for sink in want for _, _, cls, _ in sink}
    assert classes >= {0, 1, 2, 5, ENTRIES}, "the main entries and the default were all used"


@cocotb.test()
async def keeps_up_with_back_to_back_frames(dut: Any) -> None:
    await _start(dut)
    rng = random.Random(12)
    frames = [(feed_frame(rng, rng.randrange(18, 60)), False) for _ in range(200)]
    assert await _play(dut, frames, gap=0.0, seed=2) == _expected(frames)


@cocotb.test()
async def runts_back_to_back_keep_their_metadata(dut: Any) -> None:
    """A runt is decided 2 cycles after its last beat, after the next frame has started."""
    await _start(dut)
    rng = random.Random(14)
    frames = [
        (bytes(rng.getrandbits(8) for _ in range(rng.randrange(1, 17))), True) for _ in range(60)
    ]
    frames += [(feed_frame(rng), False) for _ in range(5)]
    assert await _play(dut, frames, gap=0.0, seed=3) == _expected(frames)


@cocotb.test()
async def latency_from_the_first_beat(dut: Any) -> None:
    await _start(dut)
    frame = feed_frame(random.Random(13))
    for i, (data, keep, last) in enumerate(beats(frame)):
        dut.s_axis_tvalid.value = 1
        dut.s_axis_tdata.value, dut.s_axis_tkeep.value = data, keep
        dut.s_axis_tlast.value, dut.s_axis_tuser.value = int(last), 0
        await FallingEdge(dut.clk)
        dut.s_axis_tvalid.value = 0
        await Timer(1, unit="ns")
        if int(dut.m_axis_tvalid.value):
            assert i == 6, f"first beat out {i} cycles after the first beat in"
            return
    raise AssertionError("no output")


def test_line_demux() -> None:
    run(
        "line_demux",
        __file__,
        {"ENTRIES": ENTRIES, "SINKS": SINKS, "HOST_SINK": HOST, "META_W": 16},
    )
