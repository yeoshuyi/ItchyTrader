"""MoldUDP64 packets: a header (session, sequence number of the first message, message count)
followed by length-prefixed message blocks, as carried in one UDP datagram.

A packet with no messages is a heartbeat (its sequence number is the next one to come); a message
count of 0xFFFF ends the session. Re-requests name a session, a sequence number and a count.
"""

from __future__ import annotations

from dataclasses import dataclass

from sw.proto.fields.moldudp64 import PROTOCOL
from sw.proto.model import Value

HEADER = PROTOCOL.message("downstream_header")
BLOCK = PROTOCOL.message("message_block")
REQUEST = PROTOCOL.message("request")
END_OF_SESSION = 0xFFFF
MAX_PAYLOAD = 1472  # UDP payload of a 1500-byte IPv4 packet


class MoldError(ValueError):
    """A datagram is not a well-formed MoldUDP64 packet."""


@dataclass(frozen=True)
class Packet:
    session: str
    sequence: int  # of the first message; for a heartbeat or end of session, the next to come
    messages: tuple[bytes, ...] = ()
    end_of_session: bool = False

    @property
    def next_sequence(self) -> int:
        return self.sequence + len(self.messages)

    def encode(self) -> bytes:
        if self.end_of_session and self.messages:
            raise MoldError("an end-of-session packet carries no messages")
        count = END_OF_SESSION if self.end_of_session else len(self.messages)
        if count >= END_OF_SESSION and not self.end_of_session:
            raise MoldError(f"too many messages ({count}) for one packet")
        head = HEADER.encode(
            {"session": self.session, "sequence_number": self.sequence, "message_count": count}
        )
        blocks = b"".join(BLOCK.encode({"message_length": len(m)}, m) for m in self.messages)
        return head + blocks

    @classmethod
    def decode(cls, data: bytes) -> Packet:
        if len(data) < HEADER.length:
            raise MoldError(f"{len(data)} bytes is shorter than the header")
        head = HEADER.decode(data)
        count = head["message_count"]
        assert isinstance(count, int)
        session, sequence = head["session"], head["sequence_number"]
        assert isinstance(session, str) and isinstance(sequence, int)
        if count == END_OF_SESSION:
            if len(data) != HEADER.length:
                raise MoldError("end-of-session packet with trailing bytes")
            return cls(session, sequence, (), end_of_session=True)
        messages: list[bytes] = []
        pos = HEADER.length
        for i in range(count):
            if pos + BLOCK.length > len(data):
                raise MoldError(f"packet ends before message {i} of {count}")
            length = BLOCK.decode(data[pos:])["message_length"]
            assert isinstance(length, int)
            start = pos + BLOCK.length
            if start + length > len(data):
                raise MoldError(f"message {i} runs past the end of the packet")
            messages.append(data[start : start + length])
            pos = start + length
        if pos != len(data):
            raise MoldError(f"{len(data) - pos} bytes after the last message")
        return cls(session, sequence, tuple(messages))


def encode_request(session: str, sequence: int, count: int) -> bytes:
    """A re-request for `count` messages from `sequence` on."""
    values: dict[str, Value] = {
        "session": session,
        "sequence_number": sequence,
        "requested_message_count": count,
    }
    return REQUEST.encode(values)


def decode_request(data: bytes) -> tuple[str, int, int]:
    """(session, sequence number, message count) of a re-request."""
    if len(data) != REQUEST.length:
        raise MoldError(f"a request is {REQUEST.length} bytes, not {len(data)}")
    v = REQUEST.decode(data)
    session, sequence, count = v["session"], v["sequence_number"], v["requested_message_count"]
    assert isinstance(session, str) and isinstance(sequence, int) and isinstance(count, int)
    return session, sequence, count
