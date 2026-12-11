"""The Internet checksum (RFC 1071) in Python, the reference for the checksum blocks."""

from __future__ import annotations


def ones_sum(data: bytes, init: int = 0) -> int:
    """The folded ones'-complement sum of `data` as big-endian 16-bit words (an odd length is
    padded with a zero byte), plus `init`."""
    if len(data) % 2:
        data += b"\0"
    total = init + sum(int.from_bytes(data[i : i + 2], "big") for i in range(0, len(data), 2))
    while total >> 16:
        total = (total & 0xFFFF) + (total >> 16)
    return total


def checksum(data: bytes, init: int = 0) -> int:
    return ~ones_sum(data, init) & 0xFFFF
