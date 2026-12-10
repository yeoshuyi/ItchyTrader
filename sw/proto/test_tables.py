"""The committed protocol tables against the layouts given in the project brief.

These pin the baseline layouts, so a YAML edit that moves a field the hot path or the order book
depends on fails here and has to be made on purpose. Every message also round-trips.
"""

from __future__ import annotations

import pytest

from sw.proto.fields import moldudp64, sgx_titan_itch, sgx_titan_ouch, soupbintcp
from sw.proto.model import Kind, Message, Protocol, Value

ITCH = sgx_titan_itch.PROTOCOL
ALL = [moldudp64.PROTOCOL, sgx_titan_itch.PROTOCOL, sgx_titan_ouch.PROTOCOL, soupbintcp.PROTOCOL]


@pytest.mark.parametrize(
    ("message_type", "length", "order_book_id"),
    [("A", 45, 13), ("E", 52, 13), ("C", 58, 13), ("D", 18, 13), ("P", 50, 26), ("O", 29, 5)],
)
def test_itch_lengths_and_order_book_id_offsets(
    message_type: str, length: int, order_book_id: int
) -> None:
    message = ITCH.by_type(message_type)
    assert message.length == length
    f = message.field("order_book_id")
    assert (f.offset, f.size, f.kind) == (order_book_id, 4, Kind.UINT)


def test_itch_add_order_fields_the_hot_path_taps() -> None:
    add = ITCH.by_type("A")
    assert [(add.field(n).offset, add.field(n).size) for n in ("side", "quantity", "price")] == [
        (17, 1),
        (22, 8),
        (30, 4),
    ]
    assert add.field("price").none == 0x80000000
    directory = ITCH.by_type("R")
    assert directory.field("decimals_in_price").offset == 89
    assert directory.field("round_lot_size").offset == 97


def test_ouch_enter_order_layout() -> None:
    enter = sgx_titan_ouch.PROTOCOL.by_type("O")
    assert enter.length == 114
    assert enter.field("order_token").offset == 1 and enter.field("order_token").size == 14
    assert enter.field("order_book_id").offset == 15
    assert enter.field("price").offset == 28


def test_framing_headers() -> None:
    assert moldudp64.PROTOCOL.message("downstream_header").length == 20
    assert moldudp64.PROTOCOL.message("message_block").length == 2
    assert soupbintcp.PROTOCOL.message("packet_header").length == 2
    assert soupbintcp.PROTOCOL.by_type("L").length == 47


def _sample(message: Message) -> dict[str, Value]:
    values: dict[str, Value] = {}
    for i, f in enumerate(message.fields):
        if f.kind is Kind.ALPHA:
            values[f.name] = "X" * min(f.size, 3)
        elif f.kind is Kind.INT:
            values[f.name] = -(i + 1)
        else:
            values[f.name] = i + 1
    return values


@pytest.mark.parametrize("protocol", ALL, ids=lambda p: p.name)
def test_every_message_round_trips(protocol: Protocol) -> None:
    for message in protocol.messages:
        values = _sample(message)
        raw = message.encode(values, b"payload" if message.variable else b"")
        assert message.decode(raw) == values, message.name
