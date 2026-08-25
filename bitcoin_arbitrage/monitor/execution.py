from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from typing import Optional

from bitcoin_arbitrage.monitor.config_values import cfg
from bitcoin_arbitrage.monitor.exchange import Exchange
from bitcoin_arbitrage.monitor.fees import fee_cost
from bitcoin_arbitrage.monitor.inventory import get_inventory
from bitcoin_arbitrage.monitor.log import setup_logger
from bitcoin_arbitrage.monitor.order import Order, OrderState
from bitcoin_arbitrage.monitor.spread_detection import Spread

logger = setup_logger('Execution')


@dataclass
class ExecutionResult:
    ok: bool
    mode: str
    amount: float
    buy_vwap: float
    sell_vwap: float
    gross_spread: float
    net_pnl: float
    buy_fee: float
    sell_fee: float
    status: str
    notes: str
    buy_order_id: Optional[str] = None
    sell_order_id: Optional[str] = None


def trading_mode() -> str:
    live = bool(cfg('LIVE_TRADING', False))
    paper = bool(cfg('PAPER_TRADING', True))
    if live and not paper:
        return 'live'
    return 'paper'


class PaperExecutor:
    def execute(self, spread: Spread) -> ExecutionResult:
        amount = spread.executable_qty
        buy_fee, sell_fee = spread.quote_fee_estimates()
        buy_cost = amount * spread.buy_vwap + buy_fee
        sell_proceeds = amount * spread.sell_vwap - sell_fee
        pnl = sell_proceeds - buy_cost
        inventory = get_inventory()
        can, reason = inventory.can_execute(
            spread.exchange_buy, spread.exchange_sell, amount, spread.buy_vwap
        )
        if not can:
            return ExecutionResult(
                ok=False,
                mode='paper',
                amount=amount,
                buy_vwap=spread.buy_vwap,
                sell_vwap=spread.sell_vwap,
                gross_spread=float(spread.spread),
                net_pnl=0.0,
                buy_fee=buy_fee,
                sell_fee=sell_fee,
                status='rejected',
                notes=reason,
            )

        quote_symbol = spread.exchange_buy.currency_pair.fiat_symbol
        inventory.apply_fill(
            spread.exchange_buy,
            spread.exchange_sell,
            amount,
            spread.buy_vwap,
            spread.sell_vwap,
            buy_fee,
            sell_fee,
            quote_symbol,
        )
        logger.info(
            'paper_fill %s amount=%.6f buy=%.2f sell=%.2f pnl=%.4f',
            spread.summary,
            amount,
            spread.buy_vwap,
            spread.sell_vwap,
            pnl,
        )
        return ExecutionResult(
            ok=True,
            mode='paper',
            amount=amount,
            buy_vwap=spread.buy_vwap,
            sell_vwap=spread.sell_vwap,
            gross_spread=float(spread.spread),
            net_pnl=pnl,
            buy_fee=buy_fee,
            sell_fee=sell_fee,
            status='filled',
            notes='Simultaneous paper fill at book VWAP',
            buy_order_id='paper-buy',
            sell_order_id='paper-sell',
        )


class LiveExecutor:
    """
    Place both legs as close together as possible (IOC limit orders).
    If either exchange cannot trade live, refuse. If fills mismatch, halt.
    """

    def execute(self, spread: Spread) -> ExecutionResult:
        buy_ex: Exchange = spread.exchange_buy
        sell_ex: Exchange = spread.exchange_sell
        if not buy_ex.supports_live_orders or not sell_ex.supports_live_orders:
            return ExecutionResult(
                ok=False,
                mode='live',
                amount=spread.executable_qty,
                buy_vwap=spread.buy_vwap,
                sell_vwap=spread.sell_vwap,
                gross_spread=float(spread.spread),
                net_pnl=0.0,
                buy_fee=0.0,
                sell_fee=0.0,
                status='rejected',
                notes=(
                    'Live trading requires both venues to support live orders. '
                    f'buy={buy_ex.name}:{buy_ex.supports_live_orders} '
                    f'sell={sell_ex.name}:{sell_ex.supports_live_orders}'
                ),
            )

        amount = spread.executable_qty
        buy_limit = spread.buy_vwap * (1.0 + float(cfg('LIVE_LIMIT_BUFFER_BPS', 8.0)) / 10_000.0)
        sell_limit = spread.sell_vwap * (1.0 - float(cfg('LIVE_LIMIT_BUFFER_BPS', 8.0)) / 10_000.0)

        try:
            sell_order, buy_order = self._place_both(sell_ex, buy_ex, amount, sell_limit, buy_limit)
        except Exception as exc:
            logger.exception('Live order placement failed')
            return ExecutionResult(
                ok=False,
                mode='live',
                amount=amount,
                buy_vwap=spread.buy_vwap,
                sell_vwap=spread.sell_vwap,
                gross_spread=float(spread.spread),
                net_pnl=0.0,
                buy_fee=0.0,
                sell_fee=0.0,
                status='error',
                notes=f'Placement failed: {exc}',
            )

        sell_state = _safe_state(sell_order)
        buy_state = _safe_state(buy_order)
        if sell_state is OrderState.DONE and buy_state is OrderState.DONE:
            buy_fee = fee_cost(amount * spread.buy_vwap, buy_ex)
            sell_fee = fee_cost(amount * spread.sell_vwap, sell_ex)
            pnl = (amount * spread.sell_vwap - sell_fee) - (amount * spread.buy_vwap + buy_fee)
            quote_symbol = buy_ex.currency_pair.fiat_symbol
            get_inventory().apply_fill(
                buy_ex, sell_ex, amount, spread.buy_vwap, spread.sell_vwap, buy_fee, sell_fee, quote_symbol
            )
            return ExecutionResult(
                ok=True,
                mode='live',
                amount=amount,
                buy_vwap=spread.buy_vwap,
                sell_vwap=spread.sell_vwap,
                gross_spread=float(spread.spread),
                net_pnl=pnl,
                buy_fee=buy_fee,
                sell_fee=sell_fee,
                status='filled',
                notes='Both IOC legs reported done',
                buy_order_id=str(buy_order.order_id) if buy_order else None,
                sell_order_id=str(sell_order.order_id) if sell_order else None,
            )

        from bitcoin_arbitrage.monitor.risk import get_risk
        get_risk().halt(
            f'Live leg mismatch buy={buy_state} sell={sell_state}. Manual flatten required.'
        )
        _cancel_quietly(buy_ex, buy_order)
        _cancel_quietly(sell_ex, sell_order)
        return ExecutionResult(
            ok=False,
            mode='live',
            amount=amount,
            buy_vwap=spread.buy_vwap,
            sell_vwap=spread.sell_vwap,
            gross_spread=float(spread.spread),
            net_pnl=0.0,
            buy_fee=0.0,
            sell_fee=0.0,
            status='mismatch',
            notes=f'buy={buy_state} sell={sell_state}',
            buy_order_id=str(buy_order.order_id) if buy_order else None,
            sell_order_id=str(sell_order.order_id) if sell_order else None,
        )

    def _place_both(
        self,
        sell_ex: Exchange,
        buy_ex: Exchange,
        amount: float,
        sell_limit: float,
        buy_limit: float,
    ) -> tuple[Order, Order]:
        # Submit both legs in parallel so they hit the books together.
        with ThreadPoolExecutor(max_workers=2) as pool:
            sell_fut = pool.submit(sell_ex.limit_sell_order, amount, sell_limit)
            buy_fut = pool.submit(buy_ex.limit_buy_order, amount, buy_limit)
            sell_order = sell_fut.result()
            buy_order = buy_fut.result()
        return sell_order, buy_order


def _safe_state(order: Order | None) -> OrderState:
    if order is None or not order.order_id:
        return OrderState.CANCELLED
    try:
        return order.get_state()
    except Exception:
        logger.exception('Could not fetch order state for %s', order.order_id)
        return OrderState.PENDING


def _cancel_quietly(exchange: Exchange, order: Order | None) -> None:
    if order is None:
        return
    try:
        exchange.cancel_order(order)
    except Exception:
        logger.exception('Cancel failed for %s on %s', getattr(order, 'order_id', None), exchange)


def execute_spread(spread: Spread) -> ExecutionResult:
    mode = trading_mode()
    if mode == 'live':
        return LiveExecutor().execute(spread)
    return PaperExecutor().execute(spread)
