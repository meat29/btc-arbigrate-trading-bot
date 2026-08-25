from __future__ import annotations

from bitcoin_arbitrage.monitor.config_values import cfg


# Approximate public taker fees (bps) for low-volume accounts.
# Override with EXCHANGE_TAKER_FEE_BPS in settings.py.
DEFAULT_TAKER_FEE_BPS_BY_EXCHANGE = {
    'Gdax': 50.0,          # Coinbase Exchange retail-ish
    'Bitstamp': 40.0,
    'Bitfinex': 20.0,
    'CcxtExchange': 25.0,
}


def _bps_to_fraction(bps: float) -> float:
    return float(bps) / 10_000.0


def taker_fee_bps(exchange) -> float:
    overrides = cfg('EXCHANGE_TAKER_FEE_BPS', {}) or {}
    name = getattr(exchange, 'name', exchange.__class__.__name__)
    if name in overrides:
        return float(overrides[name])
    class_name = exchange.__class__.__name__
    if class_name in overrides:
        return float(overrides[class_name])
    if hasattr(exchange, 'taker_fee_bps') and exchange.taker_fee_bps is not None:
        return float(exchange.taker_fee_bps)
    if class_name in DEFAULT_TAKER_FEE_BPS_BY_EXCHANGE:
        return DEFAULT_TAKER_FEE_BPS_BY_EXCHANGE[class_name]
    if name.startswith('ccxt:'):
        return float(overrides.get(name, DEFAULT_TAKER_FEE_BPS_BY_EXCHANGE['CcxtExchange']))
    return float(cfg('DEFAULT_TAKER_FEE_BPS', 25.0))


def extra_slippage_bps() -> float:
    # Extra conservatism on top of order-book VWAP (latency / queue risk).
    return float(cfg('DEFAULT_SLIPPAGE_BPS', 5.0))


def effective_buy_price(ask: float, exchange) -> float:
    fee = _bps_to_fraction(taker_fee_bps(exchange))
    slip = _bps_to_fraction(extra_slippage_bps())
    return ask * (1.0 + fee + slip)


def effective_sell_price(bid: float, exchange) -> float:
    fee = _bps_to_fraction(taker_fee_bps(exchange))
    slip = _bps_to_fraction(extra_slippage_bps())
    return bid * (1.0 - fee - slip)


def fee_cost(notional: float, exchange) -> float:
    return abs(notional) * _bps_to_fraction(taker_fee_bps(exchange))
