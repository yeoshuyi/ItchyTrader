"""The market book against a brute-force reference, on the synthetic feed (frames and all).

The reference keeps a plain dict of orders and rebuilds every level from scratch, so it shares
nothing with the book's incremental levels or its sequencing.
"""

from __future__ import annotations

from collections import defaultdict

import pytest

from sw.book.market import MarketBook, Update
from sw.book.order_book import BUY, SELL
from sw.book.sequencer import Gap
from sw.pktio import udp
from sw.proto import itch
from sw.proto.model import Value
from tools.synth_titan_feed.feed import Config, Feed, build, records

Depth = dict[int, dict[str, list[tuple[int, int, int]]]]  # obid -> side -> (price, qty, orders)


class Reference:
    def __init__(self) -> None:
        self.orders: dict[int, dict[tuple[str, int], list[int]]] = defaultdict(dict)
        self.directory: dict[int, bytes] = {}
        self.states: dict[int, bytes] = {}

    def apply(self, raw: bytes) -> None:
        msg = itch.decode(raw)
        if msg.name == "order_book_directory":
            self.directory[msg.number("order_book_id")] = raw
            self.orders.setdefault(msg.number("order_book_id"), {})
        elif msg.name == "order_book_state":
            self.states[msg.number("order_book_id")] = raw
        elif msg.name == "add_order":
            key = (msg.text("side"), msg.number("order_id"))
            self.orders[msg.number("order_book_id")][key] = [
                msg.number("price"),
                msg.number("quantity"),
            ]
        elif msg.name in ("order_executed", "order_executed_with_price"):
            book = self.orders[msg.number("order_book_id")]
            key = (msg.text("side"), msg.number("order_id"))
            book[key][1] -= msg.number("executed_quantity")
            if book[key][1] == 0:
                del book[key]
        elif msg.name == "order_delete":
            del self.orders[msg.number("order_book_id")][(msg.text("side"), msg.number("order_id"))]

    def depth(self) -> Depth:
        out: Depth = {}
        for obid, orders in self.orders.items():
            sides: dict[str, list[tuple[int, int, int]]] = {}
            for side in (BUY, SELL):
                levels: dict[int, list[int]] = defaultdict(lambda: [0, 0])
                for (s, _), (price, quantity) in orders.items():
                    if s == side:
                        levels[price][0] += quantity
                        levels[price][1] += 1
                prices = sorted(levels, reverse=side == BUY)
                sides[side] = [(p, levels[p][0], levels[p][1]) for p in prices]
            out[obid] = sides
        return out

    def snapshot(self, next_sequence: int, second: int) -> list[bytes]:
        """A GLIMPSE-style snapshot of the current state."""
        out = [itch.encode("seconds", {"second": second})]
        out += self.directory.values()
        out += self.states.values()
        for obid, orders in self.orders.items():
            for (side, order_id), (price, quantity) in orders.items():
                values: dict[str, Value] = {
                    "timestamp_ns": 0,
                    "order_id": order_id,
                    "order_book_id": obid,
                    "side": side,
                    "order_book_position": 1,
                    "quantity": quantity,
                    "price": price,
                    "order_attributes": 0,
                    "lot_type": 2,
                    "ranking_time": 0,
                }
                out.append(itch.encode("add_order", values))
        out.append(itch.encode("end_of_snapshot", {"sequence_number": next_sequence}))
        return out


def _depth(market: MarketBook) -> Depth:
    return {
        obid: {
            side: [(lv.price, lv.quantity, lv.orders) for lv in book.depth(side)]
            for side in (BUY, SELL)
        }
        for obid, book in market.books.items()
    }


def _play(market: MarketBook, feed: Feed, config: Config) -> list[Update]:
    updates: list[Update] = []
    for record in records(feed, config):
        updates += market.on_datagram(udp.parse(record.frame).payload)
    return updates


CLEAN = Config(seed=4, events=6000)


@pytest.fixture(scope="module")
def clean_feed() -> Feed:
    return build(CLEAN)


def test_book_equals_the_reference_after_every_packet(clean_feed: Feed) -> None:
    market = MarketBook()
    reference = Reference()
    for packet in clean_feed.packets:
        market.on_datagram(packet.encode())
        for message in packet.messages:
            reference.apply(message)
        assert _depth(market) == reference.depth(), f"after sequence {packet.next_sequence - 1}"
    assert not market.stale and market.problems == []
    assert all(i.state == "CONTINUOUS" and i.symbol for i in market.instruments.values())
    assert len(market.instruments) == CLEAN.instruments


def test_duplicates_and_reordering_heal(clean_feed: Feed) -> None:
    config = Config(seed=4, events=6000, duplicates=5, reorders=5, heartbeats=5)
    feed = build(config)
    market = MarketBook()
    _play(market, feed, config)
    reference = Reference()
    for message in clean_feed.messages:
        reference.apply(message)
    assert _depth(market) == reference.depth()
    assert not market.stale and market.sequencer.gaps == []
    assert market.sequencer.duplicates > 0
    assert market.sequencer.ended


def test_gaps_mark_the_book_stale() -> None:
    config = Config(seed=5, events=6000, gaps=3)
    feed = build(config)
    market = MarketBook(hold=8)
    _play(market, feed, config)
    market.give_up()
    lost = sorted((p for p in feed.packets if p.sequence in feed.dropped), key=lambda p: p.sequence)
    expected: list[Gap] = []  # adjacent lost packets make one gap
    for p in lost:
        if expected and expected[-1].first + expected[-1].count == p.sequence:
            last = expected.pop()
            expected.append(Gap(last.session, last.first, last.count + len(p.messages)))
        else:
            expected.append(Gap(p.session, p.sequence, len(p.messages)))
    assert market.sequencer.gaps == expected
    assert market.stale


def test_snapshot_then_live_feed(clean_feed: Feed) -> None:
    k = len(clean_feed.packets) // 2
    reference = Reference()
    for packet in clean_feed.packets[: k + 1]:
        for message in packet.messages:
            reference.apply(message)
    market = MarketBook()
    market.load_snapshot(reference.snapshot(clean_feed.packets[k + 1].sequence, 1_798_675_200))
    assert _depth(market) == reference.depth() and not market.stale
    for packet in clean_feed.packets[k - 3 :]:  # the live feed overlaps the snapshot
        market.on_datagram(packet.encode())
    for packet in clean_feed.packets[k + 1 :]:
        for message in packet.messages:
            reference.apply(message)
    assert _depth(market) == reference.depth()
    assert not market.stale and market.sequencer.duplicates > 0


def _add(order_id: int, side: str, price: int, quantity: int, ns: int = 0) -> bytes:
    values: dict[str, Value] = {
        "timestamp_ns": ns,
        "order_id": order_id,
        "order_book_id": 77,
        "side": side,
        "order_book_position": 1,
        "quantity": quantity,
        "price": price,
        "order_attributes": 0,
        "lot_type": 2,
        "ranking_time": 0,
    }
    return itch.encode("add_order", values)


def test_updates_report_time_and_top_of_book_changes() -> None:
    market = MarketBook()
    market.apply(itch.encode("seconds", {"second": 100}))
    first = market.apply(_add(1, BUY, 500, 10, ns=7))
    assert first == [Update("add", 77, 100_000_000_007, 0, BUY, 500, 10, top_changed=True)]
    assert market.apply(_add(2, BUY, 499, 5))[0].top_changed is False, "behind the best bid"
    assert market.apply(_add(3, SELL, 505, 5))[0].top_changed is True
    delete = itch.encode(
        "order_delete", {"timestamp_ns": 9, "order_id": 2, "order_book_id": 77, "side": BUY}
    )
    (update,) = market.apply(delete)
    assert (update.kind, update.price, update.quantity, update.top_changed) == (
        "delete",
        499,
        5,
        False,
    )
    bid, offer = market.top(77)
    assert bid is not None and offer is not None and (bid.price, offer.price) == (500, 505)


def test_a_message_that_does_not_fit_marks_the_book_stale() -> None:
    market = MarketBook()
    delete = itch.encode(
        "order_delete", {"timestamp_ns": 0, "order_id": 9, "order_book_id": 1, "side": SELL}
    )
    assert market.apply(delete, 42) == []
    assert market.stale and "sequence 42" in market.problems[0]
    assert market.apply(b"~unknown") == [] and market.unknown_types["~"] == 1
