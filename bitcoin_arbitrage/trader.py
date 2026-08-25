from __future__ import annotations

from typing import List, Optional

from bitcoin_arbitrage.monitor.config_values import cfg
from bitcoin_arbitrage.monitor.exchange import Exchange
from bitcoin_arbitrage.monitor.execution import ExecutionResult, execute_spread, trading_mode
from bitcoin_arbitrage.monitor.inventory import get_inventory
from bitcoin_arbitrage.monitor.log import setup_logger
from bitcoin_arbitrage.monitor.risk import get_risk
from bitcoin_arbitrage.monitor.spread_detection import Spread
from bitcoin_arbitrage.monitor.update import UpdateAction

logger = setup_logger('Trader')


class Trader(UpdateAction):
    """
    Inventory-style cross-exchange arb:
    buy the cheap ask and sell the rich bid at the same time.
    Paper mode is the default. Live mode requires LIVE_TRADING=1 and both venues
    to support live IOC orders.
    """

    def __init__(self, spread_threshold: Optional[int] = None) -> None:
        super().__init__(spread_threshold)

    def run(self, spreads: List[Spread], exchanges: List[Exchange], timestamp: float) -> None:
        if not cfg('TRADING_ENABLED', True):
            return

        risk = get_risk()
        allowed, reason = risk.can_trade()
        if not allowed:
            logger.debug('Trader idle: %s', reason)
            return

        candidates = [spread for spread in spreads if spread.is_tradeable()]
        if not candidates:
            return

        best = max(candidates, key=lambda item: item.expected_pnl)
        inventory = get_inventory()
        can, inv_reason = inventory.can_execute(
            best.exchange_buy, best.exchange_sell, best.executable_qty, best.buy_vwap
        )
        if not can:
            logger.info('Skip opportunity, inventory: %s', inv_reason)
            return

        logger.info(
            'Executing %s opportunity %s (confirmed=%s pnl=%.4f qty=%.6f)',
            trading_mode(),
            best.summary,
            best.confirmation_count,
            best.expected_pnl,
            best.executable_qty,
        )
        result = execute_spread(best)
        quote = best.exchange_buy.currency_pair.fiat_symbol
        risk.record_trade(result.net_pnl, quote, result.ok)
        _store_trade(best, result, timestamp)
        if not result.ok:
            logger.warning('Trade not filled: %s (%s)', result.status, result.notes)


def _store_trade(spread: Spread, result: ExecutionResult, timestamp: float) -> None:
    try:
        from bitcoin_arbitrage.extensions import db
        from bitcoin_arbitrage.models import Trade
        row = Trade(
            mode=result.mode,
            status=result.status,
            spread=int(result.gross_spread),
            net_pnl=result.net_pnl,
            amount=result.amount,
            buy_vwap=result.buy_vwap,
            sell_vwap=result.sell_vwap,
            buy_exchange_name=spread.exchange_buy.name,
            sell_exchange_name=spread.exchange_sell.name,
            currency_pair=spread.exchange_buy.currency_pair.value,
            notes=result.notes,
            buy_order_id=result.buy_order_id,
            sell_order_id=result.sell_order_id,
        )
        db.session.add(row)
        db.session.commit()
    except Exception:
        logger.exception('Could not persist trade at ts=%s', timestamp)
