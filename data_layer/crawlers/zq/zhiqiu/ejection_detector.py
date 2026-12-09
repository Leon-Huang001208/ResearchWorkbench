"""Response classifier & session ejection detector grounded in kanzhiqiu.com frontend contracts."""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal

logger = logging.getLogger(__name__)

ResponseIssueKind = Literal[
    "ok",
    "session_expired",
    "rate_limited",
    "captcha_required",
    "business_error",
    "server_error",
]


@dataclass
class DetectionConfig:
    """Detection rules aligned with kanzhiqiu.com axios response interceptor."""

    check_responses: bool = True
    error_keywords: list[str] = field(
        default_factory=lambda: [
            "登录状态失效",
            "登录已失效",
            "登陆失效",
            "请重新登录",
            "请重新登陆",
            "token过期",
            "未授权",
            "401 Unauthorized",
            "login expired",
            "please login again",
        ]
    )
    captcha_keywords: list[str] = field(
        default_factory=lambda: [
            "请输入验证码",
            "图形验证码",
            "验证码错误",
            "安全验证",
            "行为验证",
            "j_captcha_response",
            "acw_sc__v2",
            "cdn_sec_tc",
            "aliyunwaf",
        ]
    )
    rate_limit_keywords: list[str] = field(
        default_factory=lambda: [
            "请求过于频繁",
            "访问过于频繁",
            "操作过于频繁",
            "请稍后再试",
            "too many requests",
            "rate limit",
        ]
    )
    max_consecutive_errors: int = 3
    check_status_code: bool = True
    unauthorized_codes: list[int] = field(default_factory=lambda: [401])
    rate_limit_codes: list[int] = field(default_factory=lambda: [403, 429])


class AccountEjectionDetector:
    """Classifies upstream HTTP/JSON responses and tracks consecutive session failures."""

    def __init__(self, config: DetectionConfig | None = None) -> None:
        self.config = config or DetectionConfig()
        self.consecutive_errors = 0
        self._custom_checkers: list[Callable[[str, int | None, Exception | None], bool]] = []

    def add_checker(self, checker: Callable[[str, int | None, Exception | None], bool]) -> None:
        self._custom_checkers.append(checker)

    def reset(self) -> None:
        self.consecutive_errors = 0

    def classify_response(
        self,
        *,
        status_code: int | None = None,
        response_text: str = "",
        payload: dict[str, Any] | None = None,
        final_url: str = "",
        location_header: str = "",
        expect_json: bool = False,
    ) -> ResponseIssueKind:
        """Classify a single HTTP response immediately without waiting for multiple retries."""
        # 1. Explicit redirect to login page
        redirect_target = (location_header or final_url or "").lower()
        if status_code in (301, 302, 303, 307, 308) and any(
            marker in redirect_target for marker in ("login", "signon", "auth")
        ):
            return "session_expired"
        if final_url and any(
            marker in final_url.lower() for marker in ("/user/login", "/login?", "#/login")
        ):
            return "session_expired"

        # 2. HTTP status code signals
        if status_code in self.config.unauthorized_codes:
            return "session_expired"
        if status_code in self.config.rate_limit_codes:
            return "rate_limited"
        if status_code is not None and status_code >= 500:
            return "server_error"

        # 2b. Silent empty 200 JSON response (observed on kanzhiqiu WAF/UA rejection or expired session)
        if expect_json and status_code == 200 and payload is None and not response_text.strip():
            return "session_expired"

        # 3. Official kanzhiqiu.com JSON interceptor contract:
        #    check_session_status <= 0 -> session expired/kicked out
        #    status <= 0 and status != -60 -> upstream error
        if isinstance(payload, dict):
            css = payload.get("check_session_status")
            if isinstance(css, (int, float)) and not isinstance(css, bool) and css <= 0:
                return "session_expired"
            message = str(payload.get("message") or payload.get("msg") or "")
            if message:
                if self._contains_any(message, self.config.captcha_keywords):
                    return "captcha_required"
                if self._contains_any(message, self.config.rate_limit_keywords):
                    return "rate_limited"
                if self._contains_any(message, self.config.error_keywords):
                    return "session_expired"
            biz_status = payload.get("status")
            if (
                isinstance(biz_status, (int, float))
                and not isinstance(biz_status, bool)
                and biz_status <= 0
                and biz_status != -60
            ):
                return "business_error"

        # 4. Raw body inspection (for HTML login/captcha/WAF challenge/rate-limit pages)
        if self.config.check_responses and response_text:
            sample = response_text[:8000]
            lowered_sample = sample.lower()
            if self._contains_any(sample, self.config.captcha_keywords) and (
                "<html" in lowered_sample
                or "<script" in lowered_sample
                or "captcha" in lowered_sample
                or "acw_sc__v2" in lowered_sample
            ):
                return "captcha_required"
            if self._contains_any(sample, self.config.rate_limit_keywords):
                return "rate_limited"
            if self._contains_any(sample, self.config.error_keywords):
                return "session_expired"

        return "ok"

    def check_response(
        self,
        response_text: str = "",
        status_code: int | None = None,
        exception: Exception | None = None,
    ) -> bool:
        """Backward-compatible threshold check; returns True when account is considered ejected."""
        if exception and self._check_exception(exception):
            self.consecutive_errors += 1
            return self._check_threshold()

        kind = self.classify_response(status_code=status_code, response_text=response_text)
        if kind in {"session_expired", "rate_limited", "captcha_required"}:
            self.consecutive_errors += 1
            return self._check_threshold()

        for checker in self._custom_checkers:
            try:
                if checker(response_text, status_code, exception):
                    self.consecutive_errors += 1
                    return self._check_threshold()
            except Exception as exc:  # noqa: BLE001 - isolate user-provided custom checker.
                logger.error("自定义检查器出错: %s", exc)

        self.consecutive_errors = 0
        return False

    @staticmethod
    def _contains_any(text: str, keywords: list[str]) -> bool:
        lowered = text.lower()
        return any(kw.lower() in lowered for kw in keywords)

    def _check_response_text(self, text: str) -> bool:
        return self._contains_any(text, self.config.error_keywords)

    def _check_exception(self, exception: Exception) -> bool:
        return self._contains_any(str(exception), self.config.error_keywords)

    def _check_threshold(self) -> bool:
        if self.consecutive_errors >= self.config.max_consecutive_errors:
            logger.error(
                "连续错误达到阈值 (%d/%d)，判定账号会话已失效或被顶出",
                self.consecutive_errors,
                self.config.max_consecutive_errors,
            )
            return True
        logger.warning(
            "连续错误计数: %d/%d",
            self.consecutive_errors,
            self.config.max_consecutive_errors,
        )
        return False

    def should_try_recovery(self) -> bool:
        return 0 < self.consecutive_errors < self.config.max_consecutive_errors
