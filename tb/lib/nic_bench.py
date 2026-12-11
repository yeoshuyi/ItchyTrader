"""Shared pieces of the NIC testbenches: clocks and the frames sent through the cages."""

from __future__ import annotations

import random
from pathlib import Path
from typing import Any

from cocotb.triggers import Timer

from sw.pktio import pcap
from tb.lib.frames import mixed
from tools.synth_titan_feed.feed import Config, build, records


async def both_rx_clocks(dut: Any) -> None:
    """Both recovered clocks ([1:0]), at the line rate; Clock would toggle only bit 0."""
    while True:
        dut.rx_clk.value = 0b11
        await Timer(3103, unit="ps")
        dut.rx_clk.value = 0b00
        await Timer(3103, unit="ps")


def feed_and_mixed_frames(rng: random.Random) -> tuple[list[bytes], list[bytes]]:
    """About 20 synthetic market-data packets, read back from a pcap, and 20 frames of every kind
    (none below the Ethernet minimum)."""
    config = Config(seed=17, events=400)
    path = Path(f"build/sim/nic_feed_{rng.randrange(1 << 30)}.pcap")
    path.parent.mkdir(parents=True, exist_ok=True)
    pcap.write(path, records(build(config), config))
    feed = [r.frame for r in pcap.read(path)]
    path.unlink()
    other: list[bytes] = []
    while len(other) < 20:
        frame = mixed(rng)
        if len(frame) >= 60:
            other.append(frame)
    return feed, other
