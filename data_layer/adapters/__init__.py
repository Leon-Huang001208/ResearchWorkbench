"""数据适配器的惰性公开入口。"""

from __future__ import annotations

import logging
from importlib import import_module
from typing import Any

log = logging.getLogger(__name__)

_ADAPTER_MODULES = {
    "BaseDataAdapter": "data_layer.adapters.base",
    "WindAdapter": "data_layer.adapters.wind.wind_adapter",
}

__all__ = [
    "BaseDataAdapter",
    "WindAdapter",
]


def __getattr__(name: str) -> Any:
    """只在调用方请求具体适配器时装载其依赖。"""
    module_name = _ADAPTER_MODULES.get(name)
    if module_name is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    try:
        value = getattr(import_module(module_name), name)
    except Exception:
        log.exception("data_adapter_lazy_import_failed", extra={"adapter": name})
        raise
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
