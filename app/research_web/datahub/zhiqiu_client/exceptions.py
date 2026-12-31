"""Typed exception hierarchy for the Zhiqiu client and multi-account pool."""

from __future__ import annotations


class ZhiQiuError(Exception):
    """Base error with stable non-sensitive machine code."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "zhiqiu_error",
        status_code: int | None = None,
        retryable: bool = False,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.status_code = status_code
        self.retryable = retryable


class ZhiQiuAuthError(ZhiQiuError):
    """Login rejected due to invalid credentials or disabled account."""

    def __init__(
        self, message: str = "知丘账号认证失败", *, status_code: int | None = None
    ) -> None:
        super().__init__(
            message, code="vendor_auth_failed", status_code=status_code, retryable=False
        )


class ZhiQiuSessionExpiredError(ZhiQiuError):
    """Session cookie expired or account was kicked out by another login."""

    def __init__(
        self, message: str = "知丘会话已失效或被顶出", *, status_code: int | None = None
    ) -> None:
        super().__init__(message, code="session_expired", status_code=status_code, retryable=True)


class ZhiQiuRateLimitError(ZhiQiuError):
    """Server rate limit (429/403) or local account safety quota exceeded."""

    def __init__(
        self,
        message: str = "知丘请求受限，已触发冷却退避",
        *,
        status_code: int | None = None,
        retry_after_seconds: float | None = None,
    ) -> None:
        super().__init__(
            message, code="vendor_rate_limited", status_code=status_code, retryable=True
        )
        self.retry_after_seconds = retry_after_seconds


class ZhiQiuCaptchaError(ZhiQiuError):
    """Server requested CAPTCHA/human verification; never bypass, quarantine account."""

    def __init__(
        self, message: str = "触发知丘安全验证，已暂停该账号", *, status_code: int | None = None
    ) -> None:
        super().__init__(message, code="captcha_required", status_code=status_code, retryable=False)


class ZhiQiuNetworkError(ZhiQiuError):
    """Transient network timeout or connection error."""

    def __init__(
        self, message: str = "知丘网络请求异常", *, status_code: int | None = None
    ) -> None:
        super().__init__(
            message, code="vendor_unreachable", status_code=status_code, retryable=True
        )


class ZhiQiuSchemaError(ZhiQiuError):
    """Unexpected response structure from upstream endpoint."""

    def __init__(
        self, message: str = "知丘返回数据结构异常", *, status_code: int | None = None
    ) -> None:
        super().__init__(
            message, code="vendor_schema_invalid", status_code=status_code, retryable=False
        )


class ZhiQiuPdfError(ZhiQiuError):
    """PDF download failed, invalid header, or size limit exceeded."""

    def __init__(
        self,
        message: str = "知丘 PDF 下载或校验失败",
        *,
        code: str = "pdf_download_failed",
        status_code: int | None = None,
    ) -> None:
        super().__init__(message, code=code, status_code=status_code, retryable=False)


class ZhiQiuQuietHoursError(ZhiQiuError):
    """Blocked by human-habit schedule policy (nighttime quiet hours or off-work window)."""

    def __init__(
        self,
        message: str = "当前处于知丘夜间静默时段，仅在白天工作时间调用以模拟真实人工习惯",
        *,
        next_active_at: str | None = None,
        retry_after_seconds: float | None = None,
        period: str = "quiet_night",
    ) -> None:
        super().__init__(message, code="quiet_hours", status_code=None, retryable=True)
        self.next_active_at = next_active_at
        self.retry_after_seconds = retry_after_seconds
        self.period = period
