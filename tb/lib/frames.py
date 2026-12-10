"""A mix of Ethernet frames (no FCS) for testing line-side classification."""

from __future__ import annotations

import random

from scapy.layers.inet import ICMP, IP, TCP, UDP, IPOption_NOP
from scapy.layers.l2 import ARP, Dot1Q, Ether

from sw.pktio import udp

FEED_GROUP, FEED_PORT = "239.1.1.1", 31001
HOST_MAC = "02:00:00:00:00:01"
MIN_FRAME = 60  # without the FCS


def _pad(frame: bytes) -> bytes:
    return frame.ljust(MIN_FRAME, b"\0")


def feed_frame(rng: random.Random, size: int | None = None) -> bytes:
    payload = bytes(
        rng.getrandbits(8) for _ in range(size if size is not None else rng.randrange(20, 400))
    )
    d = udp.Datagram(
        src_mac=bytes.fromhex("020000000099"),
        dst_mac=udp.multicast_mac(FEED_GROUP),
        src_ip="10.0.0.9",
        dst_ip=FEED_GROUP,
        src_port=50000,
        dst_port=FEED_PORT,
        payload=payload,
    )
    return _pad(udp.build(d))


def mixed(rng: random.Random) -> bytes:
    """One frame of a random kind, as the receive path might see it."""
    kind = rng.choice(
        [
            "feed",
            "feed",
            "tcp",
            "udp_other",
            "arp",
            "icmp",
            "vlan",
            "ip_options",
            "fragment",
            "short",
        ]
    )
    data = bytes(rng.getrandbits(8) for _ in range(rng.randrange(0, 200)))
    eth = Ether(dst=HOST_MAC, src="02:00:00:00:00:02")
    ip = IP(src="10.0.0.2", dst="10.0.0.1")
    if kind == "feed":
        return feed_frame(rng)
    if kind == "tcp":
        return _pad(bytes(eth / ip / TCP(sport=40000, dport=rng.choice([5000, 5001])) / data))
    if kind == "udp_other":
        return _pad(bytes(eth / ip / UDP(sport=1, dport=rng.choice([FEED_PORT, 53])) / data))
    if kind == "arp":
        return _pad(bytes(Ether(dst="ff:ff:ff:ff:ff:ff") / ARP(pdst="10.0.0.1")))
    if kind == "icmp":
        return _pad(bytes(eth / ip / ICMP() / data))
    if kind == "vlan":
        return _pad(bytes(eth / Dot1Q(vlan=5) / ip / UDP(dport=FEED_PORT) / data))
    if kind == "ip_options":
        return _pad(
            bytes(
                eth / IP(dst=FEED_GROUP, options=[IPOption_NOP()] * 4) / UDP(dport=FEED_PORT) / data
            )
        )
    if kind == "fragment":
        return _pad(
            bytes(eth / IP(dst=FEED_GROUP, frag=rng.choice([0, 3])) / UDP(dport=FEED_PORT) / data)
        )
    return bytes(rng.getrandbits(8) for _ in range(rng.randrange(1, 45)))  # a runt


def beats(frame: bytes) -> list[tuple[int, int, bool]]:
    """(tdata, tkeep, tlast) per beat, unused lanes zero."""
    out = []
    for i in range(0, len(frame), 8):
        chunk = frame[i : i + 8]
        out.append(
            (
                int.from_bytes(chunk.ljust(8, b"\0"), "little"),
                (1 << len(chunk)) - 1,
                i + 8 >= len(frame),
            )
        )
    return out
