"""iFinD 数据源自定义异常。"""

from __future__ import annotations

from core.observability import get_logger

logger = get_logger(__name__)


class IFinDError(Exception):
    """iFinD 数据源基础异常。"""


class IFinDAuthError(IFinDError):
    """iFinD 认证失败异常。"""


class IFinDQuotaExceededError(IFinDError):
    """iFinD 配额超限异常。"""


class IFinDDatasourceError(IFinDError):
    """iFinD 数据源错误异常。"""


class IFinDSDKNotAvailableError(IFinDError):
    """iFinD Python SDK 不可用异常。"""


class IFinDRateLimitError(IFinDError):
    """iFinD 限流异常。"""


class IFinDPermissionError(IFinDError):
    """iFinD 账号无权访问所请求的数据能力。"""
