"""`CsrBus` over a cocotb AXI-Lite master, so host software runs unchanged against a simulation.

Host code blocks; cocotb coroutines do not. Run the host code in a thread started with
`cocotb.task.bridge`: each access then suspends that thread until the simulated bus completes it,
and the simulation runs only while the host code waits on the bus.

    @cocotb.task.bridge
    def host(bus: SimBus) -> None:
        nic = Nic(bus)
        ...

    await host(SimBus(AxiLiteMaster(...)))
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from cocotb.task import resume

from sw.hal.csr import WORD_BYTES, BusError, WordBus

_RESPONSES = {1: "EXOKAY", 2: "SLVERR", 3: "DECERR"}


class SimBus(WordBus):
    def __init__(self, master: Any, dma: Any = None) -> None:
        """`master` is a `cocotbext.axi.AxiLiteMaster` with a 32-bit data bus. With `dma`, a
        `cocotbext.axi.AxiMaster`, runs of words go as bursts through it, as PCIe DMA moves them."""
        self.master = master
        self.dma = dma
        self._read = resume(self._read_async)
        self._write = resume(self._write_async)
        self._dma_read = resume(self._dma_read_async)
        self._dma_write = resume(self._dma_write_async)

    async def _read_async(self, address: int) -> int:
        resp = await self.master.read(address, WORD_BYTES)
        if int(resp.resp):
            raise BusError(f"read {address:#x}: {_RESPONSES[int(resp.resp)]}")
        return int.from_bytes(resp.data, "little")

    async def _write_async(self, address: int, value: int) -> None:
        resp = await self.master.write(address, value.to_bytes(WORD_BYTES, "little"))
        if int(resp.resp):
            raise BusError(f"write {address:#x}: {_RESPONSES[int(resp.resp)]}")

    def read32(self, address: int) -> int:
        return self._read(address)

    def write32(self, address: int, value: int) -> None:
        self._write(address, value)

    async def _dma_read_async(self, address: int, length: int) -> bytes:
        resp = await self.dma.read(address, length)
        if int(resp.resp):
            raise BusError(f"DMA read {address:#x}+{length}: {_RESPONSES[int(resp.resp)]}")
        return bytes(resp.data)

    async def _dma_write_async(self, address: int, data: bytes) -> None:
        resp = await self.dma.write(address, data)
        if int(resp.resp):
            raise BusError(f"DMA write {address:#x}+{len(data)}: {_RESPONSES[int(resp.resp)]}")

    def read_words(self, address: int, count: int) -> list[int]:
        if self.dma is None or count < 2:
            return super().read_words(address, count)
        data = self._dma_read(address, WORD_BYTES * count)
        return [int.from_bytes(data[i : i + 4], "little") for i in range(0, len(data), 4)]

    def write_words(self, address: int, words: Sequence[int]) -> None:
        if self.dma is None or len(words) < 2:
            super().write_words(address, words)
            return
        self._dma_write(address, b"".join(w.to_bytes(WORD_BYTES, "little") for w in words))
