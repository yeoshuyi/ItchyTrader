"""Tests of the host's feed copy on the mock card: the book built through the card's receive ring
equals the book built straight from the pcap, with gaps, duplicates and reordering in the feed."""

from __future__ import annotations

import random
from pathlib import Path

from sw.book.market import MarketBook
from sw.hal.mock_nic import MockNic
from sw.hal.nic import Nic, RxFrame
from sw.pktio import pcap, udp
from sw.pktio.feed import FeedCopy, book_from_frames, book_from_pcap, feed_entry, market_state
from sw.pktio.port import FramePort
from tools.synth_titan_feed.feed import Config, build, records

CONFIG = Config(seed=5, events=1500, gaps=2, duplicates=3, reorders=3, heartbeats=4)


def noise(rng: random.Random) -> bytes:
    """Traffic on the feed port that is not the feed: another group, another UDP port, ARP."""
    kind = rng.randrange(3)
    if kind == 2:
        return bytes.fromhex("ffffffffffff0200000000020806") + bytes(46)
    group, port = ("239.1.1.2", CONFIG.port) if kind == 0 else (CONFIG.group, 53)
    return udp.build(
        udp.Datagram(
            src_mac=bytes.fromhex("020000000002"),
            dst_mac=udp.multicast_mac(group),
            src_ip="10.0.0.2",
            dst_ip=group,
            src_port=1,
            dst_port=port,
            payload=rng.randbytes(40),
        )
    )


def test_the_book_through_the_card_equals_the_book_from_the_pcap(tmp_path: Path) -> None:
    feed = build(CONFIG)
    path = tmp_path / "feed.pcap"
    pcap.write(path, records(feed, CONFIG))
    frames = [r.frame for r in pcap.read(path)]
    rng = random.Random(3)
    card = MockNic()
    nic = Nic(card)
    nic.set_match(0, 0, feed_entry(CONFIG.group, CONFIG.port))
    port = FramePort(nic, 0)
    copy = FeedCopy(MarketBook(), CONFIG.group, CONFIG.port)
    others = 0
    for frame in frames:
        if rng.random() < 0.2:
            card.arrive(0, noise(rng))
            others += 1
        card.arrive(0, frame)
        if rng.random() < 0.1:
            copy.poll(port)  # the host keeps up, in bursts
    copy.poll(port)
    reference = book_from_pcap(path, CONFIG.group, CONFIG.port)
    assert market_state(copy.book) == market_state(reference)
    assert len(market_state(reference)["depth"]) >= 4, "books with resting orders to compare"
    assert reference.stale, "the gaps left the book stale, through the card too"
    assert copy.stats.datagrams == len(frames) and copy.stats.other == others
    assert card.hot[0] == frames, "the hot path saw exactly the feed"
    assert nic.counters(0).rx_drops == 0


def test_bad_and_malformed_frames_are_counted_and_left_out() -> None:
    feed = build(Config(seed=2, events=50))
    frames = [r.frame for r in records(feed, Config(seed=2, events=50))]
    copy = FeedCopy(MarketBook(), CONFIG.group, CONFIG.port)
    copy.on_frame(RxFrame(frames[0], 0, bad=True, ts_sof=0))
    broken = udp.build(
        udp.Datagram(
            src_mac=bytes(6),
            dst_mac=udp.multicast_mac(CONFIG.group),
            src_ip="10.0.0.1",
            dst_ip=CONFIG.group,
            src_port=1,
            dst_port=CONFIG.port,
            payload=b"\x01\x02",
        )
    )
    copy.on_bytes(broken)
    for frame in frames:
        copy.on_bytes(frame)
    assert (copy.stats.bad_fcs, copy.stats.malformed) == (1, 1)
    assert market_state(copy.book) == market_state(
        book_from_frames(frames, CONFIG.group, CONFIG.port)
    )


def test_the_feed_entry_mirrors_only_the_feed() -> None:
    entry = feed_entry("239.1.1.1", 31001)
    assert entry.mirror and entry.sinks == 0b10
    assert entry.key.value.ip_proto == 17 and entry.key.value.dst_ip == 0xEF010101
