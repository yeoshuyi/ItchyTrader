"""SoupBinTCP packets on a TCP byte stream: a 2-byte length (of the type byte and payload), the
packet type, its fields and, for data and debug packets, a payload.

`PacketReader` splits a stream that arrives in arbitrary pieces into whole packets.
"""

from __future__ import annotations

from collections.abc import Mapping

from sw.proto import codec
from sw.proto.codec import Decoded
from sw.proto.fields.soupbintcp import PROTOCOL
from sw.proto.model import Value

HEADER = PROTOCOL.message("packet_header")
MAX_PACKET = 0xFFFF


def encode(name: str, values: Mapping[str, Value] | None = None, payload: bytes = b"") -> bytes:
    """A whole packet, length prefix included."""
    body = codec.encode(PROTOCOL, name, values, payload)
    if len(body) > MAX_PACKET:
        raise ValueError(f"{name}: {len(body)} bytes does not fit a SoupBinTCP packet")
    return HEADER.encode({"packet_length": len(body)}) + body


def decode(packet: bytes) -> Decoded:
    """One whole packet, length prefix included."""
    if len(packet) < HEADER.length:
        raise ValueError("packet shorter than its length prefix")
    length = HEADER.decode(packet)["packet_length"]
    assert isinstance(length, int)
    if len(packet) != HEADER.length + length:
        raise ValueError(f"length prefix says {length} bytes, packet has {len(packet) - 2}")
    return codec.decode(PROTOCOL, packet[HEADER.length :])


class PacketReader:
    """Collects stream bytes and returns each packet once it is complete."""

    def __init__(self) -> None:
        self._buffer = bytearray()

    def feed(self, data: bytes) -> list[Decoded]:
        self._buffer += data
        packets: list[Decoded] = []
        while len(self._buffer) >= HEADER.length:
            length = int.from_bytes(self._buffer[: HEADER.length], "big")
            end = HEADER.length + length
            if len(self._buffer) < end:
                break
            packets.append(decode(bytes(self._buffer[:end])))
            del self._buffer[:end]
        return packets

    @property
    def pending(self) -> int:
        """Bytes held for a packet that is not complete yet."""
        return len(self._buffer)
