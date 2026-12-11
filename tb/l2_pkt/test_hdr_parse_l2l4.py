"""cocotb tests for hdr_parse_l2l4: frames of every kind streamed as the receiver gives them (FCS
included, gaps between beats, sometimes a null last beat). In every cycle each header's valid and
fields must be what the model (tb/lib/l2l4.py) gives for the bytes of the current frame seen so
far: so valid rises exactly one cycle after the beat that completes the header, and holds until
the next frame's first beat. The model is itself checked against scapy here."""

from __future__ import annotations

import random
from typing import Any

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge

from tb.lib.l2l4 import ETH, IPV4, L4, check_against_scapy, parse, random_frame, unpack
from tb.runner import run


def _beats(frame: bytes, rng: random.Random) -> list[tuple[bytes, bool]]:
    data = frame + rng.randbytes(4)  # the FCS
    beats = [(data[i : i + 8], i + 8 >= len(data)) for i in range(0, len(data), 8)]
    if len(data) % 8 == 0 and rng.random() < 0.3:  # the deframer's null last beat
        beats[-1] = (beats[-1][0], False)
        beats.append((b"", True))
    return beats


def _check(dut: Any, frame: bytes, nbytes: int, counts: dict[str, int]) -> None:
    want = parse(frame, nbytes)
    got = (
        bool(int(dut.eth_valid.value)),
        bool(int(dut.ipv4_valid.value)),
        bool(int(dut.l4_valid.value)),
    )
    assert got == (want.eth_valid, want.ipv4_valid, want.l4_valid), (frame.hex(), nbytes, got)
    if want.eth_valid:
        assert unpack(int(dut.eth.value), ETH) == want.eth
    if want.ipv4_valid:
        assert unpack(int(dut.ipv4.value), IPV4) == want.ipv4
    if want.l4_valid:
        assert unpack(int(dut.l4.value), L4) == {**unpack(0, L4), **want.l4}
        counts["l4"] += 1


@cocotb.test()
async def every_header_valid_one_cycle_after_its_last_byte(dut: Any) -> None:
    rng = random.Random(6)
    Clock(dut.clk, 6206, unit="ps").start()
    dut.rst.value = 1
    dut.s_axis_tvalid.value = 0
    await RisingEdge(dut.clk)
    await FallingEdge(dut.clk)
    dut.rst.value = 0
    counts = {"l4": 0, "frames": 0}
    frame, nbytes = b"", 0  # what the DUT has seen: the current frame and its bytes so far
    for _ in range(600):
        nxt = random_frame(rng)
        for k, (data, last) in enumerate(_beats(nxt, rng)):
            while rng.random() < 0.2:  # a gap: nothing changes
                dut.s_axis_tvalid.value = 0
                await RisingEdge(dut.clk)
                await FallingEdge(dut.clk)
                _check(dut, frame, nbytes, counts)
            pad = bytes([rng.randrange(256)])
            dut.s_axis_tdata.value = int.from_bytes(data.ljust(8, pad), "little")
            dut.s_axis_tkeep.value = (1 << len(data)) - 1
            dut.s_axis_tlast.value = int(last)
            dut.s_axis_tvalid.value = 1
            _check(dut, frame, nbytes, counts)  # before the edge: still what came before
            await RisingEdge(dut.clk)
            await FallingEdge(dut.clk)
            frame, nbytes = (nxt, len(data)) if k == 0 else (frame, min(nbytes + len(data), 255))
            _check(dut, frame, nbytes, counts)
        counts["frames"] += 1
    dut.s_axis_tvalid.value = 0
    assert counts["l4"] > 1000, counts


def test_model_matches_scapy() -> None:
    rng = random.Random(11)
    for _ in range(2000):
        check_against_scapy(random_frame(rng))


def test_hdr_parse_l2l4() -> None:
    run("hdr_parse_l2l4", __file__)
