"""Host side of the NIC for testbenches: registers and frame rings over AXI-Lite, using the
generated register map, as host software does."""

from __future__ import annotations

from cocotbext.axi import AxiLiteMaster

from sw.hal.regmaps.nic import BLOCK

WINDOW = 0x20000
SLOTS, SLOT_WORDS = 64, 256
HEADER_BYTES = 16


def _window(port: int, which: str) -> int:
    index = {"rx_data": 1, "rx_hdr": 2, "tx_data": 3, "tx_hdr": 4}[which] + 4 * port
    return index * WINDOW


class NicHost:
    def __init__(self, master: AxiLiteMaster) -> None:
        self.master = master
        self.rx_tail = [0, 0]
        self.tx_head = [0, 0]

    async def read32(self, address: int) -> int:
        resp = await self.master.read(address, 4)
        assert int(resp.resp) == 0, f"read {address:#x}: response {resp.resp}"
        return int.from_bytes(resp.data, "little")

    async def write32(self, address: int, value: int) -> None:
        resp = await self.master.write(address, value.to_bytes(4, "little"))
        assert int(resp.resp) == 0, f"write {address:#x}: response {resp.resp}"

    async def reg(self, name: str, index: int = 0) -> int:
        return await self.read32(BLOCK.register(name).address(index))

    async def set_reg(self, name: str, value: int, index: int = 0) -> None:
        await self.write32(BLOCK.register(name).address(index), value)

    async def send(self, port: int, frame: bytes, poison: bool = False) -> None:
        """Write a frame into the port's transmit ring, once a slot is free, and send it."""
        head = self.tx_head[port]
        while (head - await self.reg("tx_tail", port)) % (2 * SLOTS) >= SLOTS:
            pass
        slot = head % SLOTS
        padded = frame.ljust(-(-len(frame) // 8) * 8, b"\0")
        base = _window(port, "tx_data") + slot * SLOT_WORDS * 8
        for k in range(len(padded) // 8):  # each 64-bit word low lane first, top lane last
            word = padded[8 * k : 8 * k + 8]
            await self.write32(base + 8 * k, int.from_bytes(word[:4], "little"))
            await self.write32(base + 8 * k + 4, int.from_bytes(word[4:], "little"))
        header = len(frame) | (int(poison) << 17)
        hdr_base = _window(port, "tx_hdr") + slot * HEADER_BYTES
        for lane in range(4):
            await self.write32(hdr_base + 4 * lane, (header >> (32 * lane)) & 0xFFFFFFFF)
        self.tx_head[port] = (head + 1) % (2 * SLOTS)
        await self.set_reg("tx_head", self.tx_head[port], port)

    async def receive(self, port: int) -> list[tuple[bytes, int]]:
        """Every frame waiting in the port's receive ring, as (bytes, header), freeing the slots."""
        head = await self.reg("rx_head", port)
        out = []
        while self.rx_tail[port] != head:
            slot = self.rx_tail[port] % SLOTS
            hdr_base = _window(port, "rx_hdr") + slot * HEADER_BYTES
            header = 0
            for lane in range(4):
                header |= await self.read32(hdr_base + 4 * lane) << (32 * lane)
            length = header & 0xFFFF
            base = _window(port, "rx_data") + slot * SLOT_WORDS * 8
            data = b""
            for k in range(-(-length // 8)):
                low = await self.read32(base + 8 * k)
                high = await self.read32(base + 8 * k + 4)
                data += low.to_bytes(4, "little") + high.to_bytes(4, "little")
            out.append((data[:length], header))
            self.rx_tail[port] = (self.rx_tail[port] + 1) % (2 * SLOTS)
        await self.set_reg("rx_tail", self.rx_tail[port], port)
        return out
