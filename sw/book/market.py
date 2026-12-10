"""The whole market: every instrument's order book, kept from the SGX Titan ITCH feed.

`MarketBook` takes MoldUDP64 datagrams (the payloads of the frames the card forwards), puts their
messages in sequence and applies them. It also keeps the directory (symbol, price decimals, lot
size), each book's trading state and the exchange time. Every change comes back as an `Update`, for
strategy logic to react to.

A book can't be trusted after a sequence gap, or after a message that doesn't fit it (for example
an execution of an order it never saw). `stale` then stays set until the book is rebuilt from a
snapshot (`load_snapshot`) or cleared at the start of a new session (`reset`).
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace

from sw.book.order_book import BUY, SELL, BookError, Level, OrderBook
from sw.book.sequencer import Sequencer
from sw.proto import itch
from sw.proto.codec import Decoded, UnknownMessage
from sw.proto.moldudp64 import Packet

NS_PER_SECOND = 1_000_000_000


@dataclass
class Instrument:
    order_book_id: int
    symbol: str = ""
    decimals_in_price: int = 0
    round_lot_size: int = 0
    state: str = ""


@dataclass(frozen=True)
class Update:
    """One change to the market, as strategy logic sees it."""

    kind: str  # directory, state, add, execute, delete, trade
    order_book_id: int
    time_ns: int  # exchange time: the last Seconds message plus the message's nanoseconds
    sequence: int  # MoldUDP64 sequence number of the message (0 inside a snapshot)
    side: str | None = None
    price: int | None = None  # the order's price, or the trade price
    quantity: int = 0  # added, executed, deleted or traded
    top_changed: bool = False  # the instrument's best bid or best offer changed


Handler = Callable[["MarketBook", Decoded, int, int, int], Update]


class MarketBook:
    def __init__(self, hold: int = 64) -> None:
        self.hold = hold
        self.reset()

    def reset(self) -> None:
        """Forget everything (a new session, or before a snapshot)."""
        self.sequencer = Sequencer(self.hold)
        self.instruments: dict[int, Instrument] = {}
        self.books: dict[int, OrderBook] = {}
        self.second = 0
        self.stale = False
        self.problems: list[str] = []  # messages that did not fit the book
        self.unknown_types: Counter[str] = Counter()  # type bytes with no layout or no handler

    # ------------------------------------------------------------------ input
    def on_datagram(self, payload: bytes) -> list[Update]:
        """One MoldUDP64 datagram from the feed."""
        return self.on_packet(Packet.decode(payload))

    def on_packet(self, packet: Packet) -> list[Update]:
        gaps = len(self.sequencer.gaps)
        updates: list[Update] = []
        for sequence, message in self.sequencer.receive(packet):
            updates += self.apply(message, sequence)
        if len(self.sequencer.gaps) > gaps:
            self.stale = True
        return updates

    def give_up(self) -> list[Update]:
        """Stop waiting for missing messages (none were re-sent): mark the gap and go on."""
        updates: list[Update] = []
        for sequence, message in self.sequencer.give_up():
            updates += self.apply(message, sequence)
        self.stale = True
        return updates

    def load_snapshot(self, messages: Iterable[bytes]) -> None:
        """Rebuild everything from a snapshot (directory, states, resting orders), ending with the
        end-of-snapshot message that names the sequence number the live feed continues from."""
        self.reset()
        for message in messages:
            self.apply(message, 0)
        if self.sequencer.expected is None:
            raise BookError("snapshot without an end-of-snapshot message")
        self.stale = bool(self.problems)

    # ------------------------------------------------------------------ queries
    def book(self, order_book_id: int) -> OrderBook:
        book = self.books.get(order_book_id)
        if book is None:
            book = self.books[order_book_id] = OrderBook(order_book_id)
        return book

    def top(self, order_book_id: int) -> tuple[Level | None, Level | None]:
        """(best bid, best offer)."""
        book = self.book(order_book_id)
        return book.best(BUY), book.best(SELL)

    # ------------------------------------------------------------------ messages
    def apply(self, raw: bytes, sequence: int = 0) -> list[Update]:
        """One ITCH message; returns what changed."""
        try:
            msg = itch.decode(raw)
        except UnknownMessage:
            self.unknown_types[chr(raw[0])] += 1
            return []
        if msg.name == "seconds":
            self.second = msg.number("second")
            return []
        if msg.name == "end_of_snapshot":
            self.sequencer.expect(msg.number("sequence_number"))
            return []
        handler = _HANDLERS.get(msg.name)
        if handler is None:
            if msg.name != "system_event":
                self.unknown_types[chr(raw[0])] += 1
            return []
        time_ns = self.second * NS_PER_SECOND + msg.number("timestamp_ns")
        obid = msg.number("order_book_id")
        before = self.top(obid)
        try:
            update = handler(self, msg, obid, time_ns, sequence)
        except BookError as e:
            self.problems.append(f"sequence {sequence}: {e}")
            self.stale = True
            return []
        if update.kind in ("add", "execute", "delete"):
            update = replace(update, top_changed=before != self.top(obid))
        return [update]

    def _order_book_directory(self, msg: Decoded, obid: int, t: int, seq: int) -> Update:
        self.instruments[obid] = Instrument(
            obid,
            msg.text("symbol"),
            msg.number("decimals_in_price"),
            msg.number("round_lot_size"),
            self.instruments[obid].state if obid in self.instruments else "",
        )
        self.book(obid)
        return Update("directory", obid, t, seq)

    def _order_book_state(self, msg: Decoded, obid: int, t: int, seq: int) -> Update:
        instrument = self.instruments.setdefault(obid, Instrument(obid))
        instrument.state = msg.text("state_name")
        return Update("state", obid, t, seq)

    def _add_order(self, msg: Decoded, obid: int, t: int, seq: int) -> Update:
        price = msg["price"]
        assert price is None or isinstance(price, int)
        side, quantity = msg.text("side"), msg.number("quantity")
        self.book(obid).add(msg.number("order_id"), side, price, quantity)
        return Update("add", obid, t, seq, side, price, quantity)

    def _order_executed(self, msg: Decoded, obid: int, t: int, seq: int) -> Update:
        side, quantity = msg.text("side"), msg.number("executed_quantity")
        order = self.book(obid).execute(msg.number("order_id"), side, quantity)
        return Update("execute", obid, t, seq, side, order.price, quantity)

    def _order_executed_with_price(self, msg: Decoded, obid: int, t: int, seq: int) -> Update:
        side, quantity = msg.text("side"), msg.number("executed_quantity")
        self.book(obid).execute(msg.number("order_id"), side, quantity)
        return Update("execute", obid, t, seq, side, msg.number("trade_price"), quantity)

    def _order_delete(self, msg: Decoded, obid: int, t: int, seq: int) -> Update:
        side = msg.text("side")
        order = self.book(obid).delete(msg.number("order_id"), side)
        return Update("delete", obid, t, seq, side, order.price, order.quantity)

    def _trade(self, msg: Decoded, obid: int, t: int, seq: int) -> Update:
        price, quantity = msg.number("trade_price"), msg.number("quantity")
        return Update("trade", obid, t, seq, msg.text("side"), price, quantity)


_HANDLERS: dict[str, Handler] = {
    "order_book_directory": MarketBook._order_book_directory,
    "order_book_state": MarketBook._order_book_state,
    "add_order": MarketBook._add_order,
    "order_executed": MarketBook._order_executed,
    "order_executed_with_price": MarketBook._order_executed_with_price,
    "order_delete": MarketBook._order_delete,
    "trade": MarketBook._trade,
}
