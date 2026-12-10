"""Reference models for 10GBASE-R (IEEE 802.3 clause 49): 64b/66b blocks, scrambler, serial words.

A block is (header, payload): header is the 2-bit sync header as sent (bit 0 first), payload the
64-bit block payload with byte/lane 0 in bits 7:0. These models are written from the standard,
independently of the RTL, so the testbenches check the RTL against them.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator

SYNC_DATA = 0b10
SYNC_CTRL = 0b01

IDLE, START, TERM, ERROR = 0x07, 0xFB, 0xFD, 0xFE
BT_CTRL = 0x1E
BT_START_0 = 0x78
BT_START_4 = 0x33
BT_TERM = (0x87, 0x99, 0xAA, 0xB4, 0xCC, 0xD2, 0xE1, 0xFF)  # indexed by terminate lane
CODE_IDLE = 0x00
CODE_ERROR = 0x1E

MASK58 = (1 << 58) - 1
MASK64 = (1 << 64) - 1

Block = tuple[int, int]


def _ctrl_code(char: int) -> int:
    return CODE_IDLE if char == IDLE else CODE_ERROR


def encode(data: int, ctrl: int) -> Block:
    """Encode one 64-bit XGMII word (data, 8-bit control mask) into a 66-bit block."""
    lanes = [(data >> (8 * i)) & 0xFF for i in range(8)]
    if ctrl == 0:
        return SYNC_DATA, data
    if ctrl == 0xFF and all(c != TERM for c in lanes):
        payload = BT_CTRL
        for i, c in enumerate(lanes):
            payload |= _ctrl_code(c) << (8 + 7 * i)
        return SYNC_CTRL, payload
    if ctrl == 0x01 and lanes[0] == START:
        return SYNC_CTRL, BT_START_0 | (data & ~0xFF & MASK64)
    if ctrl == 0x1F and lanes[4] == START:
        payload = BT_START_4
        for i in range(4):
            payload |= _ctrl_code(lanes[i]) << (8 + 7 * i)
        payload |= (data >> 40) << 40
        return SYNC_CTRL, payload
    for k in range(8):
        if lanes[k] == TERM and ctrl == (0xFF << k) & 0xFF:
            payload = BT_TERM[k]
            for i in range(k):
                payload |= lanes[i] << (8 + 8 * i)
            for i in range(k + 1, 8):
                payload |= _ctrl_code(lanes[i]) << (8 + 7 * i)
            return SYNC_CTRL, payload
    # Anything else is sent as an all-error control block.
    payload = BT_CTRL
    for i in range(8):
        payload |= CODE_ERROR << (8 + 7 * i)
    return SYNC_CTRL, payload


class Scrambler:
    """Self-synchronising scrambler, G(x) = 1 + x^39 + x^58, over block payloads (bit 0 first)."""

    def __init__(self, state: int = MASK58) -> None:
        self.state = state  # last 58 transmitted bits, bit 57 most recent

    def __call__(self, payload: int) -> int:
        out = 0
        s = self.state
        for i in range(64):
            bit = ((payload >> i) ^ (s >> 19) ^ s) & 1
            out |= bit << i
            s = (s >> 1) | (bit << 57)
        self.state = s
        return out


class Descrambler:
    """Inverse of Scrambler; in step after 58 received bits whatever its start state."""

    def __init__(self, state: int = 0) -> None:
        self.state = state

    def __call__(self, payload: int) -> int:
        out = 0
        s = self.state
        for i in range(64):
            rx = (payload >> i) & 1
            out |= ((rx ^ (s >> 19) ^ s) & 1) << i
            s = (s >> 1) | (rx << 57)
        self.state = s
        return out


def bits_of(blocks: Iterable[Block]) -> Iterator[int]:
    """The serial bit stream of a block sequence: header bits, then payload bits, bit 0 first."""
    for header, payload in blocks:
        yield header & 1
        yield (header >> 1) & 1
        for i in range(64):
            yield (payload >> i) & 1


def words_of(bits: Iterable[int], offset: int = 0) -> list[int]:
    """Pack a bit stream into 64-bit transceiver words after dropping `offset` leading bits."""
    words: list[int] = []
    acc, n = 0, 0
    for i, bit in enumerate(bits):
        if i < offset:
            continue
        acc |= bit << n
        n += 1
        if n == 64:
            words.append(acc)
            acc, n = 0, 0
    return words


def idle_block() -> Block:
    return encode(int.from_bytes(bytes([IDLE] * 8), "little"), 0xFF)


def decode(header: int, payload: int) -> list[tuple[int, int]]:
    """Decode one block into 8 XGMII (byte, is_control) characters, lane 0 first."""
    if header == SYNC_DATA:
        return [((payload >> (8 * i)) & 0xFF, 0) for i in range(8)]
    err = [(ERROR, 1)] * 8
    if header != SYNC_CTRL:
        return err

    def code(i: int) -> tuple[int, int]:
        c = (payload >> (8 + 7 * i)) & 0x7F
        return (IDLE if c == CODE_IDLE else ERROR, 1)

    block_type = payload & 0xFF
    if block_type == BT_CTRL:
        return [code(i) for i in range(8)]
    if block_type == BT_START_0:
        return [(START, 1)] + [((payload >> (8 * i)) & 0xFF, 0) for i in range(1, 8)]
    if block_type == BT_START_4:
        return (
            [code(i) for i in range(4)]
            + [(START, 1)]
            + [((payload >> (8 * i)) & 0xFF, 0) for i in range(5, 8)]
        )
    if block_type in BT_TERM:
        k = BT_TERM.index(block_type)
        data = [((payload >> (8 + 8 * i)) & 0xFF, 0) for i in range(k)]
        return data + [(TERM, 1)] + [code(i) for i in range(k + 1, 8)]
    return err


def blocks_of(bits: list[int]) -> list[Block]:
    """Split a bit stream (aligned to a block boundary) into 66-bit blocks."""
    out = []
    for i in range(0, len(bits) - 65, 66):
        chunk = bits[i : i + 66]
        out.append((chunk[0] | chunk[1] << 1, sum(b << k for k, b in enumerate(chunk[2:]))))
    return out


def bits_from_words(words: list[int]) -> list[int]:
    """The serial bit stream of 64-bit transceiver words, bit 0 first."""
    return [(w >> i) & 1 for w in words for i in range(64)]
