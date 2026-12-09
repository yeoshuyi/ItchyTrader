"""cocotb tests for eth_rx_blocktype against the clause 49 encoder model."""

from __future__ import annotations

import random
from typing import Any

import cocotb
from cocotb.triggers import Timer

from tb.lib.baser import (
    BT_TERM,
    ERROR,
    IDLE,
    START,
    SYNC_CTRL,
    SYNC_DATA,
    TERM,
    encode,
)
from tb.runner import run


async def _classify(dut: Any, header: int, payload: int) -> dict[str, int]:
    dut.header.value = header
    dut.payload.value = payload
    await Timer(1, unit="ns")
    names = ("is_data", "is_start0", "is_start4", "is_term", "term_n", "is_bad", "bytes")
    return {n: int(getattr(dut, n).value) for n in names}


def _word(lanes: list[int]) -> int:
    return sum(b << (8 * i) for i, b in enumerate(lanes))


@cocotb.test()
async def data_blocks_pass_bytes_through(dut: Any) -> None:
    rng = random.Random(1)
    for _ in range(50):
        data = rng.getrandbits(64)
        out = await _classify(dut, *encode(data, 0))
        assert out["is_data"] and not (out["is_start0"] or out["is_start4"] or out["is_term"])
        assert out["bytes"] == data and not out["is_bad"]


@cocotb.test()
async def starts_in_lane_0_and_4(dut: Any) -> None:
    rng = random.Random(2)
    pre = [rng.getrandbits(8) for _ in range(7)]
    out = await _classify(dut, *encode(_word([START, *pre]), 0x01))
    assert out["is_start0"] and not out["is_start4"]
    out = await _classify(dut, *encode(_word([IDLE] * 4 + [START, *pre[:3]]), 0x1F))
    assert out["is_start4"] and not out["is_start0"]
    # Ordered set in lanes 0-3 followed by a start in lane 4 (type 0x66).
    out = await _classify(dut, SYNC_CTRL, 0x66 | (rng.getrandbits(56) << 8))
    assert out["is_start4"]


@cocotb.test()
async def terminates_report_the_byte_count_and_bytes(dut: Any) -> None:
    rng = random.Random(3)
    for k in range(8):
        frame = [rng.getrandbits(8) for _ in range(k)]
        lanes = [*frame, TERM] + [IDLE] * (7 - k)
        header, payload = encode(_word(lanes), (0xFF << k) & 0xFF)
        assert payload & 0xFF == BT_TERM[k]
        out = await _classify(dut, header, payload)
        assert out["is_term"] and out["term_n"] == k and not out["is_bad"]
        assert out["bytes"] & ((1 << (8 * k)) - 1) == _word(frame)


@cocotb.test()
async def idles_and_ordered_sets_are_neither_frame_nor_bad(dut: Any) -> None:
    for block_type in (0x1E, 0x2D, 0x4B, 0x55):
        out = await _classify(dut, SYNC_CTRL, block_type)
        assert not any(out[n] for n in ("is_data", "is_start0", "is_start4", "is_term", "is_bad"))
    out = await _classify(dut, *encode(_word([ERROR] * 8), 0xFF))
    assert not out["is_bad"], "an all-error control block is well-formed"


@cocotb.test()
async def bad_headers_and_unknown_types_are_bad(dut: Any) -> None:
    for header in (0b00, 0b11):
        out = await _classify(dut, header, 0x78)
        assert out["is_bad"] and not out["is_start0"] and not out["is_data"]
    known = {0x1E, 0x2D, 0x33, 0x4B, 0x55, 0x66, 0x78, *BT_TERM}
    for block_type in range(256):
        if block_type not in known:
            out = await _classify(dut, SYNC_CTRL, block_type)
            assert out["is_bad"], f"type {block_type:#x}"
    out = await _classify(dut, SYNC_DATA, 0x78)
    assert not out["is_bad"]


def test_eth_rx_blocktype() -> None:
    run("eth_rx_blocktype", __file__)
