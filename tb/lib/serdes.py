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


async def cable(clk: Any, tx: Any, rx: Any, offsets: tuple[int, int], width: int = 64) -> None:
    """A cable between two cages whose words share one packed signal ([1:0][width-1:0]): port 0's
    transmitter reaches port 1's receiver and the other way round, each delayed by its own number
    of bits (offsets[p] for the line into port p)."""
    mask = (1 << width) - 1
    pending = [0, 0]
    count = list(offsets)
    while True:
        await RisingEdge(clk)
        words = int(tx.value)
        out = 0
        for p in range(2):
            pending[p] |= ((words >> (width * (1 - p))) & mask) << count[p]
            out |= (pending[p] & mask) << (width * p)
            pending[p] >>= width
        rx.value = out
