"""Unit tests of one instrument's order book."""

from __future__ import annotations

import pytest

from sw.book.order_book import BUY, SELL, BookError, Level, OrderBook


def _book() -> OrderBook:
    book = OrderBook(7)
    book.add(1, BUY, 100, 10)
    book.add(2, BUY, 100, 5)
    book.add(3, BUY, 99, 7)
    book.add(1, SELL, 102, 4)  # order IDs are unique per side only
    book.add(4, SELL, 101, 3)
    return book


def test_levels_aggregate_and_sort_from_the_best_price() -> None:
    book = _book()
    assert book.depth(BUY) == [Level(100, 15, 2), Level(99, 7, 1)]
    assert book.depth(SELL) == [Level(101, 3, 1), Level(102, 4, 1)]
    assert book.best(BUY) == Level(100, 15, 2) and book.best(SELL) == Level(101, 3, 1)
    assert book.depth(BUY, 1) == [Level(100, 15, 2)]
    assert book.level(BUY, 99) == Level(99, 7, 1) and book.level(BUY, 98) is None


def test_executions_reduce_and_remove() -> None:
    book = _book()
    before = book.execute(1, BUY, 4)
    assert before.quantity == 10
    assert book.level(BUY, 100) == Level(100, 11, 2)
    book.execute(1, BUY, 6)  # fully executed: the order and its share of the level go
    assert book.level(BUY, 100) == Level(100, 5, 1)
    assert (BUY, 1) not in book.orders
    book.execute(4, SELL, 3)
    assert book.best(SELL) == Level(102, 4, 1), "an emptied level disappears"


def test_delete_removes_the_order_and_its_level() -> None:
    book = _book()
    assert book.delete(3, BUY).quantity == 7
    assert book.depth(BUY) == [Level(100, 15, 2)]
    book.delete(1, SELL)
    assert (BUY, 1) in book.orders, "the buy order with the same ID stays"


def test_order_without_a_price_rests_outside_the_levels() -> None:
    book = OrderBook(1)
    book.add(9, BUY, None, 5)
    assert book.depth(BUY) == [] and book.orders[(BUY, 9)].quantity == 5
    book.execute(9, BUY, 2)
    assert book.delete(9, BUY).quantity == 3


@pytest.mark.parametrize(
    ("action", "message"),
    [
        (lambda b: b.add(1, BUY, 1, 1), "added twice"),
        (lambda b: b.add(9, BUY, 1, 0), "no quantity"),
        (lambda b: b.add(9, "X", 1, 1), "not B or S"),
        (lambda b: b.execute(42, BUY, 1), "no order"),
        (lambda b: b.execute(1, BUY, 11), "execution of 11"),
        (lambda b: b.execute(1, BUY, 0), "execution of 0"),
        (lambda b: b.delete(4, BUY), "no order"),
    ],
)
def test_messages_that_do_not_fit_are_errors(action: object, message: str) -> None:
    book = _book()
    assert callable(action)
    with pytest.raises(BookError, match=message):
        action(book)


def test_clear() -> None:
    book = _book()
    book.clear()
    assert book.orders == {} and book.best(BUY) is None and book.depth(SELL) == []
