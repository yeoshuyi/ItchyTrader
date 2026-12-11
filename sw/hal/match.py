"""The card's receive classifier, modelled: the header fields it reads from a frame, how a match
table entry compares them, and which sinks a table sends a frame to.

The NIC driver writes entries in this form, the mock card routes with it and the testbenches check
the RTL against it. `pack` gives the layout of the packed `line_pkg` structs the RTL holds."""

from __future__ import annotations

from dataclasses import dataclass

FIELD_BITS = 120  # hdr_fields_t
KEY_BITS = 1 + 2 * FIELD_BITS  # match_key_t
MAX_SINKS = 8
ENTRY_BITS = KEY_BITS + MAX_SINKS + 1  # match_entry_t


@dataclass(frozen=True)
class Fields:
    dst_mac: int = 0
    ethertype: int = 0
    ip_proto: int = 0
    dst_ip: int = 0
    dst_port: int = 0

    def pack(self) -> int:
        v = self.dst_mac
        for value, bits in (
            (self.ethertype, 16),
            (self.ip_proto, 8),
            (self.dst_ip, 32),
            (self.dst_port, 16),
        ):
            v = (v << bits) | value
        return v


@dataclass(frozen=True)
class Parsed:
    fields: Fields
    is_ipv4: bool
    has_port: bool


def parse(frame: bytes) -> Parsed:
    """The fields line_hdr_fields captures from a frame (no FCS), with the same rules."""
    b = frame + bytes(max(0, 38 - len(frame)))
    mac = int.from_bytes(b[0:6], "big") if frame else 0
    ethertype = int.from_bytes(b[12:14], "big") if len(frame) > 8 else 0
    if len(frame) <= 32:  # ends before the beat holding byte 37
        return Parsed(Fields(mac, ethertype), False, False)
    ipv4 = ethertype == 0x0800 and b[14] >> 4 == 4 and len(frame) >= 34
    port = (
        ipv4
        and len(frame) >= 38
        and b[14] & 0xF == 5
        and int.from_bytes(b[20:22], "big") & 0x1FFF == 0
        and b[23] in (6, 17)
    )
    fields = Fields(
        mac, ethertype, b[23], int.from_bytes(b[30:34], "big"), int.from_bytes(b[36:38], "big")
    )
    return Parsed(fields, ipv4, port)


@dataclass(frozen=True)
class Key:
    value: Fields = Fields()
    mask: Fields = Fields()
    enable: bool = True

    def pack(self) -> int:
        return (
            (int(self.enable) << (2 * FIELD_BITS))
            | (self.value.pack() << FIELD_BITS)
            | self.mask.pack()
        )

    def matches(self, p: Parsed) -> bool:
        if not self.enable:
            return False
        v, m, f = self.value, self.mask, p.fields
        if (f.dst_mac ^ v.dst_mac) & m.dst_mac or (f.ethertype ^ v.ethertype) & m.ethertype:
            return False
        if m.ip_proto and (not p.is_ipv4 or (f.ip_proto ^ v.ip_proto) & m.ip_proto):
            return False
        if m.dst_ip and (not p.is_ipv4 or (f.dst_ip ^ v.dst_ip) & m.dst_ip):
            return False
        return not (m.dst_port and (not p.has_port or (f.dst_port ^ v.dst_port) & m.dst_port))


@dataclass(frozen=True)
class Entry:
    key: Key
    sinks: int = 0
    mirror: bool = False

    def pack(self) -> int:
        return (self.key.pack() << (MAX_SINKS + 1)) | (self.sinks << 1) | int(self.mirror)


def pack_table(entries: list[Entry]) -> int:
    return sum(e.pack() << (i * ENTRY_BITS) for i, e in enumerate(entries))


def route(entries: list[Entry], frame: bytes, host_sink: int) -> tuple[int, int]:
    """(sink bitmask, deciding entry or len(entries)) for a frame."""
    p = parse(frame)
    for i, e in enumerate(entries):
        if e.key.matches(p):
            return e.sinks | (int(e.mirror) << host_sink), i
    return 1 << host_sink, len(entries)
