"""The host's feed copy through the RTL: the book built from the card's receive ring equals the
book built straight from the pcap.

nic_core with a cable between its cages. The host software sends a synthetic SGX feed (with gaps,
duplicates and reordering, mixed with other traffic) out of port 1; it arrives on port 0, where the
match table sends the feed to the hot path and mirrors it into the host ring. The host's feed copy
(`sw.pktio.feed`) reads that ring and builds the book. The hot path must see exactly the feed, and
the host ring the feed and the rest.
"""

from __future__ import annotations

import random
from pathlib import Path
from typing import Any

import cocotb
from cocotb.task import bridge, resume
from cocotb.triggers import ClockCycles, RisingEdge

from sw.book.market import MarketBook
from sw.hal.match import route
from sw.hal.nic import HOST_SINK, Nic
from sw.pktio import pcap
from sw.pktio.feed import FeedCopy, book_from_pcap, feed_entry, market_state
from sw.pktio.port import FramePort
from tb.lib.frames import mixed
from tb.lib.nic_bench import start_nic_core
from tb.runner import run
from tools.synth_titan_feed.feed import Config, build, records

CONFIG = Config(seed=8, events=300, gaps=1, duplicates=1, reorders=1, heartbeats=2)


async def _hot_frames(dut: Any, out: list[bytes]) -> None:
    """Frames on port 0's hot output (no back-pressure)."""
    current = b""
    while True:
        await RisingEdge(dut.clk)
        if not int(dut.hot_rx_tvalid.value) & 1:
            continue
        keep = int(dut.hot_rx_tkeep.value) & 0xFF
        data = (int(dut.hot_rx_tdata.value) & ((1 << 64) - 1)).to_bytes(8, "little")
        current += bytes(b for i, b in enumerate(data) if keep >> i & 1)
        if int(dut.hot_rx_tlast.value) & 1:
            assert not int(dut.hot_rx_tuser.value) & 1, "a feed frame arrived damaged"
            out.append(current)
            current = b""


@cocotb.test()
async def the_book_through_the_card_equals_the_book_from_the_pcap(dut: Any) -> None:
    bus = await start_nic_core(dut)
    rng = random.Random(4)
    path = Path(f"build/sim/feed_copy_{rng.randrange(1 << 30)}.pcap")
    path.parent.mkdir(parents=True, exist_ok=True)
    pcap.write(path, records(build(CONFIG), CONFIG))
    feed = [r.frame for r in pcap.read(path)]
    rule = feed_entry(CONFIG.group, CONFIG.port)
    sent: list[bytes] = []
    for frame in feed:
        while rng.random() < 0.3:
            other = mixed(rng)
            sinks, _ = route([rule], other, HOST_SINK)
            if len(other) >= 60 and sinks == 1 << HOST_SINK:  # traffic the feed rule leaves alone
                sent.append(other)
        sent.append(frame)
    hot: list[bytes] = []
    cocotb.start_soon(_hot_frames(dut, hot))

    async def _wait(cycles: int) -> None:
        await ClockCycles(dut.host_clk, cycles)

    wait = resume(_wait)

    @bridge
    def host() -> tuple[MarketBook, int, int]:
        nic = Nic(bus)
        nic.set_match(0, 0, rule)
        out, into = FramePort(nic, 1), FramePort(nic, 0)
        copy = FeedCopy(MarketBook(), CONFIG.group, CONFIG.port)
        for frame in sent:
            while not out.send([frame]):
                copy.poll(into)
            copy.poll(into)
        for _ in range(40):
            wait(300)
            copy.poll(into)
            if into.stats.received == len(sent):
                break
        assert nic.counters(0).rx_drops == 0
        return copy.book, copy.stats.datagrams, into.stats.received

    book, datagrams, received = await host()
    reference = book_from_pcap(path, CONFIG.group, CONFIG.port)
    path.unlink()
    assert received == len(sent), "the host ring got the feed and the rest"
    assert datagrams == len(feed)
    assert hot == feed, "the hot path saw exactly the feed"
    assert market_state(book) == market_state(reference)
    assert market_state(reference)["depth"], "books with resting orders to compare"
    assert reference.sequencer.missing is not None, "both still wait for the dropped packet"
    book.give_up()
    reference.give_up()
    assert market_state(book) == market_state(reference), "and agree once they stop waiting"
    assert reference.stale


def test_top_nic_feed_copy() -> None:
    run("nic_core", __file__, tag="feed_copy")
