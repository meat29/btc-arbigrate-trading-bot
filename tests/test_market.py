import pytest

from bitcoin_arbitrage.monitor.market import BookLevel, OrderBook, book_from_ticker


def test_walk_asks_vwap():
    book = OrderBook(
        asks=[BookLevel(100.0, 1.0), BookLevel(110.0, 1.0)],
        bids=[BookLevel(99.0, 2.0)],
    )
    vwap, filled = book.walk_asks(1.5)
    assert filled == pytest.approx(1.5)
    assert vwap == pytest.approx((100.0 * 1.0 + 110.0 * 0.5) / 1.5)


def test_walk_bids_stops_at_depth():
    book = OrderBook(bids=[BookLevel(90.0, 0.4)], asks=[BookLevel(91.0, 1.0)])
    vwap, filled = book.walk_bids(1.0)
    assert filled == pytest.approx(0.4)
    assert vwap == pytest.approx(90.0)


def test_synthetic_ticker_book():
    book = book_from_ticker(ask=101.0, bid=100.0, amount=2.0)
    assert book.best_ask == 101.0
    assert book.best_bid == 100.0
    assert book.depth_asks() == 2.0
