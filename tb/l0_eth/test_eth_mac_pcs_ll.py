"""cocotb test for eth_mac_pcs_ll: transmit looped back into receive over a serial link."""

from __future__ import annotations

import random
from typing import Any

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge

from tb.lib.eth import fcs
from tb.lib.serdes import serial_loopback
from tb.runner import run


@cocotb.test()
async def frames_survive_a_serial_loopback(dut: Any) -> None:
    Clock(dut.clk, 6206, unit="ps").start()
    Clock(dut.rx_clk, 6206, unit="ps").start()
    for s in ("s_axis_tx_tvalid", "s_axis_tx_tstart", "s_axis_tx_tlast", "s_axis_tx_tuser"):
        getattr(dut, s).value = 0
    dut.serdes_rx_data.value = 0
    dut.rst.value = 1
    dut.rx_rst.value = 1
    cocotb.start_soon(serial_loopback(dut.clk, dut.serdes_tx_data, dut.serdes_rx_data, 37))
    await ClockCycles(dut.clk, 3)
    dut.rst.value = 0
    dut.rx_rst.value = 0
    for _ in range(3000):
        await RisingEdge(dut.clk)
        if int(dut.block_lock.value):
            break
    assert int(dut.block_lock.value)
    got: list[bytes] = []

    async def collect() -> None:
        current = b""
        while True:
            await FallingEdge(dut.clk)
            if int(dut.m_axis_rx_tvalid.value):
                keep = int(dut.m_axis_rx_tkeep.value)
                data = int(dut.m_axis_rx_tdata.value).to_bytes(8, "little")
                current += bytes(b for i, b in enumerate(data) if keep >> i & 1)
                if int(dut.m_axis_rx_tlast.value):
                    got.append(current)
                    current = b""

    cocotb.start_soon(collect())
    rng = random.Random(1)
    sent = [bytes(rng.getrandbits(8) for _ in range(rng.randint(60, 300))) for _ in range(30)]
    for payload in sent:
        beats = [payload[i : i + 8] for i in range(0, len(payload), 8)]
        k = 0
        while k < len(beats):
            await FallingEdge(dut.clk)
            dut.s_axis_tx_tvalid.value = 1
            dut.s_axis_tx_tdata.value = int.from_bytes(beats[k].ljust(8, b"\0"), "little")
            dut.s_axis_tx_tkeep.value = (1 << len(beats[k])) - 1
            dut.s_axis_tx_tlast.value = int(k == len(beats) - 1)
            await RisingEdge(dut.clk)
            k += int(dut.s_axis_tx_tready.value)
        await FallingEdge(dut.clk)
        dut.s_axis_tx_tvalid.value = 0
    await ClockCycles(dut.clk, 60)
    assert got == [p + fcs(p) for p in sent]


def test_eth_mac_pcs_ll() -> None:
    run("eth_mac_pcs_ll", __file__)
