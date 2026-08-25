"""
Load `settings.py` when present, otherwise fall back to `settings_sample.py`.
Settings are imported lazily so submodule imports (currency, log, ...) stay cheap.
"""

from __future__ import annotations

import sys
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

_SETTINGS_NAME = 'bitcoin_arbitrage.monitor.settings'
_settings = None


def _load_settings():
    global _settings
    if _settings is not None:
        return _settings
    if _SETTINGS_NAME in sys.modules:
        _settings = sys.modules[_SETTINGS_NAME]
        return _settings
    package_dir = Path(__file__).parent
    custom = package_dir / 'settings.py'
    sample = package_dir / 'settings_sample.py'
    path = custom if custom.exists() else sample
    spec = spec_from_file_location(_SETTINGS_NAME, path)
    if spec is None or spec.loader is None:
        raise ImportError(f'Cannot load settings from {path}')
    module = module_from_spec(spec)
    sys.modules[_SETTINGS_NAME] = module
    spec.loader.exec_module(module)
    _settings = module
    return module


def __getattr__(name: str):
    if name == 'settings':
        return _load_settings()
    raise AttributeError(f'module {__name__!r} has no attribute {name!r}')
