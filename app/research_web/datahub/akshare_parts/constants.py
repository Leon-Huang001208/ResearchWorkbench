"""Constants, retry policies, and normalizer descriptors for the AKShare provider."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from ..provider_http import RetryPolicy

_AKSHARE_SYNC_RETRY_POLICY = RetryPolicy(max_attempts=2, base_delay=0.05, max_delay=0.25)
_AKSHARE_PROBE_RETRY_POLICY = RetryPolicy(max_attempts=2, base_delay=0.1, max_delay=0.5)


@dataclass(frozen=True)
class _FeedNormalizer:
    normalize: Any
    upstream_id: str
    attempts: tuple[dict, ...]
    raw: bytes | None = None
    source_url: str | None = None
    limited_history: bool = False
    provider_total: int | None = None

    def __call__(self, rows, query):
        return self.normalize(rows, query)


@dataclass(frozen=True)
class _MacroNormalizer:
    raw: bytes
    source_url: str
    provider_total: int
    pages_complete: bool
    series: str

    def __call__(self, rows, _query):
        return rows


@dataclass(frozen=True)
class _FinancialNormalizer:
    raw: bytes
    source_url: str
    provider_total: int
    captured_periods: tuple[str, ...]

    def __call__(self, rows, _query):
        return rows


DEADLINE = 15
PROBE_DEADLINE = 10
PROBE_URL = "https://finance.sina.com.cn/realstock/company/klc_td_sh.txt"
PROBE_MAX_BYTES = 16 * 1024

_CSI_INDEX_RE = re.compile(r"^((?:000[0-9]{3}|93[0-9]{4}|95[0-9]{4}|[HNL][0-9]{5}))\.CSI$")
_CNI_INDEX_RE = re.compile(r"^([A-Z0-9]{4,12})\.CNI$")
_SSI_INDEX_RE = re.compile(r"^([A-Z0-9]{4,12})\.SSI$")
_SW_INDEX_RE = re.compile(r"^(801[0-9]{3})\.SI$")

SEMANTICS_REVISION = "akshare-supported-query-v6"
FUND_FLOW_GUEST_URL = "https://82.push2.eastmoney.com/webguest/api/qt/stock/fflow/daykline/get"
CHINA_MACRO_SCHEMA = "akshare-china-macro-v4"
SINA_FINANCIAL_SCHEMA = "akshare-sina-financial-disclosure-v3"
FUND_FLOW_SCHEMA = "akshare-eastmoney-fund-flow-provenance-v2"
FUND_FLOW_FAILURE_CODES = frozenset({"proxy_error", "timeout", "connection_error", "sdk_error"})
SINA_FINANCIAL_URL = (
    "https://quotes.sina.cn/cn/api/openapi.php/CompanyFinanceService.getFinanceReport2022"
)
CHINA_MACRO_URL = "https://datacenter-web.eastmoney.com/api/data/v1/get"
CHINA_MACRO_CONTRACTS = {
    "cpi": (
        "RPT_ECONOMY_CPI",
        "REPORT_DATE,TIME,NATIONAL_SAME,NATIONAL_BASE,NATIONAL_SEQUENTIAL,NATIONAL_ACCUMULATE,CITY_SAME,CITY_BASE,CITY_SEQUENTIAL,CITY_ACCUMULATE,RURAL_SAME,RURAL_BASE,RURAL_SEQUENTIAL,RURAL_ACCUMULATE",
    ),
    "gdp": (
        "RPT_ECONOMY_GDP",
        "REPORT_DATE,TIME,DOMESTICL_PRODUCT_BASE,FIRST_PRODUCT_BASE,SECOND_PRODUCT_BASE,THIRD_PRODUCT_BASE,SUM_SAME,FIRST_SAME,SECOND_SAME,THIRD_SAME",
    ),
    "pmi": ("RPT_ECONOMY_PMI", "REPORT_DATE,TIME,MAKE_INDEX,MAKE_SAME,NMAKE_INDEX,NMAKE_SAME"),
    "m2": (
        "RPT_ECONOMY_CURRENCY_SUPPLY",
        "REPORT_DATE,TIME,BASIC_CURRENCY,BASIC_CURRENCY_SAME,BASIC_CURRENCY_SEQUENTIAL,CURRENCY,CURRENCY_SAME,CURRENCY_SEQUENTIAL,FREE_CASH,FREE_CASH_SAME,FREE_CASH_SEQUENTIAL",
    ),
}

_FREQUENCIES = {
    "daily": "daily",
    "day": "daily",
    "1d": "daily",
    "weekly": "weekly",
    "week": "weekly",
    "1w": "weekly",
    "monthly": "monthly",
    "month": "monthly",
}

SINA_INDEX_DAILY_URL = (
    "https://money.finance.sina.com.cn/quotes_service/api/json_v2.php/CN_MarketData.getKLineData"
)
SINA_INDEX_DAILY_LIMIT = 400
