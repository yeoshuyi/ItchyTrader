"""Tests of the PCIe backend against the BSP's mock card (bsp/sw/as02dma --mock).

The mock is the BSP's pcie_dma example: its registers on the BAR, and 512 KiB of card memory that
the DMA engines reach. A spy records which way each access went.
"""

from __future__ import annotations

import shutil
import subprocess
from collections.abc import Iterator
from typing import Any

import pytest

from sw.hal.csr import BusError
from sw.hal.nic import DMA_REGIONS, HEADER_BYTES, SLOT_BYTES, SLOTS, Ring, window
from sw.hal.xdma import BSP_DMA_LIMIT, DMA_MIN_WORDS, LIBRARY, ROOT, XdmaBus

REG_ID, REG_SCRATCH, AS02_ID = 0x00, 0x0C, 0x41533032
MEMORY = (0, BSP_DMA_LIMIT)  # the mock's DMA memory, hole-free


@pytest.fixture(scope="session")
def library() -> None:
    if shutil.which("cc") is None:
        pytest.skip("needs a C compiler to build libas02dma")
    subprocess.run(
        ["make", "-s", "-C", str(ROOT / "bsp/sw/as02dma"), f"BUILD={LIBRARY.parent}", str(LIBRARY)],
        check=True,
    )


class Spy:
    """An as02dma.Card that records each call."""

    def __init__(self, card: Any) -> None:
        self.card = card
        self.calls: list[str] = []

    def __getattr__(self, name: str) -> Any:
        method = getattr(self.card, name)

        def record(*args: Any) -> Any:
            self.calls.append(name)
            return method(*args)

        return record


@pytest.fixture
def bus(library: None) -> Iterator[XdmaBus]:
    with XdmaBus.open(mock=True, dma_regions=[MEMORY]) as b:
        b.card = Spy(b.card)
        yield b


def test_words_go_over_the_bar(bus: XdmaBus) -> None:
    assert bus.read32(REG_ID) == AS02_ID
    bus.write32(REG_SCRATCH, 0xC0FFEE11)
    assert bus.read32(REG_SCRATCH) == 0xC0FFEE11
    assert bus.card.calls == ["read32", "write32", "read32"]


def test_runs_go_by_dma_inside_a_region(bus: XdmaBus) -> None:
    run = [(0x5A000000 + i) for i in range(1000)]
    bus.write_words(0x1000, run)
    assert bus.read_words(0x1000, len(run)) == run
    assert bus.read_words(0x1004, DMA_MIN_WORDS) == run[1 : 1 + DMA_MIN_WORDS]
    assert bus.card.calls == ["dma_write", "dma_read", "dma_read"]


def test_short_runs_and_runs_outside_the_regions_go_over_the_bar(bus: XdmaBus) -> None:
    bus.dma_regions = ((0x1000, 0x1000),)
    assert not bus.by_dma(0x1000, DMA_MIN_WORDS - 1), "too short to be worth a DMA transfer"
    assert not bus.by_dma(0x1F00, 0x100), "runs past the region's end"
    assert not bus.by_dma(0x800, DMA_MIN_WORDS), "starts before the region"
    assert bus.read_words(REG_ID, 4) == [bus.read32(4 * i) for i in range(4)]
    assert set(bus.card.calls) == {"read32"}


def test_runs_beyond_the_bsp_library_reach_go_over_the_bar() -> None:
    bus = XdmaBus(Spy(None), dma_regions=DMA_REGIONS)
    rx0 = window(0, Ring.RX_DATA)
    assert bus.by_dma(rx0, SLOT_BYTES // 4), "port 0's rings are within the library's reach"
    assert bus.by_dma(window(0, Ring.RX_HEADER), SLOTS * HEADER_BYTES // 4)
    assert not bus.by_dma(window(1, Ring.RX_DATA), SLOT_BYTES // 4), "port 1's are not"
    assert not bus.by_dma(0, 64), "nor the register block, which has holes"
    assert not bus.by_dma(window(0, Ring.RX_HEADER) + 1024 - 32, 16), "nor past a header ring"


def test_failures_raise_bus_errors(bus: XdmaBus) -> None:
    with pytest.raises(BusError, match="BAR read"):
        bus.read32(0x2)  # not word aligned
    bus.dma_regions = ((0, 1 << 30),)
    bus.dma_limit = 1 << 30
    with pytest.raises(BusError, match="DMA read"):
        bus.read_words(BSP_DMA_LIMIT, DMA_MIN_WORDS)  # past the card memory: refused
    with pytest.raises(ValueError):
        bus.write32(0, 1 << 32)
