import pytest

from bitcoin_arbitrage.monitor.currency import CurrencyPair
from bitcoin_arbitrage.monitor.exchange.bitstamp import Bitstamp
from bitcoin_arbitrage.monitor.exchange.gdax import Gdax
from bitcoin_arbitrage.monitor.market import BookLevel, OrderBook
from bitcoin_arbitrage.monitor.spread_detection import Spread
from bitcoin_arbitrage.monitor.spread_detection import SpreadDifferentCurrenciesError


def test_calculate_spread():
    exchange_one = Bitstamp(CurrencyPair.BTC_EUR)
    exchange_one.last_ask_price = 14_500.0
    exchange_one.last_bid_price = 14_500.0
    exchange_two = Bitstamp(CurrencyPair.BTC_EUR)
    exchange_two.last_ask_price = 14_600.0
    exchange_two.last_bid_price = 14_600.0
    spread = Spread(exchange_one, exchange_two)
    assert spread.spread == 100

    exchange_one = Bitstamp(CurrencyPair.BTC_EUR)
    exchange_one.last_ask_price = 14_600.0
    exchange_one.last_bid_price = 14_600.0
    exchange_two = Bitstamp(CurrencyPair.BTC_EUR)
    exchange_two.last_ask_price = 14_500.0
    exchange_two.last_bid_price = 14_500.0
    spread = Spread(exchange_one, exchange_two)
    assert spread.spread == 100

    exchange_one = Bitstamp(CurrencyPair.BTC_EUR)
    exchange_one.last_ask_price = 14_600.0
    exchange_one.last_bid_price = 14_500.0
    exchange_two = Bitstamp(CurrencyPair.BTC_EUR)
    exchange_two.last_ask_price = 14_600.0
    exchange_two.last_bid_price = 14_500.0
    spread = Spread(exchange_one, exchange_two)
    assert spread.spread == -100

    exchange_one = Bitstamp(CurrencyPair.BTC_EUR)
    exchange_one.last_ask_price = 14_600.0
    exchange_one.last_bid_price = 14_500.0
    exchange_two = Bitstamp(CurrencyPair.BTC_EUR)
    exchange_two.last_ask_price = 14_500.0
    exchange_two.last_bid_price = 14_600.0
    spread = Spread(exchange_one, exchange_two)
    assert spread.spread == 0


def test_different_currencies_exception():
    exchange_one = Bitstamp(CurrencyPair.BTC_EUR)
    exchange_one.last_ask_price = 14_500.0
    exchange_one.last_bid_price = 14_500.0
    exchange_two = Bitstamp(CurrencyPair.BTC_USD)
    exchange_two.last_ask_price = 14_600.0
    exchange_two.last_bid_price = 14_600.0
    with pytest.raises(SpreadDifferentCurrenciesError):
        Spread(exchange_one, exchange_two)


def test_net_spread_is_tighter_than_gross():
    cheap = Bitstamp(CurrencyPair.BTC_EUR)
    cheap.last_ask_price = 50_000.0
    cheap.last_bid_price = 49_990.0
    rich = Gdax(CurrencyPair.BTC_EUR)
    rich.last_ask_price = 51_000.0
    rich.last_bid_price = 50_900.0
    spread = Spread(cheap, rich)
    assert spread.spread == 900
    assert spread.exchange_buy is cheap
    assert spread.exchange_sell is rich
    assert spread.net_spread < spread.spread
    assert spread.executable_qty > 0


def test_book_vwap_caps_size_and_worsens_price(monkeypatch):
    from bitcoin_arbitrage.monitor import settings
    monkeypatch.setattr(settings, 'TRADING_BTC_AMOUNT', 0.5, raising=False)
    cheap = Bitstamp(CurrencyPair.BTC_EUR)
    cheap.last_ask_price = 50_000.0
    cheap.last_bid_price = 49_900.0
    cheap.last_order_book = OrderBook(
        asks=[BookLevel(50_000.0, 0.2), BookLevel(50_400.0, 1.0)],
        bids=[BookLevel(49_900.0, 2.0)],
    )
    rich = Gdax(CurrencyPair.BTC_EUR)
    rich.last_ask_price = 51_200.0
    rich.last_bid_price = 51_000.0
    rich.last_order_book = OrderBook(
        asks=[BookLevel(51_200.0, 2.0)],
        bids=[BookLevel(51_000.0, 0.2), BookLevel(50_600.0, 1.0)],
    )
    spread = Spread(cheap, rich)
    assert spread.executable_qty == pytest.approx(0.5)
    assert spread.buy_vwap > 50_000.0
    assert spread.sell_vwap < 51_000.0
    assert spread.expected_pnl != 0


def test_thin_book_caps_below_desired_size(monkeypatch):
    from bitcoin_arbitrage.monitor import settings
    monkeypatch.setattr(settings, 'TRADING_BTC_AMOUNT', 0.5, raising=False)
    cheap = Bitstamp(CurrencyPair.BTC_EUR)
    cheap.last_ask_price = 50_000.0
    cheap.last_bid_price = 49_900.0
    cheap.last_order_book = OrderBook(
        asks=[BookLevel(50_000.0, 0.1)],
        bids=[BookLevel(49_900.0, 2.0)],
    )
    rich = Gdax(CurrencyPair.BTC_EUR)
    rich.last_ask_price = 51_200.0
    rich.last_bid_price = 51_000.0
    rich.last_order_book = OrderBook(
        asks=[BookLevel(51_200.0, 2.0)],
        bids=[BookLevel(51_000.0, 0.1)],
    )
    spread = Spread(cheap, rich)
    assert spread.executable_qty == pytest.approx(0.1)
    assert spread.buy_vwap == pytest.approx(50_000.0)
    assert spread.sell_vwap == pytest.approx(51_000.0)
