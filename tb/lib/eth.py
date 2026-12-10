"""Ethernet frame helpers for testbenches: FCS and XGMII-style lane streams."""

from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass

from tb.lib.baser import IDLE, START, TERM, Block, encode

PREAMBLE_SFD = bytes([0x55] * 6 + [0xD5])

Char = tuple[int, int]  # (byte, is_control)


def fcs(payload: bytes) -> bytes:
    """The 4 FCS bytes of a frame, in wire order."""
    return struct.pack("<I", zlib.crc32(payload))


def with_fcs(payload: bytes, good: bool = True) -> bytes:
    """Frame bytes followed by their FCS; a bad FCS has its first bit flipped."""
    f = bytearray(fcs(payload))
    if not good:
        f[0] ^= 1
    return payload + bytes(f)


@dataclass
class Placed:
    """Where a frame landed in a lane stream."""

    start_char: int  # index of the start character
    data: bytes  # frame bytes as sent, FCS included


class LaneStream:
    """Lays frames into an 8-lane XGMII-style character stream with a chosen start lane."""

    def __init__(self) -> None:
        self.chars: list[Char] = []
        self.frames: list[Placed] = []

    def idle(self, n: int) -> None:
        self.chars += [(IDLE, 1)] * n

    def add(self, data: bytes, start_lane: int = 0, gap: int = 12) -> None:
        """Append frame bytes (FCS included) after at least `gap` idle characters, starting in
        `start_lane` (0 or 4)."""
        self.idle(gap)
        while len(self.chars) % 8 != start_lane:
            self.chars.append((IDLE, 1))
        self.frames.append(Placed(len(self.chars), data))
        self.chars += [(START, 1)] + [(b, 0) for b in PREAMBLE_SFD] + [(b, 0) for b in data]
        self.chars.append((TERM, 1))

    def words(self) -> list[tuple[int, int]]:
        """(data, ctrl) 64-bit words, padded with idles plus 4 idle words at the end."""
        chars = self.chars + [(IDLE, 1)] * 32
        while len(chars) % 8:
            chars.append((IDLE, 1))
        out = []
        for w in range(0, len(chars), 8):
            data = ctrl = 0
            for i, (b, c) in enumerate(chars[w : w + 8]):
                data |= b << (8 * i)
                ctrl |= c << i
            out.append((data, ctrl))
        return out

    def blocks(self) -> list[Block]:
        return [encode(d, c) for d, c in self.words()]
