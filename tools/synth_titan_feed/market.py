"""A synthetic SGX market: instruments, resting orders and the ITCH messages that describe them.

Every message is consistent with the market's own state: executions and deletes refer to live
orders, executed quantities never exceed what is left, and a side's prices never cross the other
side's. Time runs forward in nanoseconds; a Seconds message starts every new second.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field

from sw.proto import itch
from sw.proto.model import Value

NS_PER_SECOND = 1_000_000_000
STATE_CONTINUOUS = "CONTINUOUS"
# Event weights: add, delete, execute, execute at another price, trade with no visible order.
WEIGHTS = {"add": 40, "delete": 20, "execute": 20, "execute_with_price": 5, "trade": 5}


@dataclass
class Instrument:
    order_book_id: int
    symbol: str
    decimals: int
    round_lot: int
    mid: int  # price in ticks of 10^-decimals
    orders: dict[int, Order] = field(default_factory=dict)  # by order ID

    def best(self, side: str) -> int | None:
        prices = [o.price for o in self.orders.values() if o.side == side]
        if not prices:
            return None
        return max(prices) if side == "B" else min(prices)


@dataclass
class Order:
    order_id: int
    side: str
    price: int
    quantity: int


class Market:
    """Generates ITCH messages one event at a time."""

    def __init__(self, rng: random.Random, instruments: int, start_ns: int) -> None:
        self.rng = rng
        self.now_ns = start_ns
        self._second: int | None = None
        self._next_order_id = rng.randrange(1, 1 << 40)
        self._next_match_id = rng.randrange(1, 1 << 40)
        ids = rng.sample(range(1, 1 << 32), instruments)  # sparse, as on SGX
        self.instruments = [
            Instrument(
                order_book_id=obid,
                symbol=f"SYN{i:02d}F{rng.randrange(25, 30)}",
                decimals=rng.choice((0, 1, 2)),
                round_lot=rng.choice((1, 1, 5)),
                mid=rng.randrange(1000, 100000),
            )
            for i, obid in enumerate(ids)
        ]

    # ------------------------------------------------------------------ time
    def _tick(self) -> list[bytes]:
        """Advance time; a Seconds message first if a new second has started."""
        self.now_ns += self.rng.randrange(200, 50_000)
        second = self.now_ns // NS_PER_SECOND
        if second == self._second:
            return []
        self._second = second
        return [itch.encode("seconds", {"second": second})]

    @property
    def _ts(self) -> int:
        return self.now_ns % NS_PER_SECOND

    def _msg(self, name: str, values: dict[str, Value]) -> bytes:
        return itch.encode(name, {"timestamp_ns": self._ts, **values})

    # ------------------------------------------------------------------ session
    def session_start(self) -> list[bytes]:
        out = self._tick()
        out.append(self._msg("system_event", {"event_code": "O"}))
        for inst in self.instruments:
            out.append(self._msg("order_book_directory", self._directory(inst)))
        for inst in self.instruments:
            values: dict[str, Value] = {
                "order_book_id": inst.order_book_id,
                "state_name": STATE_CONTINUOUS,
            }
            out.append(self._msg("order_book_state", values))
        return out

    def session_end(self) -> list[bytes]:
        return [*self._tick(), self._msg("system_event", {"event_code": "C"})]

    def _directory(self, inst: Instrument) -> dict[str, Value]:
        return {
            "order_book_id": inst.order_book_id,
            "symbol": inst.symbol,
            "long_name": f"Synthetic future {inst.symbol}",
            "isin": "",
            "financial_product": 3,
            "trading_currency": "USD",
            "decimals_in_price": inst.decimals,
            "decimals_in_nominal_value": 0,
            "odd_lot_size": 0,
            "round_lot_size": inst.round_lot,
            "block_lot_size": 0,
            "nominal_value": 0,
            "number_of_legs": 0,
            "underlying_order_book_id": 0,
            "strike_price": None,  # futures have no strike: the "no price" pattern
            "expiration_date": 20271231,
            "decimals_in_strike_price": 0,
            "put_or_call": 0,
            "ranking_type": 1,
        }

    # ------------------------------------------------------------------ events
    def step(self) -> list[bytes]:
        """The messages of one market event."""
        out = self._tick()
        inst = self.rng.choice(self.instruments)
        kind = self.rng.choices(list(WEIGHTS), weights=list(WEIGHTS.values()))[0]
        if kind != "add" and kind != "trade" and not inst.orders:
            kind = "add"
        out.append(getattr(self, f"_{kind}")(inst))
        return out

    def _add(self, inst: Instrument) -> bytes:
        side = self.rng.choice("BS")
        other = inst.best("S" if side == "B" else "B")
        offset = self.rng.randrange(1, 12)
        price = inst.mid - offset if side == "B" else inst.mid + offset
        if other is not None and (price >= other if side == "B" else price <= other):
            price = other - 1 if side == "B" else other + 1  # never cross the other side
        order = Order(self._next_order_id, side, price, inst.round_lot * self.rng.randrange(1, 50))
        self._next_order_id += self.rng.randrange(1, 4)
        inst.orders[order.order_id] = order
        if self.rng.random() < 0.05:
            inst.mid += self.rng.choice((-1, 1))
        return self._msg(
            "add_order",
            {
                "order_id": order.order_id,
                "order_book_id": inst.order_book_id,
                "side": side,
                "order_book_position": 1,
                "quantity": order.quantity,
                "price": price,
                "order_attributes": 0,
                "lot_type": 2,
                "ranking_time": self.now_ns,
            },
        )

    def _pick(self, inst: Instrument) -> Order:
        return inst.orders[self.rng.choice(list(inst.orders))]

    def _delete(self, inst: Instrument) -> bytes:
        order = inst.orders.pop(self._pick(inst).order_id)
        values: dict[str, Value] = {
            "order_id": order.order_id,
            "order_book_id": inst.order_book_id,
            "side": order.side,
        }
        return self._msg("order_delete", values)

    def _executed(self, inst: Instrument) -> tuple[Order, dict[str, Value]]:
        order = self._pick(inst)
        quantity = (
            self.rng.randrange(1, order.quantity + 1) if self.rng.random() < 0.6 else order.quantity
        )
        order.quantity -= quantity
        if order.quantity == 0:
            del inst.orders[order.order_id]
        self._next_match_id += 1
        values: dict[str, Value] = {
            "order_id": order.order_id,
            "order_book_id": inst.order_book_id,
            "side": order.side,
            "executed_quantity": quantity,
            "match_id": self._next_match_id,
            "combo_group_id": 0,
            "reserved_1": "",
            "reserved_2": "",
        }
        return order, values

    def _execute(self, inst: Instrument) -> bytes:
        _, values = self._executed(inst)
        return self._msg("order_executed", values)

    def _execute_with_price(self, inst: Instrument) -> bytes:
        order, values = self._executed(inst)
        improvement = self.rng.randrange(1, 3)
        price = order.price + improvement if order.side == "B" else order.price - improvement
        values |= {"trade_price": price, "occurred_at_cross": "N", "printable": "Y"}
        return self._msg("order_executed_with_price", values)

    def _trade(self, inst: Instrument) -> bytes:
        self._next_match_id += 1
        return self._msg(
            "trade",
            {
                "match_id": self._next_match_id,
                "combo_group_id": 0,
                "side": self.rng.choice("BS"),
                "quantity": inst.round_lot * self.rng.randrange(1, 20),
                "order_book_id": inst.order_book_id,
                "trade_price": inst.mid,
                "reserved_1": "",
                "reserved_2": "",
                "printable": "Y",
                "occurred_at_cross": "Y",
            },
        )
