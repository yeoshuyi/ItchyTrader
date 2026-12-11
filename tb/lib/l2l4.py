"""Model of the cut-through header parsers (rtl/l2_pkt): what eth_parse, ipv4_parse and l4_parse
show for a frame of which `nbytes` bytes have arrived, frames of every kind to test them on, and
the layouts of their packed structs."""

from __future__ import annotations

import random
from dataclasses import dataclass, field

from scapy.layers.inet import ICMP, IP, TCP, UDP
from scapy.layers.inet6 import IPv6
from scapy.layers.l2 import ARP, Dot1Q, Ether
from scapy.packet import Packet, Raw

WIN = 80

ETH = (("dst", 48), ("src", 48), ("vlan", 1), ("tci", 16), ("ethertype", 16), ("l3_off", 8))
IPV4 = (
    ("ihl", 4), ("tos", 8), ("total_len", 16), ("id", 16), ("df", 1), ("mf", 1),
    ("frag_off", 13), ("ttl", 8), ("proto", 8), ("csum", 16), ("src", 32), ("dst", 32),
    ("csum_ok", 1), ("fragment", 1), ("l4_off", 8),
)  # fmt: skip
L4 = (
    ("udp", 1), ("tcp", 1), ("src_port", 16), ("dst_port", 16), ("csum", 16), ("udp_len", 16),
    ("seq", 32), ("ack", 32), ("data_off", 4), ("flags", 9), ("window", 16), ("urgent", 16),
    ("payload_off", 8),
)  # fmt: skip


def unpack(value: int, layout: tuple[tuple[str, int], ...]) -> dict[str, int]:
    """A packed struct's fields; the first field declared is the most significant."""
    out: dict[str, int] = {}
    for name, width in reversed(layout):
        out[name] = value & ((1 << width) - 1)
        value >>= width
    return out


def pack(fields: dict[str, int], layout: tuple[tuple[str, int], ...]) -> int:
    value = 0
    for name, width in layout:
        value = (value << width) | fields.get(name, 0)
    return value


@dataclass
class Parsed:
    eth_valid: bool = False
    eth: dict[str, int] = field(default_factory=dict)
    ipv4_valid: bool = False
    ipv4: dict[str, int] = field(default_factory=dict)
    l4_valid: bool = False
    l4: dict[str, int] = field(default_factory=dict)


def _int(data: bytes) -> int:
    return int.from_bytes(data, "big")


def parse(frame: bytes, nbytes: int, win: int = WIN) -> Parsed:
    """What the parsers show once `nbytes` bytes of `frame` are in the window."""
    p = Parsed()
    b = frame.ljust(max(win, 256), b"\0")
    if nbytes < 14:
        return p
    vlan = _int(b[12:14]) == 0x8100
    l3 = 18 if vlan else 14
    p.eth = {
        "dst": _int(b[0:6]),
        "src": _int(b[6:12]),
        "vlan": int(vlan),
        "tci": _int(b[14:16]) if vlan else 0,
        "ethertype": _int(b[16:18]) if vlan else _int(b[12:14]),
        "l3_off": l3,
    }
    p.eth_valid = nbytes >= l3
    if not (p.eth_valid and p.eth["ethertype"] == 0x0800):
        return p
    ihl = b[l3] & 0xF
    end = l3 + 4 * ihl
    if b[l3] >> 4 != 4 or ihl < 5 or end > win or nbytes < end:
        return p
    words = header_sum(b, l3)
    flags_frag = _int(b[l3 + 6 : l3 + 8])
    p.ipv4 = {
        "ihl": ihl,
        "tos": b[l3 + 1],
        "total_len": _int(b[l3 + 2 : l3 + 4]),
        "id": _int(b[l3 + 4 : l3 + 6]),
        "df": flags_frag >> 14 & 1,
        "mf": flags_frag >> 13 & 1,
        "frag_off": flags_frag & 0x1FFF,
        "ttl": b[l3 + 8],
        "proto": b[l3 + 9],
        "csum": _int(b[l3 + 10 : l3 + 12]),
        "src": _int(b[l3 + 12 : l3 + 16]),
        "dst": _int(b[l3 + 16 : l3 + 20]),
        "csum_ok": int(words == 0xFFFF),
        "fragment": int(bool(flags_frag & 0x3FFF)),
        "l4_off": end,
    }
    p.ipv4_valid = True
    proto, l4 = p.ipv4["proto"], end
    if p.ipv4["fragment"] or proto not in (6, 17):
        return p
    h = {"udp": int(proto == 17), "tcp": int(proto == 6)}
    h["src_port"], h["dst_port"] = _int(b[l4 : l4 + 2]), _int(b[l4 + 2 : l4 + 4])
    if proto == 17:
        h["udp_len"], h["csum"] = _int(b[l4 + 4 : l4 + 6]), _int(b[l4 + 6 : l4 + 8])
        end = l4 + 8
    else:
        data_off = b[l4 + 12] >> 4
        h.update(
            seq=_int(b[l4 + 4 : l4 + 8]),
            ack=_int(b[l4 + 8 : l4 + 12]),
            data_off=data_off,
            flags=(b[l4 + 12] & 1) << 8 | b[l4 + 13],
            window=_int(b[l4 + 14 : l4 + 16]),
            csum=_int(b[l4 + 16 : l4 + 18]),
            urgent=_int(b[l4 + 18 : l4 + 20]),
        )
        end = l4 + 4 * data_off
        if data_off < 5:
            return p
    h["payload_off"] = end
    if end > win or nbytes < end:
        return p
    p.l4, p.l4_valid = h, True
    return p


def random_frame(rng: random.Random) -> bytes:
    """A frame (no FCS) of one of many kinds: tagged or not, IPv4 with options, fragments, bad
    checksums, UDP, TCP with options, ICMP, ARP, IPv6, and headers too long for the window."""
    eth = Ether(dst=rng.randbytes(6), src=rng.randbytes(6))
    if rng.random() < 0.3:
        eth = eth / Dot1Q(prio=rng.randrange(8), vlan=rng.randrange(4096))
    kind = rng.randrange(10)
    if kind == 0:
        return bytes(eth / ARP())
    if kind == 1:
        return bytes(eth / IPv6() / UDP() / Raw(rng.randbytes(20)))
    options = rng.randbytes(4 * rng.choice([0, 0, 0, 1, 2, 5, 10]))
    if options and rng.random() < 0.3:  # all ones: the checksum's end-around carries every word
        options = b"\xff" * len(options)
    ones = rng.random() < 0.2
    ip = IP(
        src="255.255.255.255" if ones else ".".join(str(rng.randrange(256)) for _ in range(4)),
        dst=".".join(str(rng.randrange(256)) for _ in range(4)),
        id=rng.randrange(1 << 16),
        ttl=rng.randrange(1, 256),
        tos=rng.randrange(256),
        flags=rng.choice([0, 0, 0, "DF", "MF"]),
        frag=rng.choice([0, 0, 0, 0, rng.randrange(1, 1 << 13)]),
        options=[] if not options else [_raw_option(options)],
    )
    l4: Packet
    if kind == 2:
        l4 = ICMP()
    elif kind in (3, 4, 5):
        l4 = UDP(sport=rng.randrange(1 << 16), dport=rng.randrange(1 << 16))
    else:
        l4 = TCP(
            sport=rng.randrange(1 << 16),
            dport=rng.randrange(1 << 16),
            seq=rng.getrandbits(32),
            ack=rng.getrandbits(32),
            flags=rng.randrange(1 << 9),
            window=rng.randrange(1 << 16),
            urgptr=rng.randrange(1 << 16),
            options=[("NOP", None)] * (4 * rng.choice([0, 0, 1, 3, 5])),
        )
    frame = bytearray(bytes(eth / ip / l4 / Raw(rng.randbytes(rng.randrange(0, 60)))))
    l3 = 18 if frame[12:14] == b"\x81\x00" else 14
    if options:  # random option bytes, so the checksum sums are large; then a right checksum
        frame[l3 + 20 : l3 + 20 + len(options)] = options
        frame[l3 + 10 : l3 + 12] = b"\0\0"
        frame[l3 + 10 : l3 + 12] = (0xFFFF - header_sum(bytes(frame), l3)).to_bytes(2, "big")
    if rng.random() < 0.1:  # a wrong IPv4 header checksum
        frame[l3 + 10] ^= 1 << rng.randrange(8)
    return bytes(frame)


def raw_header_sum(frame: bytes, l3: int) -> int:
    """The plain sum of an IPv4 header's 16-bit words, all ihl of them."""
    ihl = frame[l3] & 0xF
    return sum(_int(frame[l3 + 2 * w : l3 + 2 * w + 2]) for w in range(2 * ihl))


def header_sum(frame: bytes, l3: int) -> int:
    """One's-complement sum of an IPv4 header's 16-bit words, all ihl of them."""
    words = raw_header_sum(frame, l3)
    while words >> 16:
        words = (words & 0xFFFF) + (words >> 16)
    return words


def _raw_option(data: bytes) -> object:
    from scapy.layers.inet import IPOption

    return IPOption(bytes([1]) * len(data))  # NOPs: always valid, any length


def check_against_scapy(frame: bytes) -> None:
    """The model of a whole frame agrees with scapy's own parse."""
    p = parse(frame, len(frame), win=256)
    pkt = Ether(frame)
    assert p.eth["dst"] == _int(bytes.fromhex(pkt.dst.replace(":", "")))
    if Dot1Q in pkt:
        assert p.eth["vlan"] and p.eth["tci"] == pkt[Dot1Q].prio << 13 | pkt[Dot1Q].vlan
    if IP not in pkt or p.eth["ethertype"] != 0x0800:
        assert not p.ipv4_valid
        return
    ip = pkt[IP]
    assert p.ipv4_valid
    assert (p.ipv4["ihl"], p.ipv4["ttl"], p.ipv4["proto"], p.ipv4["id"]) == (
        ip.ihl, ip.ttl, ip.proto, ip.id,
    )  # fmt: skip
    assert p.ipv4["frag_off"] == ip.frag and p.ipv4["mf"] == int(bool(ip.flags.MF))
    if p.ipv4["fragment"]:
        assert not p.l4_valid
        return
    if UDP in pkt and ip.proto == 17:
        assert p.l4_valid and p.l4["udp"] and p.l4["dst_port"] == pkt[UDP].dport
        assert p.l4["udp_len"] == pkt[UDP].len
    elif TCP in pkt and ip.proto == 6:
        t = pkt[TCP]
        assert p.l4_valid and p.l4["tcp"]
        assert (p.l4["seq"], p.l4["ack"], p.l4["data_off"], p.l4["flags"], p.l4["window"]) == (
            t.seq, t.ack, t.dataofs, int(t.flags), t.window,
        )  # fmt: skip
        assert p.l4["payload_off"] == p.ipv4["l4_off"] + 4 * t.dataofs
    else:
        assert not p.l4_valid


def window(frame: bytes, nbytes: int, rng: random.Random, win: int = WIN) -> int:
    """The window as the RTL holds it: the bytes seen so far, then stale bytes of no meaning."""
    seen = frame[: min(nbytes, win)]
    return int.from_bytes(seen + rng.randbytes(win - len(seen)), "little")


def cases(rng: random.Random, count: int) -> list[tuple[bytes, int]]:
    """Frames, each cut at a random number of bytes seen (often all of it)."""
    out = []
    for _ in range(count):
        frame = random_frame(rng)
        n = len(frame) if rng.random() < 0.4 else rng.randrange(0, len(frame) + 1)
        out.append((frame, min(n, 255)))
    return out
