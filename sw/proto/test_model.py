"""Unit tests for the protocol model: field encode/decode for every kind, and whole messages."""

from __future__ import annotations

import pytest

from sw.proto.model import Field, Kind, Message, Protocol, Status

PRICE = Field("price", 5, 4, Kind.INT, none=0x80000000)
QUOTE = Message(
    "quote",
    "Q",
    (
        Field("book", 1, 4, Kind.UINT),
        PRICE,
        Field("symbol", 9, 6, Kind.ALPHA),
        Field("count", 15, 5, Kind.NUMERIC),
    ),
)
DATA = Message("data", "D", (), variable=True)
PROTO = Protocol("demo", Status.UNVERIFIED, "spec", (QUOTE, DATA))


@pytest.mark.parametrize(
    ("field", "value", "raw"),
    [
        (Field("u", 0, 2, Kind.UINT), 0x1234, b"\x12\x34"),
        (Field("i", 0, 4, Kind.INT), -2, b"\xff\xff\xff\xfe"),
        (Field("p", 0, 4, Kind.INT, none=0x80000000), None, b"\x80\x00\x00\x00"),
        (Field("a", 0, 5, Kind.ALPHA), "AB", b"AB   "),
        (Field("n", 0, 5, Kind.NUMERIC), 42, b"   42"),
        (Field("n", 0, 3, Kind.NUMERIC), 123, b"123"),
    ],
)
def test_field_encodes_and_decodes(field: Field, value: int | str | None, raw: bytes) -> None:
    assert field.encode(value) == raw
    assert field.decode(raw) == value


@pytest.mark.parametrize(
    ("field", "value", "error"),
    [
        (Field("u", 0, 1, Kind.UINT), 256, ValueError),
        (Field("u", 0, 1, Kind.UINT), -1, ValueError),
        (Field("u", 0, 1, Kind.UINT), "1", TypeError),
        (Field("u", 0, 1, Kind.UINT), None, ValueError),
        (Field("a", 0, 2, Kind.ALPHA), "ABC", ValueError),
        (Field("a", 0, 2, Kind.ALPHA), "é", ValueError),
        (Field("a", 0, 2, Kind.ALPHA), 1, TypeError),
        (Field("n", 0, 2, Kind.NUMERIC), 100, ValueError),
        (Field("n", 0, 2, Kind.NUMERIC), -1, TypeError),
    ],
)
def test_field_rejects_values_that_do_not_fit(
    field: Field, value: int | str | None, error: type[Exception]
) -> None:
    with pytest.raises(error):
        field.encode(value)


def test_numeric_decode_wants_right_justified_digits() -> None:
    with pytest.raises(ValueError, match="right-justified"):
        Field("n", 0, 4, Kind.NUMERIC).decode(b"12  ")
    with pytest.raises(ValueError, match="too short"):
        Field("u", 2, 4, Kind.UINT).decode(b"\x00\x00\x01")


def test_message_round_trip() -> None:
    values = {"book": 7, "price": None, "symbol": "SGXFUT", "count": 5}
    raw = QUOTE.encode(values)
    assert len(raw) == QUOTE.length == 20
    assert raw[:1] == b"Q"
    assert QUOTE.decode(raw) == values
    with pytest.raises(ValueError, match="type byte"):
        QUOTE.decode(b"X" + raw[1:])


def test_message_wants_every_field_and_no_others() -> None:
    with pytest.raises(KeyError, match="no value"):
        QUOTE.encode({"book": 1})
    with pytest.raises(KeyError, match="no field"):
        QUOTE.encode({"book": 1, "price": 0, "symbol": "", "count": 0, "extra": 1})
    with pytest.raises(KeyError, match="no field"):
        QUOTE.field("extra")


def test_variable_message_carries_a_payload() -> None:
    assert DATA.encode({}, b"hello") == b"Dhello"
    assert DATA.length == 1
    with pytest.raises(ValueError, match="no payload"):
        QUOTE.encode({"book": 1, "price": 0, "symbol": "", "count": 0}, b"x")


def test_protocol_lookups() -> None:
    assert PROTO.by_type("Q") is QUOTE
    assert PROTO.message("data") is DATA
    with pytest.raises(KeyError):
        PROTO.by_type("Z")
    with pytest.raises(KeyError):
        PROTO.message("nope")
