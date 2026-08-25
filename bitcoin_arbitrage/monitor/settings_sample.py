import logging
import os
from typing import List

LOG_LEVEL = logging.INFO

from bitcoin_arbitrage.monitor.currency import CurrencyPair

from bitcoin_arbitrage.monitor.exchange import Exchange
from bitcoin_arbitrage.monitor.exchange.bitfinex import Bitfinex
from bitcoin_arbitrage.monitor.exchange.bitstamp import Bitstamp
from bitcoin_arbitrage.monitor.exchange.gdax import Gdax

from bitcoin_arbitrage.monitor.update import UpdateAction
from bitcoin_arbitrage.monitor.update.db_commit import SpreadHistoryToDB
from bitcoin_arbitrage.monitor.update.notification.pushbullet import Pushbullet
from bitcoin_arbitrage.monitor.update.notification.stdout import StdoutNotification
from bitcoin_arbitrage.trader import Trader


def _env_flag(name: str, default: bool = False) -> bool:
    value = os.environ.get(name)
    if value is None:
        return default
    return value.lower() in ('1', 'true', 'yes', 'on')


EXCHANGES: List[Exchange] = [
    Bitfinex(CurrencyPair.BTC_EUR),

    Bitstamp(CurrencyPair.BTC_EUR),
    Bitstamp(CurrencyPair.ETH_EUR),

    Gdax(CurrencyPair.BTC_EUR),
    Gdax(CurrencyPair.ETH_EUR),
    # Modern alternative via CCXT (uncomment after `from ...ccxt_exchange import CcxtExchange`)
    # CcxtExchange("kraken", CurrencyPair.BTC_EUR),
    # CcxtExchange("coinbase", CurrencyPair.BTC_EUR),
]

UPDATE_ACTIONS: List[UpdateAction] = [
    Pushbullet(spread_threshold=500, api_key='DEBUG'),
    StdoutNotification(spread_threshold=50),
    SpreadHistoryToDB(),
    Trader(),
]

UPDATE_INTERVAL = int(os.environ.get('UPDATE_INTERVAL', '15'))  # seconds

TIME_BETWEEN_NOTIFICATIONS = 5 * 60  # Only send a notification every 5 minutes

# Gross spread still used for history / notifications.
MINIMUM_SPREAD_TRADING = 50
MINIMUM_SPREAD_TO_STORE = 0

# Trading uses after-fee, after-slippage, book-sized PnL.
# 2017-era 200€/BTC thresholds will never fire on modern books.
MINIMUM_NET_SPREAD_TRADING = float(os.environ.get('MINIMUM_NET_SPREAD_TRADING', '0'))
MINIMUM_NET_SPREAD_BPS = float(os.environ.get('MINIMUM_NET_SPREAD_BPS', '10'))  # 0.10%
MINIMUM_EXPECTED_PNL = float(os.environ.get('MINIMUM_EXPECTED_PNL', '5'))
SPREAD_CONFIRMATION_CYCLES = int(os.environ.get('SPREAD_CONFIRMATION_CYCLES', '2'))

TRADING_BTC_AMOUNT = float(os.environ.get('TRADING_BTC_AMOUNT', '0.5'))
MIN_TRADE_AMOUNT = float(os.environ.get('MIN_TRADE_AMOUNT', '0.0001'))
TICKER_BOOK_SIZE = float(os.environ.get('TICKER_BOOK_SIZE', '2'))
ORDER_BOOK_DEPTH = int(os.environ.get('ORDER_BOOK_DEPTH', '20'))

# Paper trading is the default. Live trading requires LIVE_TRADING=1 AND
# PAPER_TRADING=0 AND working API keys on BOTH venues of the pair.
TRADING_ENABLED = _env_flag('TRADING_ENABLED', True)
PAPER_TRADING = _env_flag('PAPER_TRADING', True)
LIVE_TRADING = _env_flag('LIVE_TRADING', False)
HALT_TRADING = _env_flag('HALT_TRADING', False)
HALT_TRADING_FILE = os.environ.get('HALT_TRADING_FILE', 'HALT_TRADING')

MAX_TRADES_PER_DAY = int(os.environ.get('MAX_TRADES_PER_DAY', '20'))
TRADE_COOLDOWN_SECONDS = float(os.environ.get('TRADE_COOLDOWN_SECONDS', '60'))
MAX_CONSECUTIVE_LOSSES = int(os.environ.get('MAX_CONSECUTIVE_LOSSES', '3'))
MAX_DAILY_LOSS = float(os.environ.get('MAX_DAILY_LOSS', '0'))  # 0 disables
MIN_BASE_RESERVE = float(os.environ.get('MIN_BASE_RESERVE', '0'))
MIN_QUOTE_RESERVE = float(os.environ.get('MIN_QUOTE_RESERVE', '0'))
LIVE_LIMIT_BUFFER_BPS = float(os.environ.get('LIVE_LIMIT_BUFFER_BPS', '8'))

TRADING_LIMIT_PUFFER = 10  # Fiat Amount (legacy)
TRADING_ORDER_STATE_UPDATE_INTERVAL = 1
TRADING_TIME_UNTIL_ORDER_CANCELLATION = 30

# Fee & slippage model (basis points = 1/100 of a percent).
# Extra slippage is applied on top of order-book VWAP for latency risk.
DEFAULT_TAKER_FEE_BPS = float(os.environ.get('DEFAULT_TAKER_FEE_BPS', '25'))
DEFAULT_SLIPPAGE_BPS = float(os.environ.get('DEFAULT_SLIPPAGE_BPS', '5'))
EXCHANGE_TAKER_FEE_BPS = {
    'Gdax': 50.0,
    'Bitstamp': 40.0,
    'Bitfinex': 20.0,
}

# Optional paper inventory overrides: {'Gdax:BTC/EUR': {'base': 0.5, 'quote': 25000}}
PAPER_STARTING_BALANCES = {}

GDAX_KEY = os.environ.get('GDAX_KEY')
GDAX_SECRET = os.environ.get('GDAX_SECRET')
GDAX_PASSPHRASE = os.environ.get('GDAX_PASSPHRASE')

# Modern Coinbase Exchange env names (recommended)
COINBASE_EXCHANGE_KEY = os.environ.get('COINBASE_EXCHANGE_KEY')
COINBASE_EXCHANGE_SECRET = os.environ.get('COINBASE_EXCHANGE_SECRET')
COINBASE_EXCHANGE_PASSPHRASE = os.environ.get('COINBASE_EXCHANGE_PASSPHRASE')

# Exchange request tuning
EXCHANGE_REQUEST_TIMEOUT_SECONDS = int(os.environ.get('EXCHANGE_REQUEST_TIMEOUT_SECONDS', '8'))
EXCHANGE_REQUEST_MAX_ATTEMPTS = int(os.environ.get('EXCHANGE_REQUEST_MAX_ATTEMPTS', '2'))
