import pytest

from bitcoin_arbitrage.monitor import settings
from bitcoin_arbitrage.monitor.currency import CurrencyPair
from bitcoin_arbitrage.monitor.exchange.bitstamp import Bitstamp
from bitcoin_arbitrage.monitor.exchange.gdax import Gdax
from bitcoin_arbitrage.monitor.execution import LiveExecutor, PaperExecutor
from bitcoin_arbitrage.monitor.inventory import reset_inventory, venue_key
from bitcoin_arbitrage.monitor.market import BookLevel, OrderBook
from bitcoin_arbitrage.monitor.risk import reset_risk
from bitcoin_arbitrage.monitor.spread_detection import Spread, SpreadConfirmationTracker


def _wide_spread() -> Spread:
    cheap = Bitstamp(CurrencyPair.BTC_EUR)
    cheap.last_ask_price = 50_000.0
    cheap.last_bid_price = 49_990.0
    cheap.last_order_book = OrderBook(
        asks=[BookLevel(50_000.0, 2.0)],
        bids=[BookLevel(49_990.0, 2.0)],
    )
    rich = Gdax(CurrencyPair.BTC_EUR)
    rich.last_ask_price = 51_200.0
    rich.last_bid_price = 51_100.0
    rich.last_order_book = OrderBook(
        asks=[BookLevel(51_200.0, 2.0)],
        bids=[BookLevel(51_100.0, 2.0)],
    )
    return Spread(cheap, rich)


def test_paper_trade_moves_inventory_and_books_pnl():
    reset_inventory()
    spread = _wide_spread()
    inventory = reset_inventory()
    buy = inventory.ensure(spread.exchange_buy)
    sell = inventory.ensure(spread.exchange_sell)
    buy.quote = 100_000.0
    buy.base = 0.0
    sell.base = 1.0
    sell.quote = 0.0

    result = PaperExecutor().execute(spread)
    assert result.ok
    assert result.mode == 'paper'
    assert result.net_pnl > 0
    assert inventory.balances[venue_key(spread.exchange_buy)].base == pytest.approx(spread.executable_qty)
    assert inventory.balances[venue_key(spread.exchange_sell)].base == pytest.approx(1.0 - spread.executable_qty)


def test_paper_trade_rejects_empty_inventory():
    spread = _wide_spread()
    inventory = reset_inventory()
    buy = inventory.ensure(spread.exchange_buy)
    sell = inventory.ensure(spread.exchange_sell)
    buy.quote = 0.0
    sell.base = 0.0
    result = PaperExecutor().execute(spread)
    assert result.ok is False
    assert result.status == 'rejected'


def test_live_trade_refuses_venues_without_keys():
    spread = _wide_spread()
    result = LiveExecutor().execute(spread)
    assert result.ok is False
    assert 'Live trading requires both venues' in result.notes


def test_confirmation_requires_repeated_edge(monkeypatch):
    monkeypatch.setattr(settings, 'SPREAD_CONFIRMATION_CYCLES', 2, raising=False)
    monkeypatch.setattr(settings, 'MINIMUM_EXPECTED_PNL', 1.0, raising=False)
    monkeypatch.setattr(settings, 'MINIMUM_NET_SPREAD_BPS', 1.0, raising=False)
    monkeypatch.setattr(settings, 'MINIMUM_NET_SPREAD_TRADING', 0.0, raising=False)
    tracker = SpreadConfirmationTracker()
    first = _wide_spread()
    confirmed = tracker.apply([first])
    assert first.confirmation_count == 1
    assert confirmed == []
    second = _wide_spread()
    confirmed = tracker.apply([second])
    assert second.confirmation_count == 2
    assert confirmed


def test_risk_cooldown_and_daily_cap(monkeypatch):
    monkeypatch.setattr(settings, 'TRADE_COOLDOWN_SECONDS', 60, raising=False)
    monkeypatch.setattr(settings, 'MAX_TRADES_PER_DAY', 1, raising=False)
    monkeypatch.setattr(settings, 'TRADING_ENABLED', True, raising=False)
    monkeypatch.setattr(settings, 'HALT_TRADING', False, raising=False)
    monkeypatch.setattr(settings, 'HALT_TRADING_FILE', '___no_such_halt_file___', raising=False)
    risk = reset_risk()
    allowed, _ = risk.can_trade()
    assert allowed
    risk.record_trade(10.0, '€', True)
    allowed, reason = risk.can_trade()
    assert allowed is False
    assert 'Daily trade cap' in reason or 'Cooldown' in reason
