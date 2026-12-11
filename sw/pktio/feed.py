"""The host's copy of the market-data feed: the frames the card mirrors into a receive ring,
applied to the order book.

The card's match table sends the feed's multicast group to the hot path and, with the mirror bit,
to the host ring too (`feed_entry`), so the book is built from the frames the FPGA triggers on.
`FeedCopy` takes the frames a port receives, keeps the feed's UDP datagrams and gives their
payloads to `sw.book.MarketBook`. Everything else on the port (ARP, other traffic) is counted and
left alone, and so are frames that arrived with a bad FCS.
"""

from __future__ import annotations

import ipaddress
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from sw.book.market import MarketBook, Update
from sw.book.order_book import BUY, SELL
from sw.hal.match import Entry, Fields, Key
from sw.hal.nic import HOT_SINK, RxFrame
from sw.pktio import pcap, udp
from sw.pktio.port import FramePort

IP_PROTO_UDP = 17


def feed_entry(group: str, port: int) -> Entry:
    """Match table entry: the feed's group and UDP port to the hot path, mirrored to the host."""
    value = Fields(ip_proto=IP_PROTO_UDP, dst_ip=int(ipaddress.IPv4Address(group)), dst_port=port)
    mask = Fields(ip_proto=0xFF, dst_ip=0xFFFFFFFF, dst_port=0xFFFF)
    return Entry(Key(value, mask), sinks=1 << HOT_SINK, mirror=True)


@dataclass
class FeedStats:
    datagrams: int = 0
    bad_fcs: int = 0  # dropped: the frame arrived damaged
    malformed: int = 0  # dropped: addressed to the feed, but not a valid IPv4/UDP datagram
    other: int = 0  # not the feed: left alone


class FeedCopy:
    def __init__(self, book: MarketBook, group: str, port: int) -> None:
        self.book = book
        self.group = group
        self.port = port
        self.stats = FeedStats()

    def on_frame(self, frame: RxFrame) -> list[Update]:
        if frame.bad:
            self.stats.bad_fcs += 1
            return []
        return self.on_bytes(frame.data)

    def on_bytes(self, data: bytes) -> list[Update]:
        try:
            datagram = udp.parse(data)
        except udp.FrameError:
            self.stats.other += 1
            return []
        if datagram.dst_ip != self.group or datagram.dst_port != self.port:
            self.stats.other += 1
            return []
        self.stats.datagrams += 1
        try:
            return self.book.on_datagram(datagram.payload)
        except ValueError:
            self.stats.malformed += 1
            return []

    def poll(self, port: FramePort) -> list[Update]:
        """Apply every frame waiting on the card port; returns what changed."""
        updates: list[Update] = []
        for frame in port.receive():
            updates += self.on_frame(frame)
        return updates


def book_from_frames(frames: Iterable[bytes], group: str, port: int) -> MarketBook:
    """The book built straight from frames, as a reference."""
    copy = FeedCopy(MarketBook(), group, port)
    for frame in frames:
        copy.on_bytes(frame)
    return copy.book


def book_from_pcap(path: Path, group: str, port: int) -> MarketBook:
    return book_from_frames((r.frame for r in pcap.read(path)), group, port)


def market_state(book: MarketBook) -> dict[str, Any]:
    """Everything two books must agree on: directory, every book's depth, trust and sequencing."""
    return {
        "instruments": {k: asdict(v) for k, v in sorted(book.instruments.items())},
        "depth": {
            k: (b.depth(BUY), b.depth(SELL))
            for k, b in sorted(book.books.items())
            if b.depth(BUY) or b.depth(SELL)
        },
        "stale": book.stale,
        "problems": list(book.problems),
        "expected": book.sequencer.expected,
        "gaps": list(book.sequencer.gaps),
    }
