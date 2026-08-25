"""Safe access to optional settings so older settings.py files still load."""

from __future__ import annotations

from typing import Any


def cfg(name: str, default: Any) -> Any:
    from bitcoin_arbitrage.monitor import settings
    return getattr(settings, name, default)
