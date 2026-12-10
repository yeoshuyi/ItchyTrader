"""Typed-message codec shared by the ITCH and OUCH modules: a message is its layout's name plus
its field values, and its type byte picks the layout."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

from sw.proto.model import Protocol, Value


class UnknownMessage(ValueError):
    """The type byte names no message in the protocol."""


@dataclass(frozen=True)
class Decoded:
    name: str
    values: Mapping[str, Value] = field(default_factory=dict)
    payload: bytes = b""

    def __getitem__(self, key: str) -> Value:
        return self.values[key]

    def number(self, key: str) -> int:
        """An integer field that must have a value."""
        value = self.values[key]
        if not isinstance(value, int):
            raise TypeError(f"{self.name}.{key} is {value!r}, not an integer")
        return value

    def text(self, key: str) -> str:
        value = self.values[key]
        if not isinstance(value, str):
            raise TypeError(f"{self.name}.{key} is {value!r}, not text")
        return value


def decode(protocol: Protocol, data: bytes) -> Decoded:
    """One message of `protocol`. Bytes past the fixed part are the payload of a variable message;
    a fixed message may be longer than its layout (fields added by a later version are ignored)."""
    if not data:
        raise ValueError(f"{protocol.name}: empty message")
    try:
        message = protocol.by_type(chr(data[0]))
    except KeyError:
        raise UnknownMessage(f"{protocol.name}: unknown message type {data[:1]!r}") from None
    if len(data) < message.length:
        raise ValueError(f"{message.name}: {len(data)} bytes, needs {message.length}")
    payload = data[message.length :] if message.variable else b""
    return Decoded(message.name, message.decode(data), payload)


def encode(
    protocol: Protocol, name: str, values: Mapping[str, Value] | None = None, payload: bytes = b""
) -> bytes:
    """The bytes of message `name` of `protocol`."""
    return protocol.message(name).encode(values or {}, payload)
