"""MoldUDP64 sequence tracking: delivers each message exactly once and in order.

- **Duplicates** and the already-seen part of an overlapping packet are dropped.
- **Out-of-order** packets that arrive ahead of the next expected sequence number are held. They
  are delivered once the missing messages arrive, either late or re-sent after a re-request.
- **Gaps:** if more than `hold` packets are waiting, or the caller calls `give_up()`, the missing
  range is declared lost. Delivery resumes from the first held packet, and the gap is reported so
  the book can be marked stale until it is rebuilt.

`expect()` restarts sequencing at a given number, for example after a snapshot.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass

from sw.proto.moldudp64 import Packet


@dataclass(frozen=True)
class Gap:
    session: str
    first: int  # first missing sequence number
    count: int  # messages lost


class SequenceError(ValueError):
    """A packet belongs to another session."""


class Sequencer:
    def __init__(self, hold: int = 64) -> None:
        self.hold = hold
        self.session: str | None = None
        self.expected: int | None = None  # None until the first packet (or a snapshot) sets it
        self.ended = False
        self.duplicates = 0  # messages dropped because they had been delivered already
        self.gaps: list[Gap] = []
        self._held: dict[int, Packet] = {}

    def expect(self, sequence: int) -> None:
        """Continue from `sequence`: everything before it is treated as delivered."""
        self.expected = sequence
        self._held = {s: p for s, p in self._held.items() if p.next_sequence > sequence}

    def receive(self, packet: Packet) -> list[tuple[int, bytes]]:
        """The (sequence number, message) pairs this packet makes deliverable, in order."""
        return list(self._receive(packet))

    def give_up(self) -> list[tuple[int, bytes]]:
        """Declare the messages missing before the first held packet lost, and go on from there;
        returns what that makes deliverable."""
        return list(self._give_up())

    def _receive(self, packet: Packet) -> Iterator[tuple[int, bytes]]:
        if self.session is None:
            self.session = packet.session
        elif packet.session != self.session:
            raise SequenceError(f"packet of session {packet.session!r}, expected {self.session!r}")
        if self.expected is None:
            self.expected = packet.sequence
        if packet.end_of_session:
            self.ended = True
        yield from self._drain()  # held packets that expect() made contiguous
        if not packet.messages:
            return  # heartbeat or end of session: nothing to deliver
        if packet.next_sequence <= self.expected:
            self.duplicates += len(packet.messages)
            return
        if packet.sequence > self.expected:
            if packet.sequence in self._held:
                self.duplicates += len(packet.messages)
            self._held.setdefault(packet.sequence, packet)
            if len(self._held) > self.hold:
                yield from self._give_up()
            return
        yield from self._deliver(packet)
        yield from self._drain()

    def _give_up(self) -> Iterator[tuple[int, bytes]]:
        if not self._held or self.expected is None or self.session is None:
            return
        first = min(self._held)
        self.gaps.append(Gap(self.session, self.expected, first - self.expected))
        self.expected = first
        yield from self._drain()

    @property
    def missing(self) -> tuple[int, int] | None:
        """(first sequence number, count) to re-request, while packets wait on a gap."""
        if not self._held or self.expected is None:
            return None
        return self.expected, min(self._held) - self.expected

    def _deliver(self, packet: Packet) -> Iterator[tuple[int, bytes]]:
        assert self.expected is not None
        skip = self.expected - packet.sequence
        self.duplicates += skip
        yield from enumerate(packet.messages[skip:], start=self.expected)
        self.expected = packet.next_sequence

    def _drain(self) -> Iterator[tuple[int, bytes]]:
        """Deliver held packets that have become contiguous."""
        assert self.expected is not None
        while self._held:
            ready = [s for s in self._held if s <= self.expected]
            if not ready:
                return
            for s in sorted(ready):
                packet = self._held.pop(s)
                if packet.next_sequence > self.expected:
                    yield from self._deliver(packet)
                else:
                    self.duplicates += len(packet.messages)
