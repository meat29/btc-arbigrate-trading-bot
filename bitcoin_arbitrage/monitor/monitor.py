import asyncio
import itertools
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from typing import List, Tuple
import time

from bitcoin_arbitrage.monitor import settings
from bitcoin_arbitrage.monitor.config_values import cfg
from bitcoin_arbitrage.monitor.exchange import Exchange
from bitcoin_arbitrage.monitor.log import setup_logger
from bitcoin_arbitrage.monitor.spread_detection import (
    Spread,
    SpreadMissingPriceError,
    SpreadDifferentCurrenciesError,
    SpreadConfirmationTracker,
)

logger = setup_logger('Monitor')


class Monitor:
    def __init__(self) -> None:
        self._last_spreads: List[Spread] = []
        self._consecutive_all_exchange_failures = 0
        self._confirmation = SpreadConfirmationTracker()
        self._actions = list(settings.UPDATE_ACTIONS)
        if cfg('TRADING_ENABLED', True) and not any(type(action).__name__ == 'Trader' for action in self._actions):
            from bitcoin_arbitrage.trader import Trader
            self._actions.append(Trader())

    async def update(self) -> None:
        while True:
            cycle_started = time.monotonic()
            logger.debug('Update...')

            successful_exchange_updates, failed_exchange_updates = self._refresh_all_exchanges()

            if failed_exchange_updates > 0 and successful_exchange_updates == 0:
                self._consecutive_all_exchange_failures += 1
            else:
                self._consecutive_all_exchange_failures = 0

            spreads = self._calculate_spreads()
            self._confirmation.apply(spreads)
            timestamp = datetime.now().timestamp()

            skipped_actions = False
            if self._consecutive_all_exchange_failures >= 3:
                skipped_actions = True
                logger.warning(
                    'Skipping update actions because all exchanges failed for %s consecutive cycles.',
                    self._consecutive_all_exchange_failures,
                )
            else:
                for action in self._actions:
                    try:
                        action.run(spreads, settings.EXCHANGES, timestamp)
                    except Exception:
                        logger.exception(f'Update action {action.__class__.__name__} failed.')

            tradeable = sum(1 for spread in spreads if spread.is_tradeable())
            best = max(spreads, key=lambda item: item.expected_pnl, default=None)
            cycle_duration_ms = int((time.monotonic() - cycle_started) * 1000)
            logger.info(
                'cycle_stats exchanges_ok=%s exchanges_failed=%s spreads=%s tradeable=%s '
                'best_pnl=%s actions_skipped=%s duration_ms=%s',
                successful_exchange_updates,
                failed_exchange_updates,
                len(spreads),
                tradeable,
                f'{best.expected_pnl:.4f}' if best else 'n/a',
                skipped_actions,
                cycle_duration_ms,
            )

            await asyncio.sleep(settings.UPDATE_INTERVAL)

    def _refresh_all_exchanges(self) -> tuple[int, int]:
        successful = 0
        failed = 0
        exchanges = list(settings.EXCHANGES)
        workers = min(8, max(1, len(exchanges)))

        def _refresh(exchange: Exchange) -> bool:
            try:
                return bool(exchange.refresh_market_data())
            except Exception:
                logger.exception(f'Exchange update failed for {exchange}.')
                return False

        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {pool.submit(_refresh, exchange): exchange for exchange in exchanges}
            for future in as_completed(futures):
                if future.result():
                    successful += 1
                else:
                    failed += 1
        return successful, failed

    def _calculate_spreads(self) -> List[Spread]:
        combinations: List[Tuple[Exchange, Exchange]] = list(itertools.combinations(settings.EXCHANGES, 2))
        spreads: List[Spread] = []
        for pair in combinations:
            try:
                spread = Spread(exchange_one=pair[0], exchange_two=pair[1])
                if spread.spread > 0 or spread.expected_pnl > 0:
                    spreads.append(spread)
            except (SpreadMissingPriceError, SpreadDifferentCurrenciesError):
                continue
        min_store = float(cfg('MINIMUM_SPREAD_TO_STORE', 0))
        return [spread for spread in spreads if spread.spread > min_store or spread.expected_pnl > 0]
