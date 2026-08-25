from __future__ import annotations

import os
from typing import Any

import ccxt

from bitcoin_arbitrage.monitor.currency import CurrencyPair
from bitcoin_arbitrage.monitor.exchange import Exchange, BTCAmount
from bitcoin_arbitrage.monitor.log import setup_logger
from bitcoin_arbitrage.monitor.market import OrderBook, normalize_levels
from bitcoin_arbitrage.monitor.order import Order, OrderState

logger = setup_logger("CcxtExchange")


def _currency_pair_to_ccxt_symbol(pair: CurrencyPair) -> str:
    return pair.value


def _env(*names: str) -> str | None:
    for name in names:
        value = os.environ.get(name)
        if value:
            return value
    return None


class CcxtExchange(Exchange):
    """
    REST adapter using CCXT. Used for tickers, order books, and optional live orders
    when API keys are present and LIVE_TRADING is enabled.
    """

    def __init__(self, exchange_id: str, currency_pair: CurrencyPair):
        super().__init__(currency_pair)
        self.exchange_id = exchange_id

        timeout_ms = int(os.environ.get("CCXT_TIMEOUT_MS", "8000"))
        enable_rate_limit = os.environ.get("CCXT_ENABLE_RATE_LIMIT", "1") in ("1", "true", "yes", "on")
        upper = exchange_id.upper()

        cls = getattr(ccxt, exchange_id, None)
        if cls is None:
            raise ValueError(f"Unknown CCXT exchange id: {exchange_id}")

        credentials = {
            "apiKey": _env(f"CCXT_{upper}_API_KEY", f"{upper}_API_KEY"),
            "secret": _env(f"CCXT_{upper}_SECRET", f"{upper}_API_SECRET", f"{upper}_SECRET"),
            "password": _env(f"CCXT_{upper}_PASSWORD", f"{upper}_PASSPHRASE", f"{upper}_PASSWORD"),
        }
        config: dict[str, Any] = {
            "enableRateLimit": enable_rate_limit,
            "timeout": timeout_ms,
        }
        if credentials["apiKey"] and credentials["secret"]:
            config.update({k: v for k, v in credentials.items() if v})
            self.supports_live_orders = True

        self._client = cls(config)
        try:
            self.taker_fee_bps = float(self._client.fees.get("trading", {}).get("taker", 0.0025)) * 10_000.0
        except Exception:
            self.taker_fee_bps = 25.0

    @property
    def name(self) -> str:
        return f"ccxt:{self.exchange_id}"

    @property
    def currency_pair_api_representation(self) -> str:
        return _currency_pair_to_ccxt_symbol(self.currency_pair)

    @property
    def base_url(self) -> str:
        return ""

    @property
    def ticker_url(self) -> str:
        return ""

    def update_prices(self) -> bool:
        symbol = self.currency_pair_api_representation
        try:
            ticker: dict[str, Any] = self._client.fetch_ticker(symbol)
        except Exception as exc:
            logger.warning(f"CCXT ticker fetch failed for {self.exchange_id} {symbol}: {exc}")
            return False

        ask = ticker.get("ask")
        bid = ticker.get("bid")
        if ask is None or bid is None:
            logger.warning(f"CCXT ticker missing ask/bid for {self.exchange_id} {symbol}: {ticker}")
            return False

        try:
            self.last_ask_price = float(ask)
            self.last_bid_price = float(bid)
        except (TypeError, ValueError):
            logger.warning(f"CCXT ticker ask/bid not numeric for {self.exchange_id} {symbol}: {ask=} {bid=}")
            return False

        return True

    def update_order_book(self) -> bool:
        symbol = self.currency_pair_api_representation
        depth = int(os.environ.get("ORDER_BOOK_DEPTH", "20"))
        try:
            raw = self._client.fetch_order_book(symbol, limit=depth)
        except Exception as exc:
            logger.warning(f"CCXT order book fetch failed for {self.exchange_id} {symbol}: {exc}")
            return False
        try:
            asks = normalize_levels(raw.get("asks"), reverse=False)[:depth]
            bids = normalize_levels(raw.get("bids"), reverse=True)[:depth]
        except (TypeError, ValueError):
            return False
        if not asks or not bids:
            return False
        self.last_order_book = OrderBook(bids=bids, asks=asks)
        return True

    def limit_sell_order(self, amount: BTCAmount, limit: float) -> Order:
        return self._create_limit_order("sell", amount, limit)

    def limit_buy_order(self, amount: BTCAmount, limit: float) -> Order:
        return self._create_limit_order("buy", amount, limit)

    def _create_limit_order(self, side: str, amount: BTCAmount, limit: float) -> Order:
        if not self.supports_live_orders:
            raise NotImplementedError(f"No API keys configured for {self.exchange_id}")
        symbol = self.currency_pair_api_representation
        params = {"timeInForce": "IOC"}
        created = self._client.create_order(symbol, "limit", side, amount, limit, params)
        order_id = created.get("id")
        return Order(exchange=self, order_id=str(order_id) if order_id is not None else "")

    def get_order_state(self, order: Order) -> OrderState:
        symbol = self.currency_pair_api_representation
        fetched = self._client.fetch_order(order.order_id, symbol)
        status = str(fetched.get("status") or "").lower()
        if status in {"closed", "filled"}:
            return OrderState.DONE
        if status in {"canceled", "cancelled", "expired", "rejected"}:
            return OrderState.CANCELLED
        filled = float(fetched.get("filled") or 0)
        amount = float(fetched.get("amount") or 0)
        if amount > 0 and filled >= amount:
            return OrderState.DONE
        return OrderState.PENDING

    def cancel_order(self, order: Order) -> None:
        symbol = self.currency_pair_api_representation
        try:
            self._client.cancel_order(order.order_id, symbol)
        except Exception:
            logger.exception("CCXT cancel failed for %s on %s", order.order_id, self.exchange_id)
