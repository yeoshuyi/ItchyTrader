"""Unit tests of MoldUDP64 sequence tracking."""

from __future__ import annotations

import pytest

from sw.book.sequencer import Gap, SequenceError, Sequencer
from sw.proto.moldudp64 import Packet


def _p(sequence: int, count: int, session: str = "S") -> Packet:
    return Packet(session, sequence, tuple(f"m{sequence + i}".encode() for i in range(count)))


def _seqs(delivered: list[tuple[int, bytes]]) -> list[int]:
    return [s for s, _ in delivered]


def test_in_order_delivery() -> None:
    seq = Sequencer()
    assert _seqs(seq.receive(_p(10, 3))) == [10, 11, 12]
    assert _seqs(seq.receive(_p(13, 1))) == [13]
    assert seq.expected == 14 and seq.gaps == [] and seq.duplicates == 0


def test_duplicates_and_overlaps_are_dropped() -> None:
    seq = Sequencer()
    seq.receive(_p(1, 3))
    assert seq.receive(_p(1, 3)) == []
    assert _seqs(seq.receive(_p(2, 4))) == [4, 5]  # 2 and 3 seen already
    assert seq.duplicates == 5


def test_reordered_packets_are_held_until_contiguous() -> None:
    seq = Sequencer()
    seq.receive(_p(1, 2))
    assert seq.receive(_p(5, 2)) == []
    assert seq.missing == (3, 2)
    assert seq.receive(_p(5, 2)) == [] and seq.duplicates == 2, "a held packet sent twice"
    assert _seqs(seq.receive(_p(3, 2))) == [3, 4, 5, 6]
    assert seq.missing is None and seq.gaps == []


def test_gap_declared_when_too_many_packets_wait() -> None:
    seq = Sequencer(hold=2)
    seq.receive(_p(1, 1))
    assert seq.receive(_p(4, 1)) == [] and seq.receive(_p(5, 1)) == []
    assert _seqs(seq.receive(_p(6, 1))) == [4, 5, 6]
    assert seq.gaps == [Gap("S", 2, 2)]
    assert _seqs(seq.receive(_p(2, 2))) == [], "the lost messages arriving late are dropped"


def test_give_up() -> None:
    seq = Sequencer()
    seq.receive(_p(1, 1))
    seq.receive(_p(9, 2))
    assert _seqs(seq.give_up()) == [9, 10]
    assert seq.gaps == [Gap("S", 2, 7)]
    assert seq.give_up() == [], "nothing held, nothing to give up"


def test_heartbeats_end_of_session_and_sessions() -> None:
    seq = Sequencer()
    seq.receive(_p(1, 1))
    assert seq.receive(Packet("S", 2)) == []
    assert seq.receive(Packet("S", 2, end_of_session=True)) == [] and seq.ended
    with pytest.raises(SequenceError):
        seq.receive(_p(2, 1, session="T"))


def test_expect_restarts_and_releases_held_packets() -> None:
    seq = Sequencer()
    seq.receive(_p(1, 1))
    seq.receive(_p(50, 2))  # held behind a gap
    seq.expect(50)
    assert _seqs(seq.receive(Packet("S", 52))) == [50, 51]
    assert seq.gaps == []
