"""Comprehensive unit tests for the overhauled Zhiqiu package & DataHub provider."""

from __future__ import annotations

import json
import stat
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from app.research_web.datahub.broker import resolve
from app.research_web.datahub.connections import MySQLConnectionStore
from app.research_web.datahub.contracts import BusinessQuery
from app.research_web.datahub.providers import ProviderError
from app.research_web.datahub.providers_zhiqiu import (
    ZhiqiuAccountPool,
    _default_client_factory,
    fetch,
    probe,
)
from app.research_web.datahub.zhiqiu_client.anti_scrape import AntiScrapeConfig, AntiScrapeManager
from app.research_web.datahub.zhiqiu_client.ejection_detector import AccountEjectionDetector
from app.research_web.datahub.zhiqiu_client.exceptions import (
    ZhiQiuCaptchaError,
    ZhiQiuPdfError,
    ZhiQiuRateLimitError,
    ZhiQiuSessionExpiredError,
)
from app.research_web.datahub.zhiqiu_client.utils import rsa_encrypt


def test_rsa_encrypt_rejects_non_rsa_and_malformed_keys() -> None:
    public_key = ec.generate_private_key(ec.SECP256R1()).public_key()
    pem = public_key.public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    with pytest.raises(AttributeError, match="has no attribute 'encrypt'") as exc:
        rsa_encrypt("sample", pem.decode("ascii"))
    assert exc.value.name == "encrypt"
    with pytest.raises(ValueError):
        rsa_encrypt("sample", "invalid-public-key")


class _MemoryKeyring:
    def __init__(self):
        self.values: dict[tuple[str, str], str] = {}

    def get_password(self, service: str, account: str):
        return self.values.get((service, account))

    def set_password(self, service: str, account: str, password: str):
        self.values[(service, account)] = password

    def delete_password(self, service: str, account: str):
        self.values.pop((service, account), None)


class _FakeZhiqiuClient:
    def __init__(
        self,
        username: str,
        password: str,
        *,
        fail_login: bool = False,
        login_error: Exception | None = None,
        search_error: Exception | None = None,
        pdf_bytes: bytes = b"%PDF-1.4\nfake-report-content\n%%EOF",
    ):
        self.username = username
        self.password = password
        self.fail_login = fail_login
        self.login_error = login_error
        self.search_error = search_error
        self.pdf_bytes = pdf_bytes
        self._logged_in = False
        self.login_calls = 0
        self.cookies: dict[str, str] = {}
        self.anti_scrape = AntiScrapeManager(
            AntiScrapeConfig(base_delay=0.0, min_delay=0.0, max_delay=0.0),
            profile_seed=username,
        )

    def login(self) -> bool:
        self.login_calls += 1
        if self.login_error is not None:
            raise self.login_error
        if self.fail_login:
            self._logged_in = False
            return False
        self._logged_in = True
        self.cookies = {"REPORT_SESSION_COOKIE": f"cookie-{self.username}"}
        return True

    def export_cookies(self) -> dict[str, str]:
        return dict(self.cookies)

    def load_cookies(self, cookies: dict[str, str]) -> bool:
        if cookies.get("REPORT_SESSION_COOKIE"):
            self.cookies = dict(cookies)
            self._logged_in = True
            return True
        return False

    def close(self) -> None:
        pass

    def search_homepage(
        self,
        *,
        search: str = "",
        date_limit: str = "",
        start_date: str = "",
        end_date: str = "",
        doc_types: str = "REPORT",
        page: int = 1,
        page_size: int = 20,
        brokers: str = "",
        feel: int | None = None,
        stkcodes: str = "",
    ):
        if self.search_error is not None:
            raise self.search_error
        self.anti_scrape.after_success()
        self.last_search_kwargs = {
            "search": search,
            "doc_types": doc_types,
            "brokers": brokers,
            "feel": feel,
            "stkcodes": stkcodes,
        }
        if doc_types == "REPORT":
            return {
                "reports": {
                    "reports": [
                        {
                            "id": "64887046",
                            "title": "<font color='red'>贵州茅台</font>深度研究",
                            "author": "张三",
                            "brokerName": "高盛证券",
                            "industry": "食品饮料",
                            "STKCODE": "600519",
                            "STKNAME": "贵州茅台",
                            "investrank": "买入",
                            "targetprice": "1880.5",
                            "docTypeName": "国内上市公司",
                            "createat": 1796784789000,
                            "summary": "<b>核心观点</b>稳健增长",
                        }
                    ],
                    "reportAttachMap": {
                        "64887046": [
                            {
                                "OBJID": "43425882",
                                "NAME": "贵州茅台深度研究.pdf",
                                "PAGENUM": 28,
                                "CONTENTSIZE": 123456,
                                "FILETYPE": "pdf",
                            }
                        ]
                    },
                }
            }
        if doc_types == "NEWS":
            return {
                "reports": {
                    "reports": [
                        {
                            "id": "8614409",
                            "title": "投研<em>公众号</em>点评",
                            "openName": "酒营销",
                            "url": "https://mp.weixin.qq.com/s/sample",
                            "createat": 1796796240000,
                            "summary": "渠道跟踪",
                        }
                    ]
                }
            }
        return {
            "reports": {
                "reports": [
                    {
                        "id": "71933",
                        "title": "2026业绩交流纪要",
                        "brokerName": "中金公司",
                        "createat": 1796799676000,
                        "summary": "管理层问答",
                    }
                ]
            }
        }

    def search_cast(self, search: str = "", *, page: int = 1, page_size: int = 20):
        self.anti_scrape.after_success()
        return {
            "reports": [
                {
                    "id": "99001",
                    "title": "快讯：白酒渠道调研更新",
                    "hit": "格隆汇｜<font class='red'>茅台</font>动销平稳",
                    "createat": 1796799676000,
                }
            ]
        }

    def get_news_detail(self, news_id: str):
        self.anti_scrape.after_success()
        return {
            "news": {
                "id": int(news_id),
                "title": "生肖酒市场观察",
                "openName": "酒营销",
                "url": "https://mp.weixin.qq.com/s/sample",
                "dtime": 1796796240000,
                "readCount": 3200,
                "summary": "简短摘要",
                "body_simple_html": "<p>第一段完整正文。</p><p>第二段渠道数据。</p>",
            }
        }

    def get_meeting_detail(self, obj_id: str):
        self.anti_scrape.after_success()
        return {
            "data": {
                "meeting": {
                    "id": int(obj_id),
                    "name": f"纪要 {obj_id}",
                    "beginTime": 1796572800000,
                    "durationStr": "1小时7分",
                    "argument": "### 核心结论\n扩内需政策定调积极",
                    "extraQa": "**问题1**: 需求趋势？\n**回答**: 温和复苏",
                },
                "personSummaryList": [
                    {"SPEAKER": "分析师A", "SUMMARY": "看好高端白酒韧性"},
                ],
                "entityList": [
                    {"keyWordCompany": "贵州茅台"},
                    {"keyWordCompany": "伊利股份"},
                ],
            }
        }

    def get_report_detail(self, doc_id: str):
        self.anti_scrape.after_success()
        return {
            "hasReadRight": True,
            "hasDownloadRight": True,
            "doc": {
                "id": doc_id,
                "title": "高盛中国白酒跟踪",
                "brokerName": "Goldman Sachs",
                "industryName": "食品饮料",
                "investrank": "买入",
                "createat": 1796784789000,
                "summary": "渠道去库符合预期",
            },
            "attachments": [
                {
                    "OBJID": 43425882,
                    "NAME": "gs-spirits.pdf",
                    "FILETYPE": "pdf",
                    "PAGENUM": 15,
                    "CONTENTSIZE": 1265608,
                }
            ],
            "analysts": [
                {
                    "id": 184372,
                    "name": "范益民",
                    "brokerName": "华创证券",
                    "industryName": "机械设备",
                    "certificateNumber": "S0360523020001",
                    "stkcount": 69,
                    "total": 319,
                }
            ],
        }

    def docqa(self, obj_id: str, query: str) -> str:
        self.anti_scrape.after_success()
        return f"研报 {obj_id} 核心结论：渠道去库稳步推进，重点看好贵州茅台。"

    def get_stock_expectation(self, stkcode: str):
        self.anti_scrape.after_success()
        return {
            "cover": {
                "EPS_2026": 66.9,
                "EPS_2027": 70.88,
                "PROFIT_2026": 83646124755.5,
                "PRICE": 1523.0,
            },
            "recomm": {
                "STKCODE": stkcode,
                "CALCDATE": 20261208,
                "TARGETPRICE": 1738.17,
                "TARGETPRICE_RATE": 0.1413,
                "RECOMMVALUE": 95.05,
                "RECOMMFORECAST": 2,
            },
            "stock": {
                "name": "贵州茅台",
                "market": "sh",
                "baseQuote": {"stkCode": stkcode, "price": 1523.0, "priceOpen": 1510.0},
            },
        }

    def get_stock_graph(self, stock_name: str, *, node_type: str = "STOCK"):
        self.anti_scrape.after_success()
        return {
            "nodes": [
                {
                    "id": "1",
                    "name": stock_name,
                    "value": "600519",
                    "allName": "贵州茅台酒股份有限公司",
                },
                {"id": "2", "name": "网易", "value": "", "allName": "网易公司"},
                {"id": "3", "name": "五粮液", "value": "000858", "allName": "宜宾五粮液"},
            ],
            "relationships": [
                {"source": "1", "target": "2", "type": "PARTNER", "description": "战略合作"},
                {"source": "1", "target": "3", "type": "COMPETITOR", "description": "同业竞争"},
            ],
        }

    def get_hot_product_stocks(self, product_name: str, *, page_size: int = 20):
        self.anti_scrape.after_success()
        return {
            "STOCKS": [
                {
                    "id": "600519",
                    "name": "贵州茅台",
                    "market": "sh",
                    "total": 1200,
                    "lastDocDate": 1796784789000,
                    "quote": {"price": 1523.0},
                }
            ]
        }

    def get_hot_products_rank(self, *, day: int = 1, page_size: int = 20):
        self.anti_scrape.after_success()
        return {
            "searchs": [
                {
                    "RANK": 1,
                    "PRE_RANK": 2,
                    "PRODUCT_ID": 4934,
                    "PRODUCTNAME": "AI算力",
                    "SEARCH_COUNT": 88,
                    "PRE_SEARCH_COUNT": 55,
                    "CALCDATE": 20261209,
                }
            ]
        }

    def search_charts(self, query: str, *, size: int = 10):
        self.anti_scrape.after_success()
        return {
            "data": [
                {
                    "id": "7508120",
                    "pic": "5660358",
                    "title": "贵州茅台历年营收",
                    "brokerName": "国盛证券",
                    "docTypeName": "行业专题",
                    "createat": 1723533050000,
                }
            ]
        }

    def search_comments(self, search: str = "", *, page: int = 1, page_size: int = 20):
        self.anti_scrape.after_success()
        return {
            "reports": [
                {
                    "id": "8801",
                    "title": "卖方点评：白酒需求韧性",
                    "hit": "批价企稳回升",
                    "createat": 1796784789000,
                }
            ]
        }

    def get_morning_reports(self, *, page: int = 1, page_size: int = 10):
        self.anti_scrape.after_success()
        return {
            "data": {
                "reports": [
                    {
                        "ID": 5601,
                        "TITLE": "《今日晨会集萃8点档》",
                        "DOCTIME": 1794326400000,
                        "TXTURL": "https://example.com/morning.txt",
                    }
                ]
            }
        }

    def get_concept_daily_list(self, *, page: int = 1, page_size: int = 10):
        self.anti_scrape.after_success()
        return {
            "data": [
                {
                    "id": 9296,
                    "question": "边缘信息扰动市场传导机制分析",
                    "answer": "<think>内部思考</think>正式深度投研结论",
                    "outline": "## 传导机制",
                    "createTime": 1786943002000,
                }
            ]
        }

    def get_concept_daily_detail(self, daily_id):
        self.anti_scrape.after_success()
        return {
            "data": {
                "id": int(daily_id),
                "question": "边缘信息扰动市场传导机制分析",
                "answer": "<think>内部思考</think>完整深度分析全文",
                "outline": "## 传导机制",
                "createTime": 1786943002000,
            }
        }

    def search_announcements(
        self,
        stkcode: str = "",
        *,
        search: str = "",
        market: str = "A",
        date_limit: str = "DATE_LIMIT_YEAR",
        page: int = 1,
        page_size: int = 20,
    ):
        self.anti_scrape.after_success()
        return {
            "ggList": [
                {
                    "id": "9481065",
                    "title": "600519:贵州茅台:中期分红实施公告",
                    "stocknames": "贵州茅台",
                    "STKCODE": stkcode or "600519",
                    "createat": 1796784789000,
                }
            ]
        }

    def search_interactions(
        self,
        stkcode: str = "",
        *,
        entity: str = "",
        search: str = "",
        date_limit: str = "DATE_LIMIT_YEAR",
        page: int = 1,
        page_size: int = 20,
    ):
        self.anti_scrape.after_success()
        return {
            "investorList": [
                {
                    "id": "3514156",
                    "title": "互动易：海外渠道拓展计划",
                    "stock": [{"code": "600519", "name": "贵州茅台"}],
                    "createat": 1796784789000,
                }
            ]
        }

    def search_investor_relations(
        self,
        stkcode: str = "",
        *,
        entity: str = "",
        search: str = "",
        page: int = 1,
        page_size: int = 20,
    ):
        self.anti_scrape.after_success()
        return {
            "investorList": [
                {
                    "id": "55101",
                    "attid": "88101",
                    "title": "贵州茅台投资者关系活动记录表",
                    "stocknames": "贵州茅台",
                    "createat": 1796784789000,
                }
            ]
        }

    def search_conferences(
        self,
        stkcode: str = "",
        *,
        entity: str = "",
        search: str = "",
        date_limit: str = "DATE_LIMIT_YEAR",
        page: int = 1,
        page_size: int = 20,
    ):
        self.anti_scrape.after_success()
        return {
            "confList": [
                {
                    "id": "66101",
                    "title": "国联民生电子行业Q3总结路演",
                    "brokerName": "国联民生",
                    "createat": 1796784789000,
                }
            ]
        }

    def get_conference_calendar(self, start_date: str = "", *, page: int = 1, page_size: int = 20):
        self.anti_scrape.after_success()
        return {
            "ret": 1,
            "data": [
                {
                    "id": "77101",
                    "title": "策略会日程",
                    "brokerName": "中信证券",
                    "meetingTime": 1796784789000,
                }
            ],
        }

    def get_analyst_cover_stocks(self, analyst_id, *, page: int = 1, rows: int = 20):
        self.anti_scrape.after_success()
        return {
            "analyst": {
                "id": int(analyst_id),
                "name": "范益民",
                "brokerName": "华创证券",
                "total": 319,
                "lastDocId": 64847849,
                "lastDocTitle": "徐工机械Q3点评",
            },
            "coverStocks": [
                {
                    "STKCODE": "000425",
                    "STKNAME": "徐工机械",
                    "INVESTRANK": "买入",
                    "EPS_2026": 0.65,
                    "PE_2026": 12.1,
                }
            ],
        }

    def get_analyst_cover_reports(self, analyst_id, *, page: int = 1, rows: int = 20):
        self.anti_scrape.after_success()
        return {
            "result": {
                "reports": [
                    {
                        "OBJID": 64887438,
                        "TITLE": "美国BAAJA法案落地",
                        "BROKERNAME": "华创证券",
                        "DOCTIME": 1796784789000,
                    }
                ]
            }
        }

    def get_my_rights(self):
        self.anti_scrape.after_success()
        return {
            "data": {
                "B": [
                    {
                        "brokerId": 241,
                        "brokerName": "BAML（美国银行）",
                        "readable": True,
                        "downloadable": True,
                        "authLevel": 3,
                    }
                ]
            }
        }

    def get_industries(self):
        self.anti_scrape.after_success()
        return {"industries": [{"key": "0201", "name": "农林牧渔"}]}

    def get_sectors(self):
        self.anti_scrape.after_success()
        return {"columns": [{"id": 4, "name": "宏观经济"}]}

    def get_news_focus(self, *, page: int = 1, page_size: int = 10):
        self.anti_scrape.after_success()
        return {"data": [{"id": "8448148", "title": "今日焦点", "openName": "知叨精选"}]}

    def get_viewpoint_news(self, *, page: int = 1, page_size: int = 10):
        self.anti_scrape.after_success()
        return {
            "data": {
                "list": [
                    {
                        "id": "27550",
                        "question": "晨报汇总：AI算力需求爆发",
                        "sharingTime": "2026-12-09 08:00",
                    }
                ]
            }
        }

    def get_hot_search(self):
        self.anti_scrape.after_success()
        return {"data": [{"RANK": 1, "SEARCHTEXT": "黄金", "COUNT": 94}]}

    def get_hot_questions(self):
        self.anti_scrape.after_success()
        return {
            "data": [{"id": 69578, "question": "社保基金权益上限扩容影响？", "type": "热点解读"}]
        }

    def download_chart_image_bytes(
        self, pic_id: str, *, doc_id: str = "", max_bytes: int = 8 * 1024 * 1024
    ) -> tuple[bytes, str]:
        self.anti_scrape.after_success()
        return b"\x89PNG\r\n\x1a\nfake-chart-png", "image/png"

    def download_chart_excel_bytes(
        self, pic_id: str, *, max_bytes: int = 8 * 1024 * 1024
    ) -> tuple[bytes, str]:
        self.anti_scrape.after_success()
        return (
            b"PK\x03\x04fake-xlsx-bytes",
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )

    def download_investor_pdf_bytes(
        self, att_id: str, *, obj_id: str = "", max_bytes: int = 16 * 1024 * 1024
    ) -> bytes:
        self.anti_scrape.after_success()
        return self.pdf_bytes

    def download_pdf_bytes(self, obj_id: str, *, max_bytes: int = 16 * 1024 * 1024) -> bytes:
        self.anti_scrape.after_success()
        if not self.pdf_bytes.startswith(b"%PDF"):
            raise ZhiQiuPdfError("下载内容非有效 PDF", code="invalid_pdf")
        if len(self.pdf_bytes) > max_bytes:
            raise ZhiQiuPdfError("PDF 体积超过上限", code="response_size_limit")
        return self.pdf_bytes


def _store_with_accounts(tmp_path: Path, count: int = 3) -> MySQLConnectionStore:
    store = MySQLConnectionStore(tmp_path, keyring_backend=_MemoryKeyring())
    store.save_source(
        "zhiqiu_reports",
        {
            "accounts": [
                {
                    "id": f"account-{idx}",
                    "username": f"user{idx}@example.com",
                    "password": f"secret-pass-{idx}",
                }
                for idx in range(1, count + 1)
            ]
        },
    )
    return store


def test_browser_profile_is_session_sticky_and_internally_consistent():
    mgr = AntiScrapeManager(AntiScrapeConfig(), profile_seed="account-1")
    h1 = mgr.get_headers({"Referer": "https://www.kanzhiqiu.com/newweb/zqsite/"})
    h2 = mgr.get_headers({"Referer": "https://www.kanzhiqiu.com/newweb/zqsite/"})
    # Session-sticky: identical UA & Sec-CH-UA across requests
    assert h1["User-Agent"] == h2["User-Agent"]
    assert h1.get("Sec-CH-UA") == h2.get("Sec-CH-UA")
    # Internal consistency: Firefox/Safari never send Chrome Sec-CH-UA; macOS UA never sends Windows platform
    ua = h1["User-Agent"]
    if "Firefox" in ua or ("Safari" in ua and "Chrome" not in ua):
        assert "Sec-CH-UA" not in h1
    if "Macintosh" in ua and "Sec-CH-UA-Platform" in h1:
        assert h1["Sec-CH-UA-Platform"] == '"macOS"'


def test_smart_delayer_exponential_backoff_is_not_clamped_to_max_delay():
    cfg = AntiScrapeConfig(min_delay=0.3, max_delay=1.5, backoff_base=2.0, backoff_max=60.0)
    mgr = AntiScrapeManager(cfg, profile_seed="acct-backoff")
    for _ in range(4):
        mgr.after_failure()
    delay = mgr.delayer.get_delay()
    # 2^4 = 16s; must NOT be clamped back down to max_delay=1.5s!
    assert 16.0 <= delay <= 60.0


def test_ejection_detector_matches_kanzhiqiu_frontend_contract():
    det = AccountEjectionDetector()
    assert (
        det.classify_response(status_code=200, payload={"check_session_status": 0})
        == "session_expired"
    )
    assert (
        det.classify_response(status_code=200, response_text="登录状态失效，请重新登录")
        == "session_expired"
    )
    assert (
        det.classify_response(status_code=302, location_header="/user/login.htm")
        == "session_expired"
    )
    assert det.classify_response(status_code=429) == "rate_limited"
    assert det.classify_response(status_code=403) == "rate_limited"
    assert (
        det.classify_response(status_code=200, payload={"message": "请输入验证码"})
        == "captcha_required"
    )
    assert (
        det.classify_response(status_code=200, payload={"status": -1, "message": "参数错误"})
        == "business_error"
    )
    assert det.classify_response(status_code=200, payload={"status": -60}) == "ok"


def test_connection_store_reads_multi_account_pool_and_no_restart_required(tmp_path):
    store = _store_with_accounts(tmp_path, count=5)
    status = store.source_status("zhiqiu_reports")
    assert status["configured"] is True
    assert status["secret_configured"] is True
    assert status["restart_required"] is False
    assert len(status["accounts"]) == 5
    accounts = store.read_zhiqiu_accounts()
    assert [item["id"] for item in accounts] == [f"account-{i}" for i in range(1, 6)]


def test_lru_pool_balances_5_accounts_and_reuses_persisted_cookies_safely(tmp_path):
    from datetime import datetime
    from zoneinfo import ZoneInfo

    # Shift priority precedes LRU. Keep all five fake accounts on shift across restart.
    afternoon = datetime(2026, 12, 9, 15, 0, tzinfo=ZoneInfo("Asia/Shanghai"))
    now = [1000.0]
    state_file = tmp_path / "zhiqiu_pool_state.json"
    created: list[_FakeZhiqiuClient] = []

    def factory(username: str, password: str, *, account_id: str = ""):
        client = _FakeZhiqiuClient(username, password)
        created.append(client)
        return client

    pool = ZhiqiuAccountPool(
        client_factory=factory,
        state_path=state_file,
        clock=lambda: now[0],
        wall_clock=lambda: now[0],
        now_fn=lambda: afternoon,
    )
    accounts = [
        {"id": f"account-{i}", "username": f"u{i}@example.com", "password": f"secret-pw-{i}"}
        for i in range(1, 6)
    ]

    used_order = []
    for _ in range(5):
        now[0] += 2.0
        _, aid = pool.execute(accounts, lambda c: c.username)
        used_order.append(aid)
    # Every single one of the 5 accounts should be used exactly once across 5 requests!
    assert len(set(used_order)) == 5

    # Persisted state must be 0600 and NEVER contain raw passwords
    assert state_file.exists()
    assert stat.S_IMODE(state_file.stat().st_mode) == 0o600
    raw_state = state_file.read_text(encoding="utf-8")
    assert "secret-pw-" not in raw_state

    # Simulate process restart: new pool restores persisted cookies WITHOUT calling login() again!
    created.clear()
    pool_restarted = ZhiqiuAccountPool(
        client_factory=factory,
        state_path=state_file,
        clock=lambda: now[0],
        wall_clock=lambda: now[0],
        now_fn=lambda: afternoon,
    )
    now[0] += 5.0
    _, restored_aid = pool_restarted.execute(accounts, lambda c: c.username)
    assert restored_aid in {f"account-{i}" for i in range(1, 6)}
    assert sum(c.login_calls for c in created) == 0


def test_pool_handles_session_relogin_rate_limit_and_captcha_quarantine():
    now = [500.0]
    attempts: dict[str, int] = {}

    def factory(username: str, password: str, *, account_id: str = ""):
        if account_id == "account-1":
            return _FakeZhiqiuClient(username, password, login_error=ZhiQiuCaptchaError())
        if account_id == "account-2":
            return _FakeZhiqiuClient(
                username, password, search_error=ZhiQiuRateLimitError(status_code=429)
            )
        if account_id == "account-3":
            attempts["account-3"] = attempts.get("account-3", 0) + 1
            # First session raises SessionExpired -> pool re-logins once -> succeeds on attempt 2!
            err = ZhiQiuSessionExpiredError() if attempts["account-3"] == 1 else None
            return _FakeZhiqiuClient(username, password, search_error=err)
        return _FakeZhiqiuClient(username, password)

    pool = ZhiqiuAccountPool(
        client_factory=factory,
        quarantine_seconds=3600.0,
        rate_limit_base_seconds=120.0,
        clock=lambda: now[0],
    )
    accounts = [
        {"id": "account-1", "username": "u1@example.com", "password": "p1"},
        {"id": "account-2", "username": "u2@example.com", "password": "p2"},
        {"id": "account-3", "username": "u3@example.com", "password": "p3"},
    ]
    _, aid = pool.execute(accounts, lambda c: c.search_homepage(search="茅台"))
    assert aid == "account-3"
    assert attempts["account-3"] == 2

    telemetry = {row["account_id"]: row for row in pool.stats(accounts)}
    assert telemetry["account-1"]["state"] == "quarantined"
    assert telemetry["account-1"]["last_error_code"] == "captcha_required"
    assert telemetry["account-2"]["state"] == "cooling"
    assert telemetry["account-2"]["last_error_code"] == "vendor_rate_limited"
    assert telemetry["account-3"]["state"] == "warm"


@pytest.mark.asyncio
async def test_fetch_all_datasets_with_real_fields_and_zero_secret_leakage(tmp_path):
    store = _store_with_accounts(tmp_path, count=2)
    pool = ZhiqiuAccountPool(client_factory=lambda u, p, account_id="": _FakeZhiqiuClient(u, p))

    # 1. Reports search with rich real fields
    report_res = await fetch(
        BusinessQuery(
            capability="search_research",
            source="zhiqiu_reports",
            parameters={"query": "贵州茅台", "limit": 5},
        ),
        connections=store,
        pool=pool,
    )
    assert report_res.status == "complete"
    row = report_res.rows[0]
    assert row["doc_id"] == "64887046"
    assert row["attach_obj_id"] == "43425882"
    assert row["org"] == "高盛证券"
    assert row["stock_code"] == "600519"
    assert row["rating"] == "买入"
    assert row["target_price"] == 1880.5
    assert row["has_pdf"] is True
    assert row["published_at"] is not None
    assert "secret-pass-" not in json.dumps(report_res.rows)

    # 2. Original PDF download
    pdf_res = await fetch(
        BusinessQuery(
            capability="search_research",
            source="zhiqiu_reports",
            parameters={"dataset": "pdf", "report_id": "43425882"},
        ),
        connections=store,
        pool=pool,
    )
    assert pdf_res.status == "complete"
    assert pdf_res.raw[0].startswith(b"%PDF-1.4")

    # 3. WeChat list + full text detail + flash cast
    wechat_res = await fetch(
        BusinessQuery(
            capability="search_news",
            source="zhiqiu_wechat",
            parameters={"query": "白酒", "limit": 5},
        ),
        connections=store,
        pool=pool,
    )
    assert wechat_res.rows[0]["org"] == "酒营销"
    assert wechat_res.rows[0]["url"] == "https://mp.weixin.qq.com/s/sample"

    news_detail_res = await fetch(
        BusinessQuery(
            capability="search_research",
            source="zhiqiu_wechat",
            parameters={"report_id": "8614409"},
        ),
        connections=store,
        pool=pool,
    )
    assert news_detail_res.rows[0]["doc_type"] == "news_detail"
    assert "第一段完整正文" in news_detail_res.rows[0]["content"]
    assert "第二段渠道数据" in news_detail_res.rows[0]["content"]

    cast_res = await fetch(
        BusinessQuery(
            capability="search_news",
            source="zhiqiu_wechat",
            parameters={"dataset": "cast", "query": "茅台", "limit": 5},
        ),
        connections=store,
        pool=pool,
    )
    assert cast_res.rows[0]["doc_type"] == "cast"
    assert "茅台" in cast_res.rows[0]["summary"]

    # 4. Meeting detail with structured summary + QA + speakers + entities
    detail_res = await fetch(
        BusinessQuery(
            capability="search_research",
            source="zhiqiu_transcript",
            parameters={"report_id": "71933"},
        ),
        connections=store,
        pool=pool,
    )
    md = detail_res.rows[0]
    assert md["doc_type"] == "meeting_detail"
    assert md["duration"] == "1小时7分"
    assert md["entities"] == ["贵州茅台", "伊利股份"]
    assert md["speakers"][0]["speaker"] == "分析师A"
    assert "扩内需政策定调积极" in md["content"]
    assert "问答摘录" in md["content"]


@pytest.mark.asyncio
async def test_fetch_rejects_non_pdf_payload_and_probe_reports_health(tmp_path):
    store = _store_with_accounts(tmp_path, count=1)
    bad_pool = ZhiqiuAccountPool(
        client_factory=lambda u, p, account_id="": _FakeZhiqiuClient(
            u, p, pdf_bytes=b"<html>not pdf</html>"
        )
    )
    with pytest.raises(ProviderError, match="invalid_pdf"):
        await fetch(
            BusinessQuery(
                capability="search_research",
                source="zhiqiu_reports",
                parameters={"dataset": "pdf", "report_id": "43425882"},
            ),
            connections=store,
            pool=bad_pool,
        )

    good_pool = ZhiqiuAccountPool(
        client_factory=lambda u, p, account_id="": _FakeZhiqiuClient(u, p)
    )
    health = await probe(connections=store, pool=good_pool)
    assert health["health"] == "healthy"
    assert health["failure_code"] is None
    assert health["accounts_total"] == 1
    assert health["pool_health"]["ready_accounts"] == 1
    assert health["pool_health"]["circuit_open"] is False

    empty_store = MySQLConnectionStore(tmp_path / "empty", keyring_backend=_MemoryKeyring())
    missing = await probe(connections=empty_store, pool=good_pool)
    assert missing == {"health": "unavailable", "failure_code": "credential_missing"}


def test_broker_resolves_zhiqiu_sources_and_default_factory_safe(tmp_path):
    store = _store_with_accounts(tmp_path, count=1)
    res = resolve(
        BusinessQuery(
            capability="search_research",
            source="zhiqiu_reports",
            parameters={"query": "贵州茅台", "limit": 5},
        ),
        connection_statuses=store.statuses(),
    )
    assert res.provider_id == "zhiqiu_reports"

    ann_res = resolve(
        BusinessQuery(
            capability="search_announcements",
            source="auto",
            parameters={"asset": "600519.SH", "limit": 5},
        ),
        connection_statuses=store.statuses(),
    )
    assert ann_res.provider_id == "zhiqiu_reports"

    inv_res = resolve(
        BusinessQuery(
            capability="search_research",
            source="auto",
            parameters={"dataset": "investor", "query": "贵州茅台"},
        ),
        connection_statuses=store.statuses(),
    )
    assert inv_res.provider_id == "zhiqiu_transcript"

    client = _default_client_factory("reader", "secret", account_id="account-1")
    assert getattr(client, "_debug_dump_failed_login", True) is False
    assert "python-requests" not in str(client.session.headers.get("User-Agent", ""))
    client.close()


@pytest.mark.asyncio
async def test_fetch_all_expanded_high_value_zhiqiu_datasets(tmp_path):
    store = _store_with_accounts(tmp_path, count=2)
    clients: list[_FakeZhiqiuClient] = []

    def factory(u, p, account_id=""):
        c = _FakeZhiqiuClient(u, p)
        clients.append(c)
        return c

    pool = ZhiqiuAccountPool(client_factory=factory)

    # 1. Report detail + DocQA
    rd = await fetch(
        BusinessQuery(
            capability="search_research",
            source="zhiqiu_reports",
            parameters={"dataset": "report_detail", "report_id": "64887046"},
        ),
        connections=store,
        pool=pool,
    )
    assert rd.rows[0]["has_download_right"] is True
    assert rd.rows[0]["analysts"][0]["analyst_id"] == "184372"

    qa = await fetch(
        BusinessQuery(
            capability="search_research",
            source="zhiqiu_reports",
            parameters={"dataset": "docqa", "report_id": "43425882", "query": "核心观点"},
        ),
        connections=store,
        pool=pool,
    )
    assert "渠道去库" in qa.rows[0]["answer"]

    # 2. Consensus expectation + Enterprise graph + Product stocks + Hot products
    exp = await fetch(
        BusinessQuery(
            capability="search_research",
            source="zhiqiu_reports",
            parameters={"dataset": "expect", "asset": "600519.SH"},
        ),
        connections=store,
        pool=pool,
    )
    assert exp.rows[0]["stock_code"] == "600519"
    assert exp.rows[0]["target_price"] == 1738.17
    assert exp.rows[0]["target_upside_pct"] == 14.13
    assert exp.rows[0]["eps_consensus"]["2026"] == 66.9

    graph = await fetch(
        BusinessQuery(
            capability="search_research",
            source="zhiqiu_reports",
            parameters={"dataset": "graph", "query": "贵州茅台"},
        ),
        connections=store,
        pool=pool,
    )
    assert graph.rows[0]["partners"][0]["name"] == "网易"
    assert graph.rows[0]["competitors"][0]["name"] == "五粮液"

    ps = await fetch(
        BusinessQuery(
            capability="search_research",
            source="zhiqiu_reports",
            parameters={"dataset": "product_stocks", "query": "白酒"},
        ),
        connections=store,
        pool=pool,
    )
    assert ps.rows[0]["stock_code"] == "600519"

    hp = await fetch(
        BusinessQuery(
            capability="search_research",
            source="zhiqiu_reports",
            parameters={"dataset": "hot_products", "days": 1},
        ),
        connections=store,
        pool=pool,
    )
    assert hp.rows[0]["product_name"] == "AI算力"

    # 3. Chart search + Comment + Morning + Concept daily (list & detail)
    ch = await fetch(
        BusinessQuery(
            capability="search_research",
            source="zhiqiu_reports",
            parameters={"dataset": "chart", "query": "贵州茅台 营收"},
        ),
        connections=store,
        pool=pool,
    )
    assert ch.rows[0]["pic_id"] == "5660358"
    assert "loadType=chartpicture&id=5660358" in ch.rows[0]["image_url"]
    assert "/chart/downloadExcel.htm?id=5660358" in ch.rows[0]["excel_url"]

    ch_img = await fetch(
        BusinessQuery(
            capability="search_research",
            source="zhiqiu_reports",
            parameters={"dataset": "chart_image", "report_id": "5660358", "query": "61846277"},
        ),
        connections=store,
        pool=pool,
    )
    assert ch_img.raw[0].startswith(b"\x89PNG\r\n\x1a\n")
    assert ch_img.rows[0]["mime_type"] == "image/png"

    ch_xlsx = await fetch(
        BusinessQuery(
            capability="search_research",
            source="zhiqiu_reports",
            parameters={"dataset": "chart_excel", "report_id": "5660358"},
        ),
        connections=store,
        pool=pool,
    )
    assert ch_xlsx.raw[0].startswith(b"PK\x03\x04")

    inv_pdf = await fetch(
        BusinessQuery(
            capability="search_research",
            source="zhiqiu_transcript",
            parameters={"dataset": "investor_pdf", "report_id": "176274"},
        ),
        connections=store,
        pool=pool,
    )
    assert inv_pdf.raw[0].startswith(b"%PDF-1.4")

    cm = await fetch(
        BusinessQuery(
            capability="search_research",
            source="zhiqiu_reports",
            parameters={"dataset": "comment", "query": "白酒"},
        ),
        connections=store,
        pool=pool,
    )
    assert cm.rows[0]["doc_type"] == "comment"

    mr = await fetch(
        BusinessQuery(
            capability="search_research",
            source="zhiqiu_reports",
            parameters={"dataset": "morning"},
        ),
        connections=store,
        pool=pool,
    )
    assert mr.rows[0]["txt_url"] == "https://example.com/morning.txt"

    cd_list = await fetch(
        BusinessQuery(
            capability="search_research",
            source="zhiqiu_reports",
            parameters={"dataset": "concept_daily"},
        ),
        connections=store,
        pool=pool,
    )
    assert "<think>" not in cd_list.rows[0]["content"]
    assert "正式深度投研结论" in cd_list.rows[0]["content"]

    cd_detail = await fetch(
        BusinessQuery(
            capability="search_research",
            source="zhiqiu_reports",
            parameters={"dataset": "concept_daily", "report_id": "9296"},
        ),
        connections=store,
        pool=pool,
    )
    assert cd_detail.rows[0]["doc_type"] == "concept_daily_detail"
    assert "完整深度分析全文" in cd_detail.rows[0]["content"]

    # 4. Announcements + Credit ratings + Analyst coverage + Rights + Dictionaries
    ann = await fetch(
        BusinessQuery(
            capability="search_announcements",
            source="zhiqiu_reports",
            parameters={"asset": "600519.SH"},
        ),
        connections=store,
        pool=pool,
    )
    assert ann.rows[0]["doc_type"] == "announcement"
    assert ann.rows[0]["stock_code"] == "600519"

    an = await fetch(
        BusinessQuery(
            capability="search_research",
            source="zhiqiu_reports",
            parameters={"dataset": "analyst", "analyst_id": "184372"},
        ),
        connections=store,
        pool=pool,
    )
    assert an.rows[0]["name"] == "范益民"
    assert an.rows[0]["covered_stocks"][0]["stock_code"] == "000425"
    assert an.rows[0]["covered_reports"][0]["doc_id"] == "64887438"

    rights = await fetch(
        BusinessQuery(
            capability="search_research",
            source="zhiqiu_reports",
            parameters={"dataset": "rights"},
        ),
        connections=store,
        pool=pool,
    )
    assert rights.rows[0]["downloadable_count"] == 1

    dicts = await fetch(
        BusinessQuery(
            capability="search_research",
            source="zhiqiu_reports",
            parameters={"dataset": "dictionaries"},
        ),
        connections=store,
        pool=pool,
    )
    assert dicts.rows[0]["industries_count"] == 1
    assert dicts.rows[0]["sectors_count"] == 1

    # 5. WeChat / Risk screening / Interactions / Focus / Hot search
    imp = await fetch(
        BusinessQuery(
            capability="search_news",
            source="zhiqiu_wechat",
            parameters={"dataset": "imp_news", "query": "600519.SH", "negative_only": True},
        ),
        connections=store,
        pool=pool,
    )
    assert imp.status == "complete"
    assert any(
        c.last_search_kwargs.get("feel") == -1 for c in clients if hasattr(c, "last_search_kwargs")
    )

    inter = await fetch(
        BusinessQuery(
            capability="search_news",
            source="zhiqiu_wechat",
            parameters={"dataset": "interaction", "query": "600519.SH"},
        ),
        connections=store,
        pool=pool,
    )
    assert inter.rows[0]["doc_type"] == "interaction"

    foc = await fetch(
        BusinessQuery(
            capability="search_news",
            source="zhiqiu_wechat",
            parameters={"dataset": "focus"},
        ),
        connections=store,
        pool=pool,
    )
    assert len(foc.rows) == 2

    hs = await fetch(
        BusinessQuery(
            capability="search_news",
            source="zhiqiu_wechat",
            parameters={"dataset": "hot_search"},
        ),
        connections=store,
        pool=pool,
    )
    assert hs.rows[0]["hot_keywords"][0]["keyword"] == "黄金"

    # 6. Transcript / Investor relations / Roadshow conf & calendar
    inv = await fetch(
        BusinessQuery(
            capability="search_research",
            source="zhiqiu_transcript",
            parameters={"dataset": "investor", "asset": "600519.SH"},
        ),
        connections=store,
        pool=pool,
    )
    assert "invrela/view.htm?id=88101&objid=55101" in inv.rows[0]["url"]

    cf = await fetch(
        BusinessQuery(
            capability="search_research",
            source="zhiqiu_transcript",
            parameters={"dataset": "conf", "query": "电子"},
        ),
        connections=store,
        pool=pool,
    )
    assert cf.rows[0]["org"] == "国联民生"

    cal = await fetch(
        BusinessQuery(
            capability="search_research",
            source="zhiqiu_transcript",
            parameters={"dataset": "conf_calendar", "start_date": "2026-12-09"},
        ),
        connections=store,
        pool=pool,
    )
    assert cal.rows[0]["doc_type"] == "conf_calendar"


def test_persisted_cooldown_and_quota_survive_restart_and_circuit_breaker_protects_pool(tmp_path):
    from app.research_web.datahub.zhiqiu_client.anti_scrape import CONSISTENT_PROFILES
    from app.research_web.datahub.zhiqiu_client.exceptions import ZhiQiuSchemaError

    assert len(CONSISTENT_PROFILES) == 12
    # Distinct profiles & Sec-Fetch headers
    mgr = AntiScrapeManager(profile_index=0)
    hdrs = mgr.get_headers()
    assert hdrs["Sec-Fetch-Site"] == "same-origin"
    assert hdrs["Sec-Fetch-Mode"] == "cors"
    pdf_hdrs = mgr.get_headers(obj_id="43425882", is_pdf=True)
    assert pdf_hdrs["Sec-Fetch-Mode"] == "navigate"
    assert pdf_hdrs["Sec-Fetch-Dest"] == "document"

    # WAF acw_sc__v2 & silent 200 empty JSON classification
    det = AccountEjectionDetector()
    assert (
        det.classify_response(
            status_code=200,
            response_text="<html><script>var acw_sc__v2='abc';</script></html>",
        )
        == "captcha_required"
    )
    assert (
        det.classify_response(status_code=200, response_text="", payload=None, expect_json=True)
        == "session_expired"
    )

    # Cooldown & quarantine survive restart via state_path
    state_file = tmp_path / "pool_state.json"
    accounts = [
        {"id": "account-1", "username": "u1@example.com", "password": "p1"},
        {"id": "account-2", "username": "u2@example.com", "password": "p2"},
        {"id": "account-3", "username": "u3@example.com", "password": "p3"},
    ]
    call_log: list[str] = []

    def factory_1(u, p, account_id="", profile_index=None):
        call_log.append(f"build:{account_id}:{profile_index}")
        if account_id == "account-1":
            return _FakeZhiqiuClient(u, p, search_error=ZhiQiuCaptchaError())
        return _FakeZhiqiuClient(u, p)

    pool1 = ZhiqiuAccountPool(client_factory=factory_1, state_path=state_file)
    _, used = pool1.execute(accounts, lambda c: c.search_homepage(search="test"))
    assert used == "account-2"
    assert state_file.exists()

    # Restart a fresh pool from the same state_path: account-1 must still be quarantined!
    restarted_calls: list[str] = []

    def factory_2(u, p, account_id="", profile_index=None):
        restarted_calls.append(account_id)
        return _FakeZhiqiuClient(u, p)

    pool2 = ZhiqiuAccountPool(client_factory=factory_2, state_path=state_file)
    summary = pool2.health_summary(accounts)
    assert summary["quarantined_accounts"] == 1
    assert summary["ready_accounts"] == 2
    _, used_after_restart = pool2.execute(accounts, lambda c: c.search_homepage(search="test"))
    assert used_after_restart != "account-1"
    assert "account-1" not in restarted_calls

    # Cascade circuit breaker: >=50% accounts hitting rate limit opens global protective cool-off
    cb_pool = ZhiqiuAccountPool(
        client_factory=lambda u, p, account_id="", profile_index=None: _FakeZhiqiuClient(
            u, p, search_error=ZhiQiuRateLimitError()
        ),
        circuit_cooldown_seconds=120.0,
    )
    with pytest.raises(ZhiQiuRateLimitError):
        cb_pool.execute(accounts, lambda c: c.search_homepage(search="burst"))
    cb_summary = cb_pool.health_summary(accounts)
    assert cb_summary["circuit_open"] is True
    assert cb_summary["circuit_remaining_s"] > 0.0

    # SSRF host guard on fetch_morning_report_text
    real_client = _default_client_factory("reader", "secret", account_id="account-1")
    with pytest.raises(ZhiQiuSchemaError):
        real_client.fetch_morning_report_text("http://127.0.0.1:8088/secret.txt")
    real_client.close()


def test_zhiqiu_crawler_facade_caching_batch_and_panorama(tmp_path):
    from app.research_web.datahub.zhiqiu_client import ZhiQiuCrawler, verify_pdf_bytes

    accounts = [
        {"id": "account-1", "username": "u1@example.com", "password": "p1"},
        {"id": "account-2", "username": "u2@example.com", "password": "p2"},
        {"id": "account-3", "username": "u3@example.com", "password": "p3"},
    ]
    upstream_hits = {"expect": 0}

    def factory(u, p, account_id="", profile_index=None):
        client = _FakeZhiqiuClient(u, p)
        orig_expect = client.get_stock_expectation

        def counted_expect(code):
            upstream_hits["expect"] += 1
            return orig_expect(code)

        client.get_stock_expectation = counted_expect
        return client

    with ZhiQiuCrawler(
        accounts,
        client_factory=factory,
        state_path=tmp_path / "facade_state.json",
        cache_ttl=300.0,
    ) as crawler:
        # 1. TTL cache deduplicates repeated calls
        e1 = crawler.get_stock_expectation("600519")
        e2 = crawler.get_stock_expectation("600519")
        assert e1 == e2
        assert upstream_hits["expect"] == 1

        # 2. Bounded concurrent batch execution fans out cleanly across accounts
        batch = crawler.batch_execute(["A", "B", "C", "D"], lambda c, x: f"ok-{x}")
        assert len(batch) == 4
        assert all(item["ok"] for item in batch)
        assert [item["result"] for item in batch] == ["ok-A", "ok-B", "ok-C", "ok-D"]
        assert len({item["account_id"] for item in batch}) >= 2

        # 3. 360° stock panorama combines all sections cleanly
        pano = crawler.fetch_stock_panorama("600519.SH", limit=3)
        assert pano["stock_code"] == "600519"
        assert pano["stock_name"] == "贵州茅台"
        for key in (
            "expectation",
            "reports",
            "announcements",
            "negative_news",
            "interactions",
            "investor_relations",
            "graph",
        ):
            assert pano["sections"][key]["ok"] is True

        # 4. PDF helper verification
        check = verify_pdf_bytes(b"%PDF-1.4\nbody\n%%EOF")
        assert check["valid"] is True
        assert check["sha256"] is not None
        assert verify_pdf_bytes(b"not-a-pdf")["valid"] is False


@pytest.fixture(autouse=True)
def _default_daytime_test_env(monkeypatch):
    """Keep legacy unit tests clock-independent if run overnight; schedule tests opt out explicitly."""
    monkeypatch.setenv("ZHIQIU_ALLOW_NIGHT_ACCESS", "1")


@pytest.mark.asyncio
async def test_human_schedule_policy_quiet_hours_circadian_rhythm_and_reading_pause(
    tmp_path, monkeypatch
):
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from app.research_web.datahub.zhiqiu_client import (
        AntiScrapeConfig,
        HumanSchedulePolicy,
        ZhiQiuQuietHoursError,
    )

    monkeypatch.delenv("ZHIQIU_ALLOW_NIGHT_ACCESS", raising=False)
    tz = ZoneInfo("Asia/Shanghai")
    policy = HumanSchedulePolicy()

    # 1. Nighttime 02:15 AM -> strictly blocked, 0 login calls, next_active_at = 07:30 same day
    night_am = datetime(2026, 12, 9, 2, 15, tzinfo=tz)
    login_attempts = {"count": 0}

    def counted_factory(u, p, account_id="", profile_index=None):
        client = _FakeZhiqiuClient(u, p)
        orig_login = client.login

        def _login():
            login_attempts["count"] += 1
            return orig_login()

        client.login = _login
        return client

    accounts = [
        {"id": "account-1", "username": "u1@example.com", "password": "p1"},
        {"id": "account-2", "username": "u2@example.com", "password": "p2"},
    ]
    night_pool = ZhiqiuAccountPool(
        client_factory=counted_factory,
        schedule_policy=policy,
        now_fn=lambda: night_am,
    )
    with pytest.raises(ZhiQiuQuietHoursError) as exc_info:
        night_pool.execute(accounts, lambda c: c.search_homepage(search="茅台"))
    assert exc_info.value.code == "quiet_hours"
    assert exc_info.value.next_active_at == "2026-12-09T07:30:00+08:00"
    assert login_attempts["count"] == 0
    assert night_pool.health_summary(accounts)["quiet_hours_active"] is True

    # DataHub probe during nighttime returns degraded/quiet_hours without logging in
    store = _store_with_accounts(tmp_path, count=2)
    night_probe = await probe(connections=store, pool=night_pool)
    assert night_probe["health"] == "degraded"
    assert night_probe["failure_code"] == "quiet_hours"
    assert night_probe["next_active_at"] == "2026-12-09T07:30:00+08:00"
    assert login_attempts["count"] == 0

    # Explicit override allows emergency ad-hoc execution
    _, used = night_pool.execute(
        accounts, lambda c: c.search_homepage(search="茅台"), allow_outside_hours=True
    )
    assert used == "account-1"
    assert login_attempts["count"] == 1

    # 2. Nighttime 23:10 PM -> blocked until next day 07:30
    night_pm = datetime(2026, 12, 9, 23, 10, tzinfo=tz)
    pm_info = policy.evaluate(night_pm)
    assert pm_info["active"] is False
    assert pm_info["period"] == "quiet_night"
    assert pm_info["next_active_at"] == "2026-12-10T07:30:00+08:00"

    # 3. Intraday circadian periods & pacing/quota multipliers
    assert policy.evaluate(datetime(2026, 12, 9, 9, 45, tzinfo=tz))["period"] == "morning_session"
    lunch = policy.evaluate(datetime(2026, 12, 9, 12, 10, tzinfo=tz))
    assert lunch["period"] == "lunch_break"
    assert lunch["delay_multiplier"] == 1.8
    assert lunch["quota_scale"] == 0.6

    afternoon_dt = datetime(2026, 12, 9, 15, 0, tzinfo=tz)
    afternoon = policy.evaluate(afternoon_dt)
    assert afternoon["period"] == "afternoon_session"
    assert afternoon["delay_multiplier"] == 1.0

    evening = policy.evaluate(datetime(2026, 12, 9, 20, 15, tzinfo=tz))
    assert evening["period"] == "evening_light"
    assert evening["delay_multiplier"] == 2.0
    assert evening["quota_scale"] == 0.5

    # 4. Weekend: light mode by default, or fully quiet until Monday 07:30 when weekend_enabled=False
    saturday = datetime(2026, 12, 12, 10, 0, tzinfo=tz)
    sat_light = policy.evaluate(saturday)
    assert sat_light["active"] is True
    assert sat_light["period"] == "weekend_light"
    assert sat_light["delay_multiplier"] == 2.2
    assert sat_light["quota_scale"] == 0.45

    weekday_only = HumanSchedulePolicy(weekend_enabled=False)
    sat_blocked = weekday_only.evaluate(saturday)
    assert sat_blocked["active"] is False
    assert sat_blocked["period"] == "quiet_weekend"
    assert sat_blocked["next_active_at"] == "2026-12-14T07:30:00+08:00"

    # 5. Staggered personal shifts & post-burst reading pause rotates cleanly to fresh account
    shifts = {
        policy.evaluate(afternoon_dt, seed_key=f"account-{i}")["personal_shift"]
        for i in range(1, 7)
    }
    assert len(shifts) >= 4

    burst_cfg = AntiScrapeConfig(
        base_delay=0.01,
        min_delay=0.0,
        max_delay=0.02,
        jitter_range=0.0,
        enable_reading_pauses=True,
        burst_min_requests=2,
        burst_max_requests=2,
        reading_pause_min_seconds=30.0,
        reading_pause_max_seconds=30.0,
    )
    mgr = AntiScrapeManager(burst_cfg, profile_seed="account-1", now_fn=lambda: afternoon_dt)
    assert mgr.reading_pause_remaining() == 0.0
    mgr.after_success()
    assert mgr.reading_pause_remaining() == 0.0
    mgr.after_success()
    assert mgr.reading_pause_remaining() > 20.0


def test_zhiqiu_normalizers_preserve_stock_broker_source_tag_and_tags():
    from app.research_web.datahub.providers_zhiqiu import (
        _normalize_article_rows,
        _normalize_report_rows,
    )

    # 1. _normalize_report_rows must never stringify list-of-dicts `stock` into "[]" or quote JSON
    report_payload = {
        "reports": {
            "reports": [
                {
                    "id": "65001",
                    "title": "通化东宝胰岛素放量点评",
                    "brokerName": "东吴证券",
                    "stock": [
                        {
                            "code": "600867",
                            "name": "通化东宝",
                            "baseQuote": {"price": 9.8, "history": [9.5, 9.7, 9.8]},
                        }
                    ],
                    "createat": 1796784789000,
                },
                {
                    "id": "65002",
                    "title": "空stock列表回退first_stockcode测试",
                    "brokerName": "中金公司",
                    "stock": [],
                    "first_stockcode": "600867",
                    "first_stockname": "通化东宝",
                    "createat": 1796784789000,
                },
            ]
        }
    }
    report_rows = _normalize_report_rows(report_payload, 10)
    assert len(report_rows) == 2
    for row in report_rows:
        assert row["stock_code"] == "600867"
        assert row["stock_name"] == "通化东宝"
        assert row["stock_code"] != "[]"
        assert "baseQuote" not in str(row["stock_code"])

    # 2. _normalize_article_rows preserves broker, source_tag, tags, and entity_list_new stock_code
    article_payload = {
        "reports": {
            "reports": [
                {
                    "id": "8614499",
                    "title": "AI液冷与光模块行业跟踪",
                    "openName": "卖方研究精选",
                    "brokerName": "中信建投",
                    "remark": "卖方研究",
                    "cj_industry": "通信",
                    "entity_list_new": [
                        {"stkCode": "300308", "keyword": "中际旭创"},
                        {"stkCode": "", "keyword": "光模块"},
                        {"stkCode": "", "keyword": "液冷"},
                        {"stkCode": "", "keyword": "光模块"},  # duplicate ignored
                        {"stkCode": "", "keyword": "CPO"},
                        {"stkCode": "", "keyword": "算力"},
                        {"stkCode": "", "keyword": "超出四个标签应截断"},
                        {
                            "stkCode": "",
                            "keyword": "这是一个明显超过二十四个字符长度限制的长实体关键词名称",
                        },
                    ],
                    "createat": 1796796240000,
                    "url": "https://mp.weixin.qq.com/s/test-tags",
                    "feel": 1,
                },
                {
                    "id": "71999",
                    "title": "路演纪要",
                    "sub_type": "路演会议",
                    "first_stockcode": "600867",
                    "first_stockname": "通化东宝",
                    "hit": "核心纪要摘要",
                    "createat": 1796799676000,
                },
            ]
        }
    }
    news_rows = _normalize_article_rows(article_payload, 10, doc_type="wechat")
    first = news_rows[0]
    assert first["org"] == "卖方研究精选"
    assert first["broker"] == "中信建投"
    assert first["source_tag"] == "卖方研究"
    assert first["stock_code"] == "300308"
    assert len(first["tags"]) <= 4
    assert "光模块" in first["tags"]
    assert "液冷" in first["tags"]
    assert all(len(t) <= 24 for t in first["tags"])

    second = news_rows[1]
    assert second["source_tag"] == "路演会议"
    assert second["stock_code"] == "600867"
    assert second["stock_name"] == "通化东宝"
