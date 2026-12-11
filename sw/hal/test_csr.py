"""Unit tests for the register model and CsrBlock access."""

from __future__ import annotations

import pytest

from sw.hal.csr import Access, Block, CsrBlock, Field, Register, WordBus

CTRL = Register(
    name="ctrl",
    offset=0x10,
    fields=(
        Field("enable", 0, 1, Access.RW, reset=1),
        Field("level", 4, 4, Access.RW, reset=0xA),
        Field("errors", 8, 2, Access.W1C),
    ),
)
KICK = Register(
    name="kick",
    offset=0x14,
    fields=(Field("mode", 0, 2, Access.RW), Field("go", 31, 1, Access.WO)),
)
COUNT = Register("count", 0x20, (Field("value", 0, 32, Access.RO),), count=2, stride=0x8)
BLOCK = Block("demo", 8, (CTRL, KICK, COUNT))


class FakeBus(WordBus):
    def __init__(self) -> None:
        self.words: dict[int, int] = {}
        self.writes: list[tuple[int, int]] = []

    def read32(self, address: int) -> int:
        return self.words.get(address, 0)

    def write32(self, address: int, value: int) -> None:
        self.writes.append((address, value))
        self.words[address] = value


def test_field_get_put_and_range() -> None:
    level = CTRL.field("level")
    assert level.mask == 0xF0 and level.msb == 7
    assert level.get(0x1234) == 0x3
    assert level.put(0xFFFF, 0x5) == 0xFF5F
    with pytest.raises(ValueError, match="does not fit"):
        level.put(0, 16)


def test_register_addresses_and_reset() -> None:
    assert COUNT.address(1) == 0x28
    with pytest.raises(IndexError):
        COUNT.address(2)
    assert CTRL.reset == 0xA1, "rw resets; w1c and ro read 0"
    assert KICK.reset == 0, "wo reads 0"
    with pytest.raises(KeyError):
        CTRL.field("nope")
    with pytest.raises(KeyError):
        BLOCK.register("nope")


def test_block_access_at_a_base_address() -> None:
    bus = FakeBus()
    regs = CsrBlock(bus, BLOCK, base=0x1000)
    bus.words[0x1028] = 77
    assert regs.read("count", 1) == 77
    regs.write("ctrl", 0x1)
    assert bus.writes == [(0x1010, 0x1)]
    with pytest.raises(ValueError, match="32-bit"):
        regs.write("ctrl", 1 << 32)


def test_update_keeps_rw_fields_and_never_clears_by_accident() -> None:
    bus = FakeBus()
    regs = CsrBlock(bus, BLOCK)
    bus.words[0x10] = 0x0000_03A1  # enable=1, level=0xA, errors=0b11 pending
    regs.update("ctrl", level=0x5)
    assert bus.writes[-1] == (0x10, 0x51), "level changed, enable kept, errors written 0"
    assert regs.read_field("ctrl", "level") == 0x5
    regs.update("ctrl", errors=0b01)
    assert bus.writes[-1] == (0x10, 0x0000_0151)
    with pytest.raises(KeyError, match="no field"):
        regs.update("ctrl", bogus=1)


def test_update_of_a_strobed_register_needs_its_write_only_field() -> None:
    """Every write to a register with a wo field pulses its `_wr` strobe in hardware."""
    bus = FakeBus()
    regs = CsrBlock(bus, BLOCK)
    bus.words[0x14] = 0x2
    with pytest.raises(ValueError, match="go"):
        regs.update("kick", mode=1)
    assert bus.writes == [], "nothing written"
    regs.update("kick", go=1)
    assert bus.writes[-1] == (0x14, 0x8000_0002), "mode kept, go written"


def test_word_bus_moves_a_run_in_ascending_address_order() -> None:
    bus = FakeBus()
    bus.write_words(0x100, [1, 2, 3])
    assert bus.writes == [(0x100, 1), (0x104, 2), (0x108, 3)]
    assert bus.read_words(0x104, 2) == [2, 3]
    assert bus.read_words(0x100, 0) == []
