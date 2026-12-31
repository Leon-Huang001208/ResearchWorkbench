"""iFinD HTTP client and exceptions owned directly by Research Web DataHub."""

from __future__ import annotations

from .exceptions import (
    IFinDAuthError,
    IFinDDatasourceError,
    IFinDError,
    IFinDPermissionError,
    IFinDQuotaExceededError,
    IFinDRateLimitError,
    IFinDSDKNotAvailableError,
)
from .http_client import IFinDHTTPClient, validate_ifind_http_base_url

__all__ = [
    "IFinDAuthError",
    "IFinDDatasourceError",
    "IFinDError",
    "IFinDHTTPClient",
    "IFinDPermissionError",
    "IFinDQuotaExceededError",
    "IFinDRateLimitError",
    "IFinDSDKNotAvailableError",
    "validate_ifind_http_base_url",
]
