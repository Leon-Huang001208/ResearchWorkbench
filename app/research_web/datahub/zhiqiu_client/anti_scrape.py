"""Per-account traffic governance, session-sticky browser profiles, and respectful pacing.

Key improvements over legacy anti_scrape:
- Session-sticky, internally consistent browser profiles (never contradicts UA vs Sec-CH-UA vs OS,
  and never mutates browser/OS mid-session).
- True per-account sliding-window budgets (minute / hour / day) + non-clamped exponential backoff.
- Zero cross-account state pollution: each client owns its own AntiScrapeManager instance by default.
"""

from __future__ import annotations

import hashlib
import logging
import os
import random
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, ClassVar
from zoneinfo import ZoneInfo

from .exceptions import ZhiQiuQuietHoursError

SHANGHAI_TZ = ZoneInfo("Asia/Shanghai")


@dataclass(frozen=True)
class BrowserProfile:
    """Internally consistent desktop browser identity bound to one session."""

    name: str
    user_agent: str
    accept_language: str
    sec_ch_ua: str | None = None
    sec_ch_ua_mobile: str | None = None
    sec_ch_ua_platform: str | None = None

    def base_headers(self) -> dict[str, str]:
        headers = {
            "User-Agent": self.user_agent,
            "Accept-Language": self.accept_language,
        }
        if self.sec_ch_ua:
            headers["Sec-CH-UA"] = self.sec_ch_ua
            headers["Sec-CH-UA-Mobile"] = self.sec_ch_ua_mobile or "?0"
            if self.sec_ch_ua_platform:
                headers["Sec-CH-UA-Platform"] = self.sec_ch_ua_platform
        return headers


CONSISTENT_PROFILES: tuple[BrowserProfile, ...] = (
    BrowserProfile(
        name="chrome-133-mac",
        user_agent=(
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/133.0.0.0 Safari/537.36"
        ),
        accept_language="zh-CN,zh;q=0.9,en;q=0.8",
        sec_ch_ua='"Not(A:Brand";v="99", "Google Chrome";v="133", "Chromium";v="133"',
        sec_ch_ua_mobile="?0",
        sec_ch_ua_platform='"macOS"',
    ),
    BrowserProfile(
        name="chrome-132-win",
        user_agent=(
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/132.0.0.0 Safari/537.36"
        ),
        accept_language="zh-CN,zh;q=0.9,en;q=0.8",
        sec_ch_ua='"Not A(Brand";v="8", "Chromium";v="132", "Google Chrome";v="132"',
        sec_ch_ua_mobile="?0",
        sec_ch_ua_platform='"Windows"',
    ),
    BrowserProfile(
        name="chrome-131-mac",
        user_agent=(
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
        ),
        accept_language="zh-CN,zh;q=0.9,en;q=0.8",
        sec_ch_ua='"Google Chrome";v="131", "Chromium";v="131", "Not_A Brand";v="24"',
        sec_ch_ua_mobile="?0",
        sec_ch_ua_platform='"macOS"',
    ),
    BrowserProfile(
        name="chrome-130-win",
        user_agent=(
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36"
        ),
        accept_language="zh-CN,zh;q=0.9,en;q=0.8",
        sec_ch_ua='"Google Chrome";v="130", "Chromium";v="130", "Not?A_Brand";v="99"',
        sec_ch_ua_mobile="?0",
        sec_ch_ua_platform='"Windows"',
    ),
    BrowserProfile(
        name="edge-132-win",
        user_agent=(
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/132.0.0.0 Safari/537.36 Edg/132.0.0.0"
        ),
        accept_language="zh-CN,zh;q=0.9,en;q=0.8,en-GB;q=0.7",
        sec_ch_ua='"Not A(Brand";v="8", "Chromium";v="132", "Microsoft Edge";v="132"',
        sec_ch_ua_mobile="?0",
        sec_ch_ua_platform='"Windows"',
    ),
    BrowserProfile(
        name="edge-131-mac",
        user_agent=(
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36 Edg/131.0.0.0"
        ),
        accept_language="zh-CN,zh;q=0.9,en;q=0.8",
        sec_ch_ua='"Microsoft Edge";v="131", "Chromium";v="131", "Not_A Brand";v="24"',
        sec_ch_ua_mobile="?0",
        sec_ch_ua_platform='"macOS"',
    ),
    BrowserProfile(
        name="edge-130-win",
        user_agent=(
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36 Edg/130.0.0.0"
        ),
        accept_language="zh-CN,zh;q=0.9,en;q=0.8",
        sec_ch_ua='"Chromium";v="130", "Microsoft Edge";v="130", "Not?A_Brand";v="99"',
        sec_ch_ua_mobile="?0",
        sec_ch_ua_platform='"Windows"',
    ),
    BrowserProfile(
        name="firefox-133-mac",
        user_agent=(
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10.15; rv:133.0) "
            "Gecko/20100101 Firefox/133.0"
        ),
        accept_language="zh-CN,zh;q=0.8,zh-TW;q=0.7,en-US;q=0.5,en;q=0.3",
        sec_ch_ua=None,
    ),
    BrowserProfile(
        name="firefox-132-win",
        user_agent=(
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:132.0) " "Gecko/20100101 Firefox/132.0"
        ),
        accept_language="zh-CN,zh;q=0.8,zh-TW;q=0.7,en-US;q=0.5,en;q=0.3",
        sec_ch_ua=None,
    ),
    BrowserProfile(
        name="firefox-131-mac",
        user_agent=(
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10.15; rv:131.0) "
            "Gecko/20100101 Firefox/131.0"
        ),
        accept_language="zh-CN,zh;q=0.8,zh-TW;q=0.7,en-US;q=0.5,en;q=0.3",
        sec_ch_ua=None,
    ),
    BrowserProfile(
        name="safari-18-mac",
        user_agent=(
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
            "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.1 Safari/605.1.15"
        ),
        accept_language="zh-CN,zh-Hans;q=0.9",
        sec_ch_ua=None,
    ),
    BrowserProfile(
        name="chrome-129-win",
        user_agent=(
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/129.0.0.0 Safari/537.36"
        ),
        accept_language="zh-CN,zh;q=0.9",
        sec_ch_ua='"Google Chrome";v="129", "Chromium";v="129", "Not=A?Brand";v="24"',
        sec_ch_ua_mobile="?0",
        sec_ch_ua_platform='"Windows"',
    ),
)


@dataclass
class HumanSchedulePolicy:
    """Human-like circadian work schedule (Asia/Shanghai) — strictly avoids nighttime scraping.

    Default schedule mimics institutional research analysts in China:
    - Active daytime window: 07:30 – 22:30 (Asia/Shanghai)
    - Quiet nighttime hours: 22:30 – 07:30 -> blocked by default (`ZhiQiuQuietHoursError`)
    - Intraday rhythm:
      * Morning session (07:30–11:30): 1.0x pacing, 100% hourly quota
      * Lunch break     (11:30–13:00): 1.8x pacing, 60% hourly quota
      * Afternoon       (13:00–18:30): 1.0x pacing, 100% hourly quota
      * Evening light   (18:30–22:30): 2.0x pacing, 50% hourly quota
      * Weekend (if enabled):          2.2x pacing, 45% hourly quota
    - Per-account deterministic shift stagger (±25 min inside daytime window) avoids robotic synchronized starts.
    """

    enforce_active_hours: bool = True
    timezone_name: str = "Asia/Shanghai"
    active_start_hour: int = 7
    active_start_minute: int = 30
    active_end_hour: int = 22
    active_end_minute: int = 30
    weekend_enabled: bool = True
    stagger_minutes: int = 25
    lunch_delay_multiplier: float = 1.8
    evening_delay_multiplier: float = 2.0
    weekend_delay_multiplier: float = 2.2
    lunch_quota_scale: float = 0.6
    evening_quota_scale: float = 0.5
    weekend_quota_scale: float = 0.45

    def _tz(self) -> ZoneInfo:
        try:
            return ZoneInfo(self.timezone_name)
        except Exception:  # noqa: BLE001
            return SHANGHAI_TZ

    def _stagger_offsets(self, seed_key: str | None) -> tuple[int, int]:
        if not seed_key or self.stagger_minutes <= 0:
            return 0, 0
        digest = hashlib.sha256(f"shift:{seed_key}".encode()).digest()
        start_off = digest[0] % (self.stagger_minutes + 1)
        end_off = digest[1] % (self.stagger_minutes + 1)
        return start_off, end_off

    def _next_active_datetime(self, local_now: datetime) -> datetime:
        start_today = local_now.replace(
            hour=self.active_start_hour,
            minute=self.active_start_minute,
            second=0,
            microsecond=0,
        )
        candidate = start_today if local_now < start_today else start_today + timedelta(days=1)
        if not self.weekend_enabled:
            while candidate.weekday() >= 5:
                candidate += timedelta(days=1)
        return candidate

    def evaluate(
        self,
        now: datetime | None = None,
        *,
        seed_key: str | None = None,
        allow_outside_hours: bool = False,
    ) -> dict[str, Any]:
        tz = self._tz()
        local_now = now.astimezone(tz) if now is not None else datetime.now(tz)
        env_override = os.getenv("ZHIQIU_ALLOW_NIGHT_ACCESS", "").strip().lower() in {
            "1",
            "true",
            "yes",
        }
        enforced = self.enforce_active_hours and not allow_outside_hours and not env_override

        minutes_now = local_now.hour * 60 + local_now.minute
        start_min = self.active_start_hour * 60 + self.active_start_minute
        end_min = self.active_end_hour * 60 + self.active_end_minute
        is_weekend = local_now.weekday() >= 5

        in_daytime = start_min <= minutes_now < end_min
        weekend_blocked = is_weekend and not self.weekend_enabled
        global_active = in_daytime and not weekend_blocked

        start_off, end_off = self._stagger_offsets(seed_key)
        personal_start = start_min + start_off
        personal_end = max(personal_start + 30, end_min - end_off)
        personal_active = global_active and (personal_start <= minutes_now < personal_end)

        if not in_daytime:
            period = "quiet_night"
            delay_mult = 2.5
            quota_scale = 0.25
        elif weekend_blocked:
            period = "quiet_weekend"
            delay_mult = 2.5
            quota_scale = 0.25
        elif minutes_now < 11 * 60 + 30:
            period = "morning_session"
            delay_mult = 1.0
            quota_scale = 1.0
        elif minutes_now < 13 * 60:
            period = "lunch_break"
            delay_mult = self.lunch_delay_multiplier
            quota_scale = self.lunch_quota_scale
        elif minutes_now < 18 * 60 + 30:
            period = "afternoon_session"
            delay_mult = 1.0
            quota_scale = 1.0
        else:
            period = "evening_light"
            delay_mult = self.evening_delay_multiplier
            quota_scale = self.evening_quota_scale

        if global_active and is_weekend:
            period = "weekend_light"
            delay_mult = max(delay_mult, self.weekend_delay_multiplier)
            quota_scale = min(quota_scale, self.weekend_quota_scale)

        next_active_at: str | None = None
        retry_after_s: float | None = None
        if not global_active:
            nxt = self._next_active_datetime(local_now)
            next_active_at = nxt.isoformat()
            retry_after_s = round(max(1.0, (nxt - local_now).total_seconds()), 1)

        return {
            "active": True if not enforced else global_active,
            "in_active_window": global_active,
            "enforced": enforced,
            "personal_shift_active": personal_active,
            "period": period,
            "is_weekend": is_weekend,
            "local_time": local_now.isoformat(),
            "active_window": (
                f"{self.active_start_hour:02d}:{self.active_start_minute:02d}"
                f"-{self.active_end_hour:02d}:{self.active_end_minute:02d} {self.timezone_name}"
            ),
            "personal_shift": (
                f"{personal_start // 60:02d}:{personal_start % 60:02d}"
                f"-{personal_end // 60:02d}:{personal_end % 60:02d}"
            ),
            "delay_multiplier": round(delay_mult, 2),
            "quota_scale": round(quota_scale, 2),
            "next_active_at": next_active_at,
            "retry_after_seconds": retry_after_s,
        }

    def assert_active(
        self,
        now: datetime | None = None,
        *,
        seed_key: str | None = None,
        allow_outside_hours: bool = False,
    ) -> dict[str, Any]:
        info = self.evaluate(now, seed_key=seed_key, allow_outside_hours=allow_outside_hours)
        if not info["active"]:
            raise ZhiQiuQuietHoursError(
                f"当前处于知丘非工作静默时段（{info['period']}，允许窗口 {info['active_window']}），"
                f"下次恢复时间：{info['next_active_at']}",
                next_active_at=info["next_active_at"],
                retry_after_seconds=info["retry_after_seconds"],
                period=info["period"],
            )
        return info


@dataclass
class AntiScrapeConfig:
    """Per-account pacing, backoff, human circadian rhythm, and safety quota settings."""

    # Session-sticky browser profile (replaces per-request inconsistent UA switching)
    enable_ua_rotation: bool = True
    enable_referer_rotation: bool = True
    enable_header_randomization: bool = True
    # Polite normal request spacing (seconds)
    base_delay: float = 0.9
    jitter_range: float = 0.4
    min_delay: float = 0.4
    max_delay: float = 2.5
    # Exponential backoff on upstream failures (NEVER clamped down to max_delay!)
    backoff_base: float = 2.0
    backoff_max: float = 60.0
    # Per-account sliding-window safety quotas
    enable_rate_limit: bool = True
    max_requests_per_minute: int = 18
    max_requests_per_hour: int = 240
    max_requests_per_day: int = 1200
    # Human-like reading burst + soft micro-break after N consecutive hits on one account
    enable_reading_pauses: bool = True
    burst_min_requests: int = 6
    burst_max_requests: int = 12
    reading_pause_min_seconds: float = 18.0
    reading_pause_max_seconds: float = 42.0
    # Daytime working-hours & circadian schedule policy (strictly avoids nighttime usage)
    schedule: HumanSchedulePolicy = field(default_factory=HumanSchedulePolicy)


class RequestTiming:
    """Thread-safe sliding window request counter (minute / hour / day)."""

    def __init__(self, *, clock=time.time) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self.requests_minute: deque[float] = deque()
        self.requests_hour: deque[float] = deque()
        self.requests_day: deque[float] = deque()
        self.last_request_time: float = 0.0

    def record_request(self) -> None:
        now = self._clock()
        with self._lock:
            self.last_request_time = now
            self.requests_minute.append(now)
            self.requests_hour.append(now)
            self.requests_day.append(now)
            self._cleanup_locked(now)

    def _cleanup_locked(self, now: float) -> None:
        while self.requests_minute and now - self.requests_minute[0] >= 60.0:
            self.requests_minute.popleft()
        while self.requests_hour and now - self.requests_hour[0] >= 3600.0:
            self.requests_hour.popleft()
        while self.requests_day and now - self.requests_day[0] >= 86400.0:
            self.requests_day.popleft()

    def get_minute_count(self) -> int:
        with self._lock:
            self._cleanup_locked(self._clock())
            return len(self.requests_minute)

    def get_hour_count(self) -> int:
        with self._lock:
            self._cleanup_locked(self._clock())
            return len(self.requests_hour)

    def get_day_count(self) -> int:
        with self._lock:
            self._cleanup_locked(self._clock())
            return len(self.requests_day)

    def time_since_last_request(self) -> float:
        with self._lock:
            if self.last_request_time == 0.0:
                return float("inf")
            return max(0.0, self._clock() - self.last_request_time)

    def next_window_wait(
        self,
        *,
        max_per_minute: int,
        max_per_hour: int,
        max_per_day: int,
    ) -> float:
        """Return seconds until a new request fits all sliding-window budgets (0.0 if ready)."""
        now = self._clock()
        with self._lock:
            self._cleanup_locked(now)
            wait = 0.0
            if len(self.requests_minute) >= max_per_minute and self.requests_minute:
                wait = max(wait, 60.0 - (now - self.requests_minute[0]) + 0.2)
            if len(self.requests_hour) >= max_per_hour and self.requests_hour:
                wait = max(wait, 3600.0 - (now - self.requests_hour[0]) + 0.5)
            if len(self.requests_day) >= max_per_day and self.requests_day:
                wait = max(wait, 86400.0 - (now - self.requests_day[0]) + 1.0)
            return wait

    def export_timestamps(self) -> list[float]:
        """Export active 24h request timestamps so quotas persist across restarts."""
        now = self._clock()
        with self._lock:
            self._cleanup_locked(now)
            return list(self.requests_day)

    def import_timestamps(self, timestamps: list[float]) -> None:
        """Restore valid 24h request timestamps without losing in-memory history."""
        now = self._clock()
        with self._lock:
            merged = sorted(
                t
                for t in set(self.requests_day).union(
                    float(x) for x in timestamps if isinstance(x, (int, float))
                )
                if 0.0 <= now - t < 86400.0
            )
            self.requests_day = deque(merged)
            self.requests_hour = deque(t for t in merged if now - t < 3600.0)
            self.requests_minute = deque(t for t in merged if now - t < 60.0)
            if merged:
                self.last_request_time = max(self.last_request_time, merged[-1])


class UserAgentRotator:
    """Selects a consistent desktop browser profile (compatible with legacy callers)."""

    DESKTOP_UAS: ClassVar[list[str]] = [profile.user_agent for profile in CONSISTENT_PROFILES]

    def __init__(
        self,
        *,
        seed_key: str | None = None,
        profile_index: int | None = None,
    ) -> None:
        self._profile = self._pick_profile(seed_key, profile_index=profile_index)
        self._last_ua: str | None = self._profile.user_agent

    @staticmethod
    def _pick_profile(
        seed_key: str | None,
        *,
        profile_index: int | None = None,
    ) -> BrowserProfile:
        if profile_index is not None:
            return CONSISTENT_PROFILES[profile_index % len(CONSISTENT_PROFILES)]
        if seed_key:
            digest = int(hashlib.sha256(seed_key.encode("utf-8")).hexdigest()[:8], 16)
            return CONSISTENT_PROFILES[digest % len(CONSISTENT_PROFILES)]
        return random.choice(CONSISTENT_PROFILES)

    @property
    def profile(self) -> BrowserProfile:
        return self._profile

    def get_random(self) -> str:
        """Return the session-sticky User-Agent (consistent within a session)."""
        return self._profile.user_agent


class RefererRotator:
    """Contextual Referer builder matching real kanzhiqiu.com navigation."""

    BASE_REFERERS: ClassVar[list[str]] = [
        "https://www.kanzhiqiu.com/newweb/zqsite/",
        "https://www.kanzhiqiu.com/newreport/newReportSearch.htm",
        "https://www.kanzhiqiu.com/newreport/index.htm",
    ]

    def __init__(self) -> None:
        self._default_referer = self.BASE_REFERERS[0]

    def get_random(self) -> str:
        return self._default_referer

    def get_for_pdf(self, obj_id: str) -> str:
        return f"https://www.kanzhiqiu.com/newweb/zqpdf/pdf.html?fileid={obj_id}&docType=REPORT"

    def get_for_meeting(self, obj_id: str) -> str:
        return f"https://www.kanzhiqiu.com/newweb/zqsite/#/intelligentMeetingDetail?id={obj_id}"

    def get_for_news(self, obj_id: str) -> str:
        return f"https://www.kanzhiqiu.com/newweb/zqsite/#/readNews?id={obj_id}"


class HeaderRandomizer:
    """Applies consistent browser headers without contradicting User-Agent or OS."""

    def __init__(self, profile: BrowserProfile | None = None) -> None:
        self.profile = profile or CONSISTENT_PROFILES[0]

    def get_random_headers(
        self,
        base_headers: dict[str, str] | None = None,
        *,
        fetch_mode: str = "cors",
        fetch_dest: str = "empty",
    ) -> dict[str, str]:
        headers = dict(base_headers) if base_headers else {}
        profile_headers = self.profile.base_headers()
        for key, value in profile_headers.items():
            # Keep case-insensitive uniqueness
            existing = next((k for k in headers if k.lower() == key.lower()), None)
            if existing is None:
                headers[key] = value
        if not any(k.lower() == "accept" for k in headers):
            headers["Accept"] = "application/json, text/plain, */*"
        # Modern browsers send Sec-Fetch-* consistently for same-origin API vs navigation calls
        for sec_k, sec_v in (
            ("Sec-Fetch-Site", "same-origin"),
            ("Sec-Fetch-Mode", fetch_mode),
            ("Sec-Fetch-Dest", fetch_dest),
        ):
            if not any(k.lower() == sec_k.lower() for k in headers):
                headers[sec_k] = sec_v
        return headers


class SmartDelayer:
    """Human-like jittered pacing + circadian rhythm + reading micro-breaks + true exponential backoff."""

    def __init__(
        self,
        config: AntiScrapeConfig,
        *,
        clock=time.time,
        now_fn: Callable[[], datetime] | None = None,
        seed_key: str | None = None,
    ) -> None:
        self.config = config
        self.failure_count = 0
        self.success_streak = 0
        self.timing = RequestTiming(clock=clock)
        self._clock = clock
        self._now_fn = now_fn
        self._seed_key = seed_key
        self._logger = logging.getLogger(__name__)
        self._lock = threading.Lock()
        self._burst_count = 0
        self._burst_limit = self._next_burst_limit()
        self._reading_pause_until = 0.0

    def _next_burst_limit(self) -> int:
        lo = max(1, self.config.burst_min_requests)
        hi = max(lo, self.config.burst_max_requests)
        return random.randint(lo, hi)

    def _current_schedule(self, *, allow_outside_hours: bool = False) -> dict[str, Any]:
        current_dt = self._now_fn() if self._now_fn is not None else None
        return self.config.schedule.evaluate(
            current_dt,
            seed_key=self._seed_key,
            allow_outside_hours=allow_outside_hours,
        )

    def reading_pause_remaining(self) -> float:
        """Seconds left in this account's natural post-burst reading pause (0.0 if fresh)."""
        if not self.config.enable_reading_pauses or (
            self.config.base_delay <= 0.0 and self.config.max_delay <= 0.0
        ):
            return 0.0
        with self._lock:
            return max(0.0, self._reading_pause_until - self._clock())

    def record_success(self) -> None:
        now = self._clock()
        with self._lock:
            self.failure_count = 0
            self.success_streak += 1
            if self.config.enable_reading_pauses and (
                self.config.base_delay > 0.0 or self.config.max_delay > 0.0
            ):
                self._burst_count += 1
                if self._burst_count >= self._burst_limit:
                    pause = random.uniform(
                        self.config.reading_pause_min_seconds,
                        max(
                            self.config.reading_pause_min_seconds,
                            self.config.reading_pause_max_seconds,
                        ),
                    )
                    self._reading_pause_until = now + pause
                    self._burst_count = 0
                    self._burst_limit = self._next_burst_limit()
                    self._logger.debug("单账号连续浏览完成，进入 %.1fs 拟人阅读停顿", pause)
        self.timing.record_request()

    def record_failure(self) -> None:
        with self._lock:
            self.failure_count += 1
            self.success_streak = 0

    def quota_wait_seconds(self) -> float:
        if not self.config.enable_rate_limit:
            return 0.0
        sched = self._current_schedule(allow_outside_hours=True)
        scale = float(sched.get("quota_scale", 1.0))
        eff_min = max(1, round(self.config.max_requests_per_minute * scale))
        eff_hour = max(1, round(self.config.max_requests_per_hour * scale))
        eff_day = max(1, round(self.config.max_requests_per_day * scale))
        return self.timing.next_window_wait(
            max_per_minute=eff_min,
            max_per_hour=eff_hour,
            max_per_day=eff_day,
        )

    def get_delay(self, is_ai_request: bool = False) -> float:
        with self._lock:
            failures = self.failure_count

        # 1. Backoff path: exponential backoff up to backoff_max (NEVER clamped to max_delay!)
        if failures > 0:
            backoff = min(self.config.backoff_base**failures, self.config.backoff_max)
            jitter = random.uniform(0.0, max(0.25, backoff * 0.2))
            delay = min(backoff + jitter, self.config.backoff_max)
            self._logger.info("检测到 %d 次连续失败，执行指数退避 %.1fs", failures, delay)
            return delay

        # 2. Normal circadian pacing: triangular distribution scaled by daytime/lunch/evening/weekend
        sched = self._current_schedule(allow_outside_hours=True)
        circadian_mult = float(sched.get("delay_multiplier", 1.0))
        ai_mult = 1.8 if is_ai_request else 1.0
        scale = circadian_mult * ai_mult

        base = self.config.base_delay * scale
        low = max(self.config.min_delay * circadian_mult, base - self.config.jitter_range * scale)
        high = max(
            low,
            min(
                self.config.max_delay * scale,
                base + self.config.jitter_range * scale,
            ),
        )
        target_interval = random.triangular(low, high, min(high, max(low, base)))

        elapsed = self.timing.time_since_last_request()
        remaining = max(0.0, target_interval - elapsed)

        # 3. Respect soft reading pause on standalone single-account bursts (capped so callers don't hang)
        pause_rem = self.reading_pause_remaining()
        if pause_rem > 0.0:
            remaining = max(remaining, min(pause_rem, self.config.max_delay * 3.0))

        # 4. Respect sliding-window quota if nearing limit
        quota_wait = self.quota_wait_seconds()
        if quota_wait > 0.0:
            return min(max(remaining, quota_wait), self.config.backoff_max)
        return remaining

    def sleep(self, is_ai_request: bool = False, *, allow_outside_hours: bool = False) -> None:
        current_dt = self._now_fn() if self._now_fn is not None else None
        self.config.schedule.assert_active(
            current_dt,
            seed_key=self._seed_key,
            allow_outside_hours=allow_outside_hours,
        )
        delay = self.get_delay(is_ai_request)
        if delay > 0.0:
            self._logger.debug("请求前节流等待 %.2fs", delay)
            time.sleep(delay)


class AntiScrapeManager:
    """Per-account traffic governance, circadian work schedule & consistent browser header manager."""

    def __init__(
        self,
        config: AntiScrapeConfig | None = None,
        *,
        profile_seed: str | None = None,
        profile_index: int | None = None,
        clock=time.time,
        now_fn: Callable[[], datetime] | None = None,
    ) -> None:
        self.config = config or AntiScrapeConfig()
        self.ua_rotator = UserAgentRotator(seed_key=profile_seed, profile_index=profile_index)
        self.profile = self.ua_rotator.profile
        self.referer_rotator = RefererRotator()
        self.header_randomizer = HeaderRandomizer(self.profile)
        self.delayer = SmartDelayer(
            self.config,
            clock=clock,
            now_fn=now_fn,
            seed_key=profile_seed,
        )
        self._now_fn = now_fn
        self._profile_seed = profile_seed
        self._logger = logging.getLogger(__name__)

    def get_headers(
        self,
        base_headers: dict[str, Any] | None = None,
        obj_id: str | None = None,
        is_pdf: bool = False,
    ) -> dict[str, str]:
        headers: dict[str, str] = {
            str(k): str(v) for k, v in (base_headers or {}).items() if v is not None
        }

        if self.config.enable_ua_rotation:
            # Remove lowercase duplicate user-agent before setting consistent UA
            for existing in [k for k in headers if k.lower() == "user-agent"]:
                del headers[existing]
            headers["User-Agent"] = self.profile.user_agent

        if self.config.enable_referer_rotation:
            has_referer = any(k.lower() == "referer" for k in headers)
            if is_pdf and obj_id:
                for existing in [k for k in headers if k.lower() == "referer"]:
                    del headers[existing]
                headers["Referer"] = self.referer_rotator.get_for_pdf(obj_id)
            elif not has_referer:
                headers["Referer"] = self.referer_rotator.get_random()

        if self.config.enable_header_randomization:
            accept_val = str(
                next((v for k, v in headers.items() if k.lower() == "accept"), "")
            ).lower()
            is_nav = is_pdf or "text/html" in accept_val or "application/pdf" in accept_val
            headers = self.header_randomizer.get_random_headers(
                headers,
                fetch_mode="navigate" if is_nav else "cors",
                fetch_dest="document" if is_nav else "empty",
            )

        return headers

    def export_quota_timestamps(self) -> list[float]:
        return self.delayer.timing.export_timestamps()

    def import_quota_timestamps(self, timestamps: list[float]) -> None:
        self.delayer.timing.import_timestamps(timestamps)

    def before_request(
        self, is_ai_request: bool = False, *, allow_outside_hours: bool = False
    ) -> None:
        self.delayer.sleep(is_ai_request, allow_outside_hours=allow_outside_hours)

    def after_success(self) -> None:
        self.delayer.record_success()

    def after_failure(self) -> None:
        self.delayer.record_failure()

    def quota_wait_seconds(self) -> float:
        return self.delayer.quota_wait_seconds()

    def reading_pause_remaining(self) -> float:
        return self.delayer.reading_pause_remaining()

    def schedule_status(self, *, allow_outside_hours: bool = False) -> dict[str, Any]:
        current_dt = self._now_fn() if self._now_fn is not None else None
        return self.config.schedule.evaluate(
            current_dt,
            seed_key=self._profile_seed,
            allow_outside_hours=allow_outside_hours,
        )

    def get_current_stats(self) -> dict[str, int]:
        return {
            "minute_requests": self.delayer.timing.get_minute_count(),
            "hour_requests": self.delayer.timing.get_hour_count(),
            "day_requests": self.delayer.timing.get_day_count(),
            "failure_count": self.delayer.failure_count,
            "success_streak": self.delayer.success_streak,
        }


# Legacy global helper retained for backward compatibility; new clients create isolated instances.
_default_manager: AntiScrapeManager | None = None


def get_manager(config: AntiScrapeConfig | None = None) -> AntiScrapeManager:
    """Create an isolated manager when config is provided, or reuse default for legacy callers."""
    global _default_manager
    if config is not None:
        return AntiScrapeManager(config)
    if _default_manager is None:
        _default_manager = AntiScrapeManager()
    return _default_manager


def reset_manager() -> None:
    global _default_manager
    _default_manager = None
