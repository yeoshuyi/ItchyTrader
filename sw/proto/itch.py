"""SGX Titan ITCH messages: decode the payload of a MoldUDP64 message block, or encode one."""

from __future__ import annotations

from collections.abc import Mapping

from sw.proto import codec
from sw.proto.codec import Decoded, UnknownMessage
from sw.proto.fields.sgx_titan_itch import PROTOCOL
from sw.proto.model import Value

__all__ = ["PROTOCOL", "Decoded", "UnknownMessage", "decode", "encode"]


def decode(data: bytes) -> Decoded:
    return codec.decode(PROTOCOL, data)


def encode(name: str, values: Mapping[str, Value]) -> bytes:
    return codec.encode(PROTOCOL, name, values)
