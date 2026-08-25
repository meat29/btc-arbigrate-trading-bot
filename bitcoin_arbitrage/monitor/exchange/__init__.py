import json
import os
import sys
import threading
import requests

from abc import ABC, abstractmethod
from typing import Optional

from bitcoin_arbitrage.monitor.currency import CurrencyPair, BTCAmount
from bitcoin_arbitrage.monitor.market import OrderBook, book_from_ticker, normalize_levels
from bitcoin_arbitrage.monitor.order import Order, OrderState

from bitcoin_arbitrage.monitor.log import setup_logger

logger = setup_logger('Exchange')
REQUEST_TIMEOUT_SECONDS = int(os.environ.get('EXCHANGE_REQUEST_TIMEOUT_SECONDS', '8'))
REQUEST_MAX_ATTEMPTS = max(1, int(os.environ.get('EXCHANGE_REQUEST_MAX_ATTEMPTS', '2')))
_SESSION = requests.Session()
_SESSION.headers.update({'User-Agent': 'bitcoin-arbitrage-trading-bot/modernized'})
_SESSION_LOCK = threading.Lock()


def http_get_json(url: str) -> tuple[Optional[object], Optional[int], Optional[Exception]]:
    last_request_error: Optional[Exception] = None
    last_status_code: Optional[int] = None
    for attempt in range(1, REQUEST_MAX_ATTEMPTS + 1):
        try:
            with _SESSION_LOCK:
                response = _SESSION.get(url, timeout=REQUEST_TIMEOUT_SECONDS)
        except requests.RequestException as exc:
            last_request_error = exc
            if attempt < REQUEST_MAX_ATTEMPTS:
                continue
            return None, None, exc

        last_status_code = response.status_code
        if response.status_code != 200:
            if response.status_code == 429 or response.status_code >= 500:
                if attempt < REQUEST_MAX_ATTEMPTS:
                    continue
            return None, last_status_code, None
        try:
            return response.json(), last_status_code, None
        except (json.decoder.JSONDecodeError, ValueError) as exc:
            return None, last_status_code, exc
    return None, last_status_code, last_request_error


class Exchange(ABC):
    supports_live_orders = False
    taker_fee_bps: Optional[float] = None

    @property
    def name(self) -> str:
        return str(self.__class__.__name__)

    @property
    @abstractmethod
    def currency_pair_api_representation(self) -> str:
        raise NotImplementedError

    @property
    @abstractmethod
    def base_url(self) -> str:
        raise NotImplementedError

    @property
    @abstractmethod
    def ticker_url(self) -> str:
        raise NotImplementedError

    @property
    def order_book_url(self) -> Optional[str]:
        return None

    def _extract_prices_from_ticker(self, payload: object) -> tuple[float, float]:
        """
        Return (ask, bid) from exchange ticker payload.
        Default implementation expects dict payloads with 'ask' and 'bid' fields.
        """
        if not isinstance(payload, dict):
            raise TypeError('Ticker payload must be a dict for default parser.')
        ask = float(payload.get('ask'))
        bid = float(payload.get('bid'))
        return ask, bid

    def _extract_order_book(self, payload: object) -> OrderBook:
        if not isinstance(payload, dict):
            raise TypeError('Order book payload must be a dict for default parser.')
        asks = normalize_levels(payload.get('asks') or payload.get('Asks'), reverse=False)
        bids = normalize_levels(payload.get('bids') or payload.get('Bids'), reverse=True)
        depth = int(os.environ.get('ORDER_BOOK_DEPTH', '20'))
        return OrderBook(bids=bids[:depth], asks=asks[:depth])

    def __init__(self, currency_pair: CurrencyPair):
        self.currency_pair = currency_pair
        self.last_ask_price: Optional[float] = None
        self.last_bid_price: Optional[float] = None
        self.last_order_book: Optional[OrderBook] = None

    def __str__(self):
        return f"{self.name} ({self.currency_pair.value})"

    @property
    def summary(self):
        return self.__str__() + f"\n - Ask: {self.last_ask_price}" \
                                f"\n - Bid: {self.last_bid_price}"

    def refresh_market_data(self) -> bool:
        """Prefer a real order book; fall back to ticker + synthetic depth."""
        if self.update_order_book():
            if self.last_order_book and self.last_order_book.best_ask and self.last_order_book.best_bid:
                self.last_ask_price = self.last_order_book.best_ask
                self.last_bid_price = self.last_order_book.best_bid
            return True
        if self.update_prices():
            return self.synthesize_book_from_ticker()
        return False

    def update_prices(self) -> bool:
        payload, status_code, error = http_get_json(self.ticker_url)
        if payload is None:
            if error:
                logger.warning(f'Could not update prices for {self}. Request failed: {error}')
            else:
                logger.warning(
                    f'Could not update prices for {self}. API returned status {status_code}.'
                )
            return False
        try:
            ask, bid = self._extract_prices_from_ticker(payload)
            self.last_ask_price = ask
            self.last_bid_price = bid
            return True
        except (TypeError, ValueError):
            logger.error(f'Could not update prices for {self}. Error on json processing:')
            logger.error(sys.exc_info())
            return False

    def update_order_book(self) -> bool:
        url = self.order_book_url
        if not url:
            return False
        payload, status_code, error = http_get_json(url)
        if payload is None:
            logger.warning(
                f'Could not update order book for {self}. status={status_code} error={error}'
            )
            return False
        try:
            book = self._extract_order_book(payload)
        except (TypeError, ValueError):
            logger.warning(f'Could not parse order book for {self}.')
            return False
        if not book.asks or not book.bids:
            return False
        self.last_order_book = book
        return True

    def synthesize_book_from_ticker(self) -> bool:
        if self.last_ask_price is None or self.last_bid_price is None:
            return False
        amount = float(os.environ.get('TICKER_BOOK_SIZE', '2'))
        self.last_order_book = book_from_ticker(self.last_ask_price, self.last_bid_price, amount)
        return True

    @abstractmethod
    def limit_buy_order(self, amount: BTCAmount, limit: float) -> Order:
        raise NotImplementedError

    @abstractmethod
    def limit_sell_order(self, amount: BTCAmount, limit: float) -> Order:
        raise NotImplementedError

    def get_order_state(self, order: Order) -> OrderState:
        raise NotImplementedError

    def cancel_order(self, order: Order) -> None:
        raise NotImplementedError
