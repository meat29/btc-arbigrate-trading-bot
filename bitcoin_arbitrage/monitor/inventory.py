from __future__ import annotations

from dataclasses import dataclass, field

from bitcoin_arbitrage.monitor.config_values import cfg
from bitcoin_arbitrage.monitor.log import setup_logger

logger = setup_logger('Inventory')


def venue_key(exchange) -> str:
    pair = getattr(exchange, 'currency_pair', None)
    pair_value = pair.value if pair is not None else '?'
    return f'{exchange.name}:{pair_value}'


@dataclass
class Balance:
    base: float = 0.0
    quote: float = 0.0


@dataclass
class InventoryBook:
    balances: dict[str, Balance] = field(default_factory=dict)
    realized_pnl: dict[str, float] = field(default_factory=dict)

    def ensure(self, exchange) -> Balance:
        key = venue_key(exchange)
        if key not in self.balances:
            self.balances[key] = self._default_balance(exchange)
        return self.balances[key]

    def _default_balance(self, exchange) -> Balance:
        configured = cfg('PAPER_STARTING_BALANCES', {}) or {}
        key = venue_key(exchange)
        pair = exchange.currency_pair.value
        # Allow several key shapes in settings.
        raw = (
            configured.get(key)
            or configured.get((exchange.name, pair))
            or configured.get(exchange.name)
            or {}
        )
        trade_amount = float(cfg('TRADING_BTC_AMOUNT', 0.5))
        ask = float(exchange.last_ask_price or 0.0)
        default_quote = trade_amount * ask * 2 if ask > 0 else 0.0
        return Balance(
            base=float(raw.get('base', trade_amount)),
            quote=float(raw.get('quote', default_quote)),
        )

    def snapshot(self) -> dict[str, dict[str, float]]:
        return {key: {'base': bal.base, 'quote': bal.quote} for key, bal in self.balances.items()}

    def can_execute(self, buy_exchange, sell_exchange, amount: float, buy_vwap: float) -> tuple[bool, str]:
        buy = self.ensure(buy_exchange)
        sell = self.ensure(sell_exchange)
        quote_needed = amount * buy_vwap
        min_base = float(cfg('MIN_BASE_RESERVE', 0.0))
        min_quote = float(cfg('MIN_QUOTE_RESERVE', 0.0))
        if sell.base - amount < min_base:
            return False, f'Insufficient base on {venue_key(sell_exchange)} ({sell.base:.6f} < {amount + min_base:.6f})'
        if buy.quote - quote_needed < min_quote:
            return False, f'Insufficient quote on {venue_key(buy_exchange)} ({buy.quote:.2f} < {quote_needed + min_quote:.2f})'
        return True, 'ok'

    def apply_fill(
        self,
        buy_exchange,
        sell_exchange,
        amount: float,
        buy_vwap: float,
        sell_vwap: float,
        buy_fee: float,
        sell_fee: float,
        quote_symbol: str,
    ) -> float:
        """
        Inventory arb: buy base on the cheap venue, sell base on the expensive venue.
        Quote decreases on the buy venue, increases on the sell venue.
        """
        buy = self.ensure(buy_exchange)
        sell = self.ensure(sell_exchange)
        buy_cost = amount * buy_vwap + buy_fee
        sell_proceeds = amount * sell_vwap - sell_fee
        buy.quote -= buy_cost
        buy.base += amount
        sell.base -= amount
        sell.quote += sell_proceeds
        pnl = sell_proceeds - buy_cost
        self.realized_pnl[quote_symbol] = self.realized_pnl.get(quote_symbol, 0.0) + pnl
        logger.info(
            'inventory_update buy=%s sell=%s amount=%.6f pnl=%.4f %s buy_bal=%s sell_bal=%s',
            venue_key(buy_exchange),
            venue_key(sell_exchange),
            amount,
            pnl,
            quote_symbol,
            {'base': round(buy.base, 8), 'quote': round(buy.quote, 4)},
            {'base': round(sell.base, 8), 'quote': round(sell.quote, 4)},
        )
        return pnl


_INVENTORY: InventoryBook | None = None


def get_inventory() -> InventoryBook:
    global _INVENTORY
    if _INVENTORY is None:
        _INVENTORY = InventoryBook()
    return _INVENTORY


def reset_inventory() -> InventoryBook:
    global _INVENTORY
    _INVENTORY = InventoryBook()
    return _INVENTORY
