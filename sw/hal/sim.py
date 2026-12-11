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

from typing import Any

from cocotb.task import resume

from sw.hal.csr import WORD_BYTES, BusError, WordBus

_RESPONSES = {1: "EXOKAY", 2: "SLVERR", 3: "DECERR"}


class SimBus(WordBus):
    def __init__(self, master: Any) -> None:
        """`master` is a `cocotbext.axi.AxiLiteMaster` with a 32-bit data bus."""
        self.master = master
        self._read = resume(self._read_async)
        self._write = resume(self._write_async)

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
