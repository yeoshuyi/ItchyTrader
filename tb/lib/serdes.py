"""Serial-link models for raw 64-bit transceiver words."""

from __future__ import annotations

from typing import Any

from cocotb.triggers import RisingEdge


async def serial_loopback(clk: Any, tx: Any, rx: Any, offset_bits: int) -> None:
    """Feed `tx` back into `rx` on every rising edge of `clk`, delayed by `offset_bits` bits.

    The receiver sees the transmitted bit stream (bit 0 first) shifted by a fixed number of bits,
    as a real link would put the block boundary anywhere within the received words.
    """
    width = len(tx)
    pending, count = 0, offset_bits
    mask = (1 << width) - 1
    while True:
        await RisingEdge(clk)
        pending |= int(tx.value) << count
        rx.value = pending & mask
        pending >>= width
