"""Wind 数据适配器 —— 通过 Excel Wind 插件获取数据"""

from .base import BaseDataAdapter
from .client import WindExcelClient
from .exceptions import (
    WindCleanupError,
    WindError,
    WindFormulaError,
    WindNotConnectedError,
    WindSessionExpiredError,
    WindTimeoutError,
)
from .wind_adapter import WindAdapter

__all__ = [
    "BaseDataAdapter",
    "WindAdapter",
    "WindCleanupError",
    "WindError",
    "WindExcelClient",
    "WindFormulaError",
    "WindNotConnectedError",
    "WindSessionExpiredError",
    "WindTimeoutError",
]
