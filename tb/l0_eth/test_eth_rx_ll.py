"""cocotb tests for eth_rx_ll: raw transceiver words in, frames and FCS verdicts out.

Two sources of line data:
- the clause 49 reference models (encoder, scrambler, serialiser) at every kind of bit offset;
- the unmodified BSP transmitter: `capture_bsp_tx` runs on bsp_eth_mac_pcs and records its raw
  words, which the eth_rx_ll tests then replay.
"""

from __future__ import annotations

import json
import os
import random
from pathlib import Path
from typing import Any

import cocotb
import pytest
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge
from cocotbext.axi import AxiStreamBus, AxiStreamFrame, AxiStreamSource

from tb.lib.baser import Scrambler, bits_of, idle_block, words_of
from tb.lib.eth import LaneStream, fcs, with_fcs
from tb.runner import build_dir_for, run

CAPTURE_ENV = "ETH_RX_LL_CAPTURE"
RX_PS, CLK_PS = 6206, 6144  # recovered clock vs a 1 % faster shared clock


def _line_words(stream: LaneStream, offset: int, lead_idles: int) -> list[int]:
    scramble = Scrambler()
    blocks = [idle_block()] * lead_idles + stream.blocks() + [idle_block()] * 100
    return words_of(bits_of((h, scramble(p)) for h, p in blocks), offset)


async def _receive(
    dut: Any, words: list[int], rx_reset: range = range(0)
) -> tuple[list[tuple[bytes, bool]], list[bool]]:
    """Play raw words into the receiver, holding rx_rst while the word index is in `rx_reset`;
    return (frame bytes, tuser) per frame and FCS verdicts."""
    Clock(dut.rx_clk, RX_PS, unit="ps").start()
    Clock(dut.clk, CLK_PS, unit="ps").start()
    dut.rx_rst.value = 1
    dut.rst.value = 1
    dut.serdes_rx_data.value = 0
    await ClockCycles(dut.rx_clk, 3)
    dut.rx_rst.value = 0
    dut.rst.value = 0
    frames: list[tuple[bytes, bool]] = []
    verdicts: list[bool] = []

    async def collect() -> None:
        current = b""
        while True:
            await FallingEdge(dut.clk)
            if int(dut.fcs_valid.value):
                verdicts.append(bool(int(dut.fcs_bad.value)))
            if int(dut.m_axis_tvalid.value):
                keep = int(dut.m_axis_tkeep.value)
                data = int(dut.m_axis_tdata.value).to_bytes(8, "little")
                current += bytes(b for i, b in enumerate(data) if keep >> i & 1)
                if int(dut.m_axis_tlast.value):
                    frames.append((current, bool(int(dut.m_axis_tuser.value))))
                    current = b""

    cocotb.start_soon(collect())
    for i, word in enumerate(words):
        await RisingEdge(dut.rx_clk)
        dut.serdes_rx_data.value = word
        dut.rx_rst.value = int(i in rx_reset)
    # The line data ends with idles, so everything has drained; past the end the input is frozen.
    assert int(dut.block_lock.value), "block lock lost or never reached"
    assert not int(dut.cdc_overflow.value)
    return frames, verdicts


@cocotb.test()
async def reference_line_at_bit_offsets(dut: Any) -> None:
    rng = random.Random(11)
    for offset in (0, 1, 31, 63):
        stream = LaneStream()
        good = []
        for _ in range(40):
            payload = bytes(rng.getrandbits(8) for _ in range(rng.randint(60, 400)))
            ok = rng.random() < 0.8
            good.append(ok)
            stream.add(with_fcs(payload, ok), rng.choice((0, 4)), rng.randint(5, 30))
        frames, verdicts = await _receive(dut, _line_words(stream, offset, 1200))
        assert [f for f, _ in frames] == [p.data for p in stream.frames], f"offset {offset}"
        assert not any(cut for _, cut in frames)
        assert verdicts == [not ok for ok in good]


@cocotb.test()
async def receive_reset_mid_frame_cuts_the_frame(dut: Any) -> None:
    """A transceiver RX reset drops block lock without an invalid block crossing; the frame it
    interrupts must end cut, not be joined to whatever crosses after relock."""
    stream = LaneStream()
    sent = [
        with_fcs(bytes((i * k + k) & 0xFF for i in range(n))) for k, n in ((3, 2000), (5, 1500))
    ]
    for data in sent:
        stream.add(data, 0, gap=12)
    last = with_fcs(bytes(range(200)))
    stream.add(last, 0, gap=8 * 600)  # long after relock, however many slips it takes
    lead = 1200
    first_word = (lead + stream.frames[0].start_char // 8) * 66 // 64
    reset = range(first_word + 60, first_word + 64)  # 60 blocks into the first frame
    frames, _ = await _receive(dut, _line_words(stream, 0, lead), reset)
    assert frames[0][1] and sent[0].startswith(frames[0][0]), "the first frame ends cut"
    assert frames[-1] == (last, False), "frames after relock come out"
    for data, cut in frames[1:-1]:
        assert not cut and data in sent, f"a {len(data)}-byte frame that was never sent"


@cocotb.test()
async def capture_bsp_tx(dut: Any) -> None:
    """Run on the BSP MAC/PCS: send frames and record the raw transmitted words."""
    Clock(dut.tx_clk, RX_PS, unit="ps").start()
    Clock(dut.rx_clk, RX_PS, unit="ps").start()
    dut.serdes_rx_data.value = 0
    dut.rx_rst.value = 1
    source = AxiStreamSource(AxiStreamBus.from_prefix(dut, "s_axis_tx"), dut.tx_clk, dut.tx_rst)
    dut.tx_rst.value = 1
    await ClockCycles(dut.tx_clk, 4)
    dut.tx_rst.value = 0
    rng = random.Random(12)
    payloads = [bytes(rng.getrandbits(8) for _ in range(rng.randint(60, 300))) for _ in range(60)]
    words: list[int] = []

    async def record() -> None:
        while True:
            await RisingEdge(dut.tx_clk)
            words.append(int(dut.serdes_tx_data.value))

    cocotb.start_soon(record())
    await ClockCycles(dut.tx_clk, 1500)  # idles long enough for the receiver to lock
    poisoned = set(rng.sample(range(len(payloads)), 6))
    for i, p in enumerate(payloads):
        await source.send(AxiStreamFrame(p, tuser=int(i in poisoned)))
    await source.wait()
    await ClockCycles(dut.tx_clk, 100)
    path = Path(os.environ[CAPTURE_ENV])
    path.write_text(
        json.dumps(
            {"words": words, "payloads": [p.hex() for p in payloads], "poisoned": sorted(poisoned)}
        )
    )


@cocotb.test()
async def bsp_tx_frames_arrive(dut: Any) -> None:
    capture = json.loads(Path(os.environ[CAPTURE_ENV]).read_text())
    payloads = [bytes.fromhex(p) for p in capture["payloads"]]
    frames, verdicts = await _receive(dut, capture["words"])
    assert [f[:-4] for f, _ in frames] == payloads
    assert [f[-4:] == fcs(p) for (f, _), p in zip(frames, payloads, strict=True)] == [
        i not in capture["poisoned"] for i in range(len(payloads))
    ]
    assert verdicts == [i in capture["poisoned"] for i in range(len(payloads))]


@pytest.mark.parametrize("sync_stages", [2, 1])
def test_eth_rx_ll(sync_stages: int, monkeypatch: pytest.MonkeyPatch) -> None:
    capture = build_dir_for("eth_rx_ll", {"SYNC_STAGES": sync_stages}) / "bsp_tx_capture.json"
    capture.parent.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv(CAPTURE_ENV, str(capture))
    run(
        "bsp_eth_mac_pcs",
        __file__,
        {"DATA_W": 64},
        test_filter="capture_bsp_tx",
        tag=f"capture{sync_stages}",
    )
    run(
        "eth_rx_ll",
        __file__,
        {"SYNC_STAGES": sync_stages},
        test_filter="reference_line_at_bit_offsets|receive_reset_mid_frame_cuts_the_frame"
        "|bsp_tx_frames_arrive",
    )
