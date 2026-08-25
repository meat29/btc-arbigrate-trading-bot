from __future__ import annotations

import os
import time
from dataclasses import dataclass, field
from pathlib import Path

from bitcoin_arbitrage.monitor.config_values import cfg
from bitcoin_arbitrage.monitor.log import setup_logger

logger = setup_logger('Risk')


def _env_flag(name: str, default: bool = False) -> bool:
    value = os.environ.get(name)
    if value is None:
        return default
    return value.lower() in ('1', 'true', 'yes', 'on')


@dataclass
class RiskState:
    halted: bool = False
    halt_reason: str = ''
    trades_today: int = 0
    losses_streak: int = 0
    last_trade_ts: float = 0.0
    day_key: str = ''
    realized_pnl_today: dict[str, float] = field(default_factory=dict)


class RiskManager:
    def __init__(self) -> None:
        self.state = RiskState()

    def _roll_day(self) -> None:
        today = time.strftime('%Y-%m-%d')
        if self.state.day_key != today:
            self.state.day_key = today
            self.state.trades_today = 0
            self.state.realized_pnl_today = {}

    def halt(self, reason: str) -> None:
        self.state.halted = True
        self.state.halt_reason = reason
        logger.error('Trading halted: %s', reason)

    def resume(self) -> None:
        self.state.halted = False
        self.state.halt_reason = ''

    def _kill_switch_active(self) -> bool:
        if _env_flag('HALT_TRADING', False) or cfg('HALT_TRADING', False):
            return True
        halt_file = Path(cfg('HALT_TRADING_FILE', 'HALT_TRADING'))
        return halt_file.exists()

    def can_trade(self) -> tuple[bool, str]:
        self._roll_day()
        if self._kill_switch_active():
            return False, 'Kill switch is active (HALT_TRADING)'
        if self.state.halted:
            return False, f'Halted: {self.state.halt_reason}'
        if not cfg('TRADING_ENABLED', True):
            return False, 'TRADING_ENABLED is false'
        max_trades = int(cfg('MAX_TRADES_PER_DAY', 20))
        if self.state.trades_today >= max_trades:
            return False, f'Daily trade cap reached ({max_trades})'
        cooldown = float(cfg('TRADE_COOLDOWN_SECONDS', 60))
        if self.state.last_trade_ts and (time.time() - self.state.last_trade_ts) < cooldown:
            return False, 'Cooldown active'
        max_loss_streak = int(cfg('MAX_CONSECUTIVE_LOSSES', 3))
        if self.state.losses_streak >= max_loss_streak:
            self.halt(f'{max_loss_streak} consecutive losing trades')
            return False, self.state.halt_reason
        max_daily_loss = float(cfg('MAX_DAILY_LOSS', 0.0))
        if max_daily_loss > 0:
            for pnl in self.state.realized_pnl_today.values():
                if pnl <= -abs(max_daily_loss):
                    self.halt(f'Daily loss limit hit ({pnl:.2f})')
                    return False, self.state.halt_reason
        return True, 'ok'

    def record_trade(self, net_pnl: float, quote_symbol: str, ok: bool) -> None:
        self._roll_day()
        self.state.trades_today += 1
        self.state.last_trade_ts = time.time()
        self.state.realized_pnl_today[quote_symbol] = (
            self.state.realized_pnl_today.get(quote_symbol, 0.0) + net_pnl
        )
        if not ok or net_pnl < 0:
            self.state.losses_streak += 1
        else:
            self.state.losses_streak = 0

    def summary(self) -> dict:
        self._roll_day()
        return {
            'halted': self.state.halted or self._kill_switch_active(),
            'halt_reason': self.state.halt_reason,
            'trades_today': self.state.trades_today,
            'losses_streak': self.state.losses_streak,
            'realized_pnl_today': dict(self.state.realized_pnl_today),
            'cooldown_seconds': cfg('TRADE_COOLDOWN_SECONDS', 60),
        }


_RISK: RiskManager | None = None


def get_risk() -> RiskManager:
    global _RISK
    if _RISK is None:
        _RISK = RiskManager()
    return _RISK


def reset_risk() -> RiskManager:
    global _RISK
    _RISK = RiskManager()
    return _RISK
