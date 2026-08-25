from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class BookLevel:
    price: float
    amount: float


@dataclass
class OrderBook:
    """Best bid/ask first. Amounts are in base currency (BTC, ETH, ...)."""
    bids: list[BookLevel] = field(default_factory=list)
    asks: list[BookLevel] = field(default_factory=list)

    @property
    def best_bid(self) -> float | None:
        return self.bids[0].price if self.bids else None

    @property
    def best_ask(self) -> float | None:
        return self.asks[0].price if self.asks else None

    def depth_bids(self) -> float:
        return sum(level.amount for level in self.bids)

    def depth_asks(self) -> float:
        return sum(level.amount for level in self.asks)

    def walk_asks(self, qty: float) -> tuple[float, float]:
        """Buy `qty` base units from the ask side. Returns (vwap, filled)."""
        return _walk(self.asks, qty)

    def walk_bids(self, qty: float) -> tuple[float, float]:
        """Sell `qty` base units into the bid side. Returns (vwap, filled)."""
        return _walk(self.bids, qty)


def _walk(levels: list[BookLevel], qty: float) -> tuple[float, float]:
    if qty <= 0 or not levels:
        return 0.0, 0.0
    remaining = qty
    notional = 0.0
    filled = 0.0
    for level in levels:
        if level.price <= 0 or level.amount <= 0:
            continue
        take = min(remaining, level.amount)
        notional += take * level.price
        filled += take
        remaining -= take
        if remaining <= 1e-12:
            break
    if filled <= 0:
        return 0.0, 0.0
    return notional / filled, filled


def normalize_levels(raw_levels: object, reverse: bool) -> list[BookLevel]:
    """
    Accept typical exchange payloads: [[price, amount], ...] or
    [[price, amount, extra], ...].
    `reverse=True` sorts high-to-low (bids), False sorts low-to-high (asks).
    """
    if not isinstance(raw_levels, list):
        return []
    parsed: list[BookLevel] = []
    for item in raw_levels:
        try:
            if isinstance(item, (list, tuple)) and len(item) >= 2:
                price = float(item[0])
                amount = float(item[1])
            elif isinstance(item, dict):
                price = float(item.get('price') or item.get('px'))
                amount = float(item.get('amount') or item.get('size') or item.get('qty'))
            else:
                continue
        except (TypeError, ValueError):
            continue
        if price > 0 and amount > 0:
            parsed.append(BookLevel(price=price, amount=amount))
    parsed.sort(key=lambda level: level.price, reverse=reverse)
    return parsed


def book_from_ticker(ask: float | None, bid: float | None, amount: float) -> OrderBook:
    asks = [BookLevel(price=float(ask), amount=amount)] if ask and ask > 0 else []
    bids = [BookLevel(price=float(bid), amount=amount)] if bid and bid > 0 else []
    return OrderBook(bids=bids, asks=asks)
