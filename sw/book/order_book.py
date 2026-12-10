"""The order book of one instrument: every resting order, aggregated into price levels per side.

SGX Titan ITCH is market by order: an add carries the order's side, price and quantity, while an
execution or a delete carries only its order ID and side. So the book keeps every order, and each
side keeps its levels (quantity and order count per price) in price order for best-price and depth
queries. Order IDs are unique per side only, so orders are keyed by (side, order ID). An order with
no price (the `0x80000000` pattern) rests outside the levels.
"""

from __future__ import annotations

import bisect
from dataclasses import dataclass

BUY, SELL = "B", "S"


class BookError(ValueError):
    """A message does not fit the book (for example, it names an order the book does not hold)."""


@dataclass(frozen=True)
class Level:
    price: int
    quantity: int
    orders: int


@dataclass
class Order:
    side: str
    price: int | None
    quantity: int


class _Side:
    """One side's levels, with their prices kept sorted (ascending) for best and depth."""

    def __init__(self, best_is_highest: bool) -> None:
        self._best_is_highest = best_is_highest
        self._prices: list[int] = []
        self._levels: dict[int, list[int]] = {}  # price -> [quantity, orders]

    def add(self, price: int, quantity: int) -> None:
        level = self._levels.get(price)
        if level is None:
            bisect.insort(self._prices, price)
            self._levels[price] = [quantity, 1]
        else:
            level[0] += quantity
            level[1] += 1

    def reduce(self, price: int, quantity: int, removed: bool) -> None:
        level = self._levels[price]
        level[0] -= quantity
        level[1] -= int(removed)
        if level[1] == 0:
            del self._levels[price]
            del self._prices[bisect.bisect_left(self._prices, price)]

    def level(self, price: int) -> Level | None:
        level = self._levels.get(price)
        return None if level is None else Level(price, level[0], level[1])

    def depth(self, n: int | None = None) -> list[Level]:
        prices = reversed(self._prices) if self._best_is_highest else iter(self._prices)
        out: list[Level] = []
        for price in prices:
            if n is not None and len(out) == n:
                break
            quantity, orders = self._levels[price]
            out.append(Level(price, quantity, orders))
        return out

    def best(self) -> Level | None:
        if not self._prices:
            return None
        return self.depth(1)[0]


class OrderBook:
    """Orders and price levels of one instrument."""

    def __init__(self, order_book_id: int) -> None:
        self.order_book_id = order_book_id
        self.orders: dict[tuple[str, int], Order] = {}
        self._sides = {BUY: _Side(best_is_highest=True), SELL: _Side(best_is_highest=False)}

    def _side(self, side: str) -> _Side:
        try:
            return self._sides[side]
        except KeyError:
            raise BookError(f"book {self.order_book_id}: side {side!r} is not B or S") from None

    def add(self, order_id: int, side: str, price: int | None, quantity: int) -> None:
        levels = self._side(side)
        key = (side, order_id)
        if key in self.orders:
            raise BookError(f"book {self.order_book_id}: order {side}{order_id} added twice")
        if quantity <= 0:
            raise BookError(f"book {self.order_book_id}: order {side}{order_id} has no quantity")
        self.orders[key] = Order(side, price, quantity)
        if price is not None:
            levels.add(price, quantity)

    def execute(self, order_id: int, side: str, quantity: int) -> Order:
        """Take `quantity` off an order; it leaves the book when nothing is left. Returns the order
        as it was before."""
        order = self._order(order_id, side)
        if not 0 < quantity <= order.quantity:
            raise BookError(
                f"book {self.order_book_id}: execution of {quantity} on order {side}{order_id} "
                f"with {order.quantity} left"
            )
        before = Order(order.side, order.price, order.quantity)
        order.quantity -= quantity
        if order.price is not None:
            self._sides[side].reduce(order.price, quantity, removed=order.quantity == 0)
        if order.quantity == 0:
            del self.orders[(side, order_id)]
        return before

    def delete(self, order_id: int, side: str) -> Order:
        """Remove an order; returns it."""
        order = self._order(order_id, side)
        del self.orders[(side, order_id)]
        if order.price is not None:
            self._sides[side].reduce(order.price, order.quantity, removed=True)
        return order

    def _order(self, order_id: int, side: str) -> Order:
        self._side(side)
        try:
            return self.orders[(side, order_id)]
        except KeyError:
            raise BookError(f"book {self.order_book_id}: no order {side}{order_id}") from None

    def best(self, side: str) -> Level | None:
        """The best level of a side: highest bid or lowest offer."""
        return self._side(side).best()

    def depth(self, side: str, n: int | None = None) -> list[Level]:
        """The side's levels from the best price outwards (all of them, or the first `n`)."""
        return self._side(side).depth(n)

    def level(self, side: str, price: int) -> Level | None:
        return self._side(side).level(price)

    def clear(self) -> None:
        self.orders.clear()
        self._sides = {BUY: _Side(best_is_highest=True), SELL: _Side(best_is_highest=False)}
