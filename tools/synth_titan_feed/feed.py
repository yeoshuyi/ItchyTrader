"""Pack a synthetic market into MoldUDP64 packets and Ethernet frames, with feed impairments.

Packet sizes vary at random (some are filled to the maximum UDP payload), so messages start at
every byte alignment of the 64-bit datapath. On top of the clean, gap-free sequence the feed can
drop packets (gaps), send packets twice (duplicates), swap neighbours (out of order) and send
heartbeats; it always ends with an end-of-session packet.
"""

from __future__ import annotations

import random
from collections.abc import Iterator
from dataclasses import dataclass, field

from sw.pktio import pcap, udp
from sw.proto.moldudp64 import BLOCK, HEADER, MAX_PAYLOAD, Packet
from tools.synth_titan_feed.market import Market

START_NS = 1_798_675_200 * 1_000_000_000  # 2027-01-01 00:00 UTC


@dataclass(frozen=True)
class Config:
    seed: int = 1
    events: int = 5000
    instruments: int = 8
    session: str = "SYNTH00001"
    gaps: int = 0
    duplicates: int = 0
    reorders: int = 0
    heartbeats: int = 0
    src_mac: bytes = bytes.fromhex("020000000001")
    src_ip: str = "10.0.0.1"
    group: str = "239.1.1.1"
    src_port: int = 50000
    port: int = 31001


@dataclass
class Feed:
    packets: list[Packet]  # the clean sequence, in order
    sent: list[tuple[int, Packet]]  # (time in ns, packet) as transmitted, impairments applied
    dropped: list[int] = field(default_factory=list)  # sequence numbers of dropped packets
    duplicated: list[int] = field(default_factory=list)
    reordered: list[int] = field(default_factory=list)  # first of each swapped pair

    @property
    def messages(self) -> list[bytes]:
        return [m for p in self.packets for m in p.messages]


def _packetise(rng: random.Random, session: str, messages: list[bytes]) -> list[Packet]:
    packets: list[Packet] = []
    sequence = 1
    i = 0
    while i < len(messages):
        target = (
            MAX_PAYLOAD if rng.random() < 0.1 else rng.randrange(HEADER.length + 8, MAX_PAYLOAD)
        )
        size = HEADER.length
        batch: list[bytes] = []
        while i < len(messages):
            need = BLOCK.length + len(messages[i])
            if batch and size + need > target:
                break
            batch.append(messages[i])
            size += need
            i += 1
        packets.append(Packet(session, sequence, tuple(batch)))
        sequence += len(batch)
    return packets


def build(config: Config) -> Feed:
    rng = random.Random(config.seed)
    market = Market(rng, config.instruments, START_NS)
    messages = market.session_start()
    for _ in range(config.events):
        messages += market.step()
    messages += market.session_end()
    packets = _packetise(rng, config.session, messages)
    gap_ns = (market.now_ns - START_NS) // max(len(packets), 1)
    sent = [(START_NS + (i + 1) * gap_ns, p) for i, p in enumerate(packets)]
    feed = Feed(packets, sent)
    _impair(rng, config, feed)
    last_time = feed.sent[-1][0] if feed.sent else START_NS
    end = Packet(config.session, packets[-1].next_sequence if packets else 1, end_of_session=True)
    feed.sent.append((last_time + 1000, end))
    return feed


def _impair(rng: random.Random, config: Config, feed: Feed) -> None:
    """Drop, duplicate and swap packets of `feed.sent`, and add heartbeats; record what was done."""
    inner = range(1, len(feed.sent) - 2)  # keep the first and last packets as they are
    picks = rng.sample(inner, min(len(inner), config.gaps + config.duplicates + config.reorders))
    drops = set(picks[: config.gaps])
    dups = set(picks[config.gaps : config.gaps + config.duplicates])
    swaps = set(picks[config.gaps + config.duplicates :])
    out: list[tuple[int, Packet]] = []
    i = 0
    while i < len(feed.sent):
        time_ns, packet = feed.sent[i]
        if i in swaps and i + 1 < len(feed.sent) and i + 1 not in drops:
            later_time, later = feed.sent[i + 1]
            out += [(time_ns, later), (later_time, packet)]
            feed.reordered.append(packet.sequence)
            i += 2
            continue
        if i in drops:
            feed.dropped.append(packet.sequence)
        else:
            out.append((time_ns, packet))
            if i in dups:
                out.append((time_ns + 500, packet))
                feed.duplicated.append(packet.sequence)
        i += 1
    for _ in range(config.heartbeats):
        k = rng.randrange(1, len(out))
        time_ns, before = out[k - 1]
        out.insert(k, (time_ns + 1, Packet(before.session, before.next_sequence)))
    feed.sent = out


def records(feed: Feed, config: Config) -> Iterator[pcap.Record]:
    """The feed's packets as Ethernet frames to the multicast group."""
    for ip_id, (time_ns, packet) in enumerate(feed.sent):
        datagram = udp.Datagram(
            src_mac=config.src_mac,
            dst_mac=udp.multicast_mac(config.group),
            src_ip=config.src_ip,
            dst_ip=config.group,
            src_port=config.src_port,
            dst_port=config.port,
            payload=packet.encode(),
            ip_id=ip_id & 0xFFFF,
        )
        yield pcap.Record(time_ns, udp.build(datagram))
