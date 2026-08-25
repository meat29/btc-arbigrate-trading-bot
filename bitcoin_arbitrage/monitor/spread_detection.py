from __future__ import annotations

from bitcoin_arbitrage.monitor.config_values import cfg
from bitcoin_arbitrage.monitor.exchange import Exchange
from bitcoin_arbitrage.monitor.fees import effective_buy_price, effective_sell_price, fee_cost
from bitcoin_arbitrage.monitor.log import setup_logger
from bitcoin_arbitrage.monitor.market import OrderBook, book_from_ticker

logger = setup_logger('Spread')


class SpreadDifferentCurrenciesError(Exception):
    pass


class SpreadMissingPriceError(Exception):
    pass


class Spread:
    def __init__(self, exchange_one: Exchange, exchange_two: Exchange) -> None:
        if exchange_one.currency_pair != exchange_two.currency_pair:
            logger.debug('Spread between different currency pairs is not supported')
            raise SpreadDifferentCurrenciesError('Spread between different currency pairs is not supported')
        self.exchange_one = exchange_one
        self.exchange_two = exchange_two
        self.exchange_buy: Exchange | None = None
        self.exchange_sell: Exchange | None = None
        self.buy_vwap: float = 0.0
        self.sell_vwap: float = 0.0
        self.executable_qty: float = 0.0
        self.expected_pnl: float = 0.0
        self.confirmation_count: int = 0
        self.spread = self._calculate_spread()
        self.net_spread = self._calculate_net_spread()
        self._size_from_books()

    def __str__(self) -> str:
        return self.summary

    def __repr__(self) -> str:
        return self.__str__()

    @property
    def key(self) -> tuple[str, str, str]:
        buy = self.exchange_buy.name if self.exchange_buy else '?'
        sell = self.exchange_sell.name if self.exchange_sell else '?'
        pair = self.exchange_one.currency_pair.value
        return buy, sell, pair

    @property
    def summary(self) -> str:
        return (
            f'{self.exchange_buy} [{self.buy_vwap or self.exchange_buy.last_ask_price}] -> '
            f'{self.exchange_sell} [{self.sell_vwap or self.exchange_sell.last_bid_price}] -> '
            f'Spread: {self.spread_with_currency} | Net: {self.net_spread_with_currency} | '
            f'Qty: {self.executable_qty:.6f} | PnL: {self.expected_pnl:.2f}'
        )

    @property
    def spread_with_currency(self) -> str:
        return f'{self.spread} {self.exchange_buy.currency_pair.fiat_symbol}'

    @property
    def net_spread_with_currency(self) -> str:
        return f'{self.net_spread:.2f} {self.exchange_buy.currency_pair.fiat_symbol}'

    @property
    def spread_percentage(self):
        bid = self.exchange_buy.last_bid_price or 0.0
        return self.spread / bid if bid else 0.0

    @property
    def net_spread_percentage(self):
        bid = self.exchange_buy.last_bid_price or 0.0
        return self.net_spread / bid if bid else 0.0

    @property
    def net_spread_bps(self) -> float:
        ask = float(self.exchange_buy.last_ask_price or 0.0)
        if ask <= 0:
            return 0.0
        return (self.net_spread / ask) * 10_000.0

    def _book(self, exchange: Exchange) -> OrderBook:
        book = getattr(exchange, 'last_order_book', None)
        if book and (book.asks or book.bids):
            return book
        synthetic_size = float(cfg('TICKER_BOOK_SIZE', 2.0))
        return book_from_ticker(exchange.last_ask_price, exchange.last_bid_price, synthetic_size)

    def _calculate_spread(self) -> int:
        if None in [self.exchange_one.last_bid_price, self.exchange_one.last_ask_price,
                    self.exchange_two.last_bid_price, self.exchange_two.last_ask_price]:
            logger.warning('Cannot calculate this spread because one of the prices is missing.')
            raise SpreadMissingPriceError('Cannot calculate this spread because one of the prices is missing.')

        d1 = int(self.exchange_one.last_bid_price - self.exchange_two.last_ask_price)
        d2 = int(self.exchange_two.last_bid_price - self.exchange_one.last_ask_price)

        if d1 > d2:
            self.exchange_buy = self.exchange_two
            self.exchange_sell = self.exchange_one
            return d1
        self.exchange_buy = self.exchange_one
        self.exchange_sell = self.exchange_two
        return d2

    def _calculate_net_spread(self) -> float:
        buy_ask = float(self.exchange_buy.last_ask_price)
        sell_bid = float(self.exchange_sell.last_bid_price)
        net = effective_sell_price(sell_bid, self.exchange_sell) - effective_buy_price(buy_ask, self.exchange_buy)
        return float(net)

    def _size_from_books(self) -> None:
        desired = float(cfg('TRADING_BTC_AMOUNT', 0.5))
        min_qty = float(cfg('MIN_TRADE_AMOUNT', 0.0001))
        buy_book = self._book(self.exchange_buy)
        sell_book = self._book(self.exchange_sell)
        available = min(buy_book.depth_asks(), sell_book.depth_bids(), desired)
        if available < min_qty:
            self.executable_qty = 0.0
            self.buy_vwap = float(self.exchange_buy.last_ask_price or 0.0)
            self.sell_vwap = float(self.exchange_sell.last_bid_price or 0.0)
            self.expected_pnl = 0.0
            return

        buy_vwap, buy_filled = buy_book.walk_asks(available)
        sell_vwap, sell_filled = sell_book.walk_bids(available)
        qty = min(buy_filled, sell_filled)
        if qty < min_qty or buy_vwap <= 0 or sell_vwap <= 0:
            self.executable_qty = 0.0
            self.buy_vwap = buy_vwap
            self.sell_vwap = sell_vwap
            self.expected_pnl = 0.0
            return

        buy_px = effective_buy_price(buy_vwap, self.exchange_buy)
        sell_px = effective_sell_price(sell_vwap, self.exchange_sell)
        self.buy_vwap = buy_vwap
        self.sell_vwap = sell_vwap
        self.executable_qty = qty
        self.expected_pnl = (sell_px - buy_px) * qty

    def is_above_trading_thresehold(self) -> bool:
        # Keep the historical misspelling — callers already use it.
        return self.is_tradeable()

    def is_tradeable(self) -> bool:
        min_qty = float(cfg('MIN_TRADE_AMOUNT', 0.0001))
        min_pnl = float(cfg('MINIMUM_EXPECTED_PNL', 5.0))
        min_net_abs = float(cfg('MINIMUM_NET_SPREAD_TRADING', 0.0))
        min_net_bps = float(cfg('MINIMUM_NET_SPREAD_BPS', 10.0))
        required_cycles = int(cfg('SPREAD_CONFIRMATION_CYCLES', 2))
        if self.executable_qty < min_qty:
            return False
        if self.expected_pnl < min_pnl:
            return False
        if self.net_spread < min_net_abs:
            return False
        if self.net_spread_bps < min_net_bps:
            return False
        if self.confirmation_count < required_cycles:
            return False
        return True

    def quote_fee_estimates(self) -> tuple[float, float]:
        buy_fee = fee_cost(self.executable_qty * self.buy_vwap, self.exchange_buy)
        sell_fee = fee_cost(self.executable_qty * self.sell_vwap, self.exchange_sell)
        return buy_fee, sell_fee


class SpreadConfirmationTracker:
    """Require the same venue pair to stay profitable for N cycles before trading."""

    def __init__(self) -> None:
        self._streaks: dict[tuple[str, str, str], int] = {}

    def apply(self, spreads: list[Spread]) -> list[Spread]:
        required = int(cfg('SPREAD_CONFIRMATION_CYCLES', 2))
        seen: set[tuple[str, str, str]] = set()
        min_pnl = float(cfg('MINIMUM_EXPECTED_PNL', 5.0))
        min_net_bps = float(cfg('MINIMUM_NET_SPREAD_BPS', 10.0))
        min_net_abs = float(cfg('MINIMUM_NET_SPREAD_TRADING', 0.0))

        for spread in spreads:
            key = spread.key
            seen.add(key)
            looks_good = (
                spread.expected_pnl >= min_pnl
                and spread.net_spread_bps >= min_net_bps
                and spread.net_spread >= min_net_abs
                and spread.executable_qty > 0
            )
            self._streaks[key] = self._streaks.get(key, 0) + 1 if looks_good else 0
            spread.confirmation_count = self._streaks[key]

        for key in list(self._streaks):
            if key not in seen:
                self._streaks[key] = 0

        return [spread for spread in spreads if spread.confirmation_count >= required]
