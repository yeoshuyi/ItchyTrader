"""cocotb tests for field_stamp on TCP order frames: stamped frames still pass their checksums.

The harness (field_stamp_tcp.sv) stamps the IP ID, SEQ, ACK and the 14-byte Order Token, under the
IPv4 and TCP checksums; the token comes after the TCP checksum. Frames are built by scapy with old
values (sometimes zeros under a partial checksum, as a template) and right checksums; a random set
of fields gets new values. Every frame out must be the frame in with exactly those fields changed
and checksums that scapy computes the same. The sink back-pressures at random and the source has
gaps.
"""

from __future__ import annotations

import random
from pathlib import Path
from typing import Any

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge, Timer
from scapy.layers.inet import IP, TCP
from scapy.layers.l2 import Ether

from tb.lib.csum import checksum
from tb.runner import run

FIELDS = ((18, 2), (38, 4), (42, 4), (58, 14))  # IP ID, SEQ, ACK, token: (offset, width)


def order_frame(rng: random.Random, token: bytes, ip_id: int, seq: int, ack: int) -> bytes:
    payload = len(token).to_bytes(2, "big") + b"UO" + token + rng.randbytes(rng.randrange(4, 40))
    pkt = (
        Ether(src="02:00:00:00:00:01", dst="02:00:00:00:00:02")
        / IP(src="10.0.0.1", dst="10.0.0.2", id=ip_id)
        / TCP(sport=40000, dport=9000, seq=seq, ack=ack, flags="PA")
        / payload
    )
    return bytes(pkt)


def recomputed(frame: bytes) -> bytes:
    """The frame with both checksums as scapy computes them."""
    pkt = Ether(frame)
    del pkt[IP].chksum
    del pkt[TCP].chksum
    return bytes(pkt)


@cocotb.test()
async def stamped_frames_still_check(dut: Any) -> None:
    rng = random.Random(29)
    Clock(dut.clk, 6206, unit="ps").start()
    dut.rst.value = 1
    dut.s_axis_tvalid.value = 0
    dut.m_axis_tready.value = 1
    out: list[bytes] = []

    async def sink() -> None:
        """Takes beats at random; the outputs are combinational, so they are sampled before the
        clock edge that transfers them, not after it."""
        frame = b""
        while True:
            await FallingEdge(dut.clk)
            dut.m_axis_tready.value = int(rng.random() < 0.7)
            await Timer(1, unit="ns")
            if int(dut.m_axis_tvalid.value) and int(dut.m_axis_tready.value):
                keep = int(dut.m_axis_tkeep.value)
                data = int(dut.m_axis_tdata.value).to_bytes(8, "little")
                frame += bytes(b for i, b in enumerate(data) if keep >> i & 1)
                if int(dut.m_axis_tlast.value):
                    out.append(frame)
                    frame = b""

    cocotb.start_soon(sink())  # before the first beat, so it sees every transfer
    await RisingEdge(dut.clk)
    await FallingEdge(dut.clk)
    dut.rst.value = 0
    want: list[bytes] = []
    for _ in range(300):
        template = rng.random() < 0.3
        olds = (
            [bytes(w) for _, w in FIELDS]
            if template
            else [rng.randbytes(2), rng.randbytes(4), rng.randbytes(4), rng.randbytes(14)]
        )
        frame = bytearray(order_frame(rng, olds[3], *(int.from_bytes(v, "big") for v in olds[:3])))
        if template:  # zeros in the stamped fields under a checksum computed with them
            frame = bytearray(recomputed(bytes(frame)))
        news = [rng.randbytes(w) for _, w in FIELDS]
        en = [rng.random() < 0.7 for _ in FIELDS]
        expect = bytearray(frame)
        for (off, w), new, on in zip(FIELDS, news, en, strict=True):
            if on:
                expect[off : off + w] = new
        want.append(recomputed(bytes(expect)))
        dut.stamp_en.value = sum(int(on) << i for i, on in enumerate(en))
        dut.new_value.value = sum(int.from_bytes(v, "big") << (128 * i) for i, v in enumerate(news))
        dut.old_value.value = sum(int.from_bytes(v, "big") << (128 * i) for i, v in enumerate(olds))
        beats = [bytes(frame[k : k + 8]) for k in range(0, len(frame), 8)]
        for k, data in enumerate(beats):
            while rng.random() < 0.15:
                dut.s_axis_tvalid.value = 0
                await FallingEdge(dut.clk)
            dut.s_axis_tdata.value = int.from_bytes(data.ljust(8, b"\0"), "little")
            dut.s_axis_tkeep.value = (1 << len(data)) - 1
            dut.s_axis_tlast.value = int(k == len(beats) - 1)
            dut.s_axis_tvalid.value = 1
            while True:
                await RisingEdge(dut.clk)
                await Timer(1, unit="ns")
                taken = int(dut.s_axis_tready.value)
                await FallingEdge(dut.clk)
                if taken:
                    break
            if k == 0:  # the values only need holding until the first beat is taken
                dut.new_value.value = 0
                dut.old_value.value = 0
                dut.stamp_en.value = 0
        dut.s_axis_tvalid.value = 0
    for _ in range(40):
        await FallingEdge(dut.clk)
    assert len(out) == len(want)
    for n, (got, exp) in enumerate(zip(out, want, strict=True)):
        diff = [(i, g, e) for i, (g, e) in enumerate(zip(got, exp, strict=False)) if g != e]
        assert got == exp, (n, len(got), len(exp), diff[:4])


ODD_FIELDS = ((19, 3), (33, 5), (47, 16))  # odd distances from the checksum's start, byte 14


def with_checksum(frame: bytearray) -> bytes:
    frame[24:26] = b"\0\0"
    frame[24:26] = checksum(bytes(frame[14:])).to_bytes(2, "big")
    return bytes(frame)


@cocotb.test()
async def fields_at_odd_distances_still_check(dut: Any) -> None:
    rng = random.Random(30)
    Clock(dut.clk, 6206, unit="ps").start()
    dut.rst.value = 1
    dut.s_axis_tvalid.value = 0
    dut.m_axis_tready.value = 1
    out: list[bytes] = []

    async def sink() -> None:
        frame = b""
        while True:
            await FallingEdge(dut.clk)
            dut.m_axis_tready.value = int(rng.random() < 0.8)
            await Timer(1, unit="ns")
            if int(dut.m_axis_tvalid.value) and int(dut.m_axis_tready.value):
                keep = int(dut.m_axis_tkeep.value)
                data = int(dut.m_axis_tdata.value).to_bytes(8, "little")
                frame += bytes(b for i, b in enumerate(data) if keep >> i & 1)
                if int(dut.m_axis_tlast.value):
                    out.append(frame)
                    frame = b""

    cocotb.start_soon(sink())
    await RisingEdge(dut.clk)
    await FallingEdge(dut.clk)
    dut.rst.value = 0
    want: list[bytes] = []
    for _ in range(300):
        frame = bytearray(rng.randbytes(rng.randrange(64, 130)))
        if rng.random() < 0.3:  # a template: zeros in the fields
            for off, w in ODD_FIELDS:
                frame[off : off + w] = bytes(w)
        frame = bytearray(with_checksum(frame))
        olds = [bytes(frame[off : off + w]) for off, w in ODD_FIELDS]
        news = [rng.randbytes(w) for _, w in ODD_FIELDS]
        en = [rng.random() < 0.7 for _ in ODD_FIELDS]
        expect = bytearray(frame)
        for (off, w), new, on in zip(ODD_FIELDS, news, en, strict=True):
            if on:
                expect[off : off + w] = new
        want.append(with_checksum(expect))
        dut.stamp_en.value = sum(int(on) << i for i, on in enumerate(en))
        dut.new_value.value = sum(int.from_bytes(v, "big") << (128 * i) for i, v in enumerate(news))
        dut.old_value.value = sum(int.from_bytes(v, "big") << (128 * i) for i, v in enumerate(olds))
        beats = [bytes(frame[k : k + 8]) for k in range(0, len(frame), 8)]
        for k, data in enumerate(beats):
            while rng.random() < 0.15:
                dut.s_axis_tvalid.value = 0
                await FallingEdge(dut.clk)
            dut.s_axis_tdata.value = int.from_bytes(data.ljust(8, b"\0"), "little")
            dut.s_axis_tkeep.value = (1 << len(data)) - 1
            dut.s_axis_tlast.value = int(k == len(beats) - 1)
            dut.s_axis_tvalid.value = 1
            while True:
                await RisingEdge(dut.clk)
                await Timer(1, unit="ns")
                taken = int(dut.s_axis_tready.value)
                await FallingEdge(dut.clk)
                if taken:
                    break
        dut.s_axis_tvalid.value = 0
    for _ in range(40):
        await FallingEdge(dut.clk)
    assert len(out) == len(want)
    for n, (got, exp) in enumerate(zip(out, want, strict=True)):
        diff = [(i, g, e) for i, (g, e) in enumerate(zip(got, exp, strict=False)) if g != e]
        assert got == exp, (n, len(got), len(exp), diff[:4])


def test_field_stamp() -> None:
    harness = Path(__file__).with_name("field_stamp_tcp.sv")
    run(
        "field_stamp_tcp",
        __file__,
        extra_sources=[harness],
        tag="tcp",
        test_filter="stamped_frames_still_check",
    )


def test_field_stamp_odd() -> None:
    harness = Path(__file__).with_name("field_stamp_odd.sv")
    run(
        "field_stamp_odd",
        __file__,
        extra_sources=[harness],
        tag="odd",
        test_filter="fields_at_odd_distances_still_check",
    )
