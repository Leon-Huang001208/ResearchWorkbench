"""Official Zhiqiu (www.kanzhiqiu.com) API client with consistent sessions and typed errors."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
from pathlib import Path
from typing import Any, ClassVar, Self, cast
from urllib.parse import urlparse

import requests
from requests.adapters import HTTPAdapter

from .anti_scrape import AntiScrapeConfig, AntiScrapeManager
from .ejection_detector import AccountEjectionDetector, DetectionConfig
from .exceptions import (
    ZhiQiuAuthError,
    ZhiQiuCaptchaError,
    ZhiQiuError,
    ZhiQiuNetworkError,
    ZhiQiuPdfError,
    ZhiQiuQuietHoursError,
    ZhiQiuRateLimitError,
    ZhiQiuSchemaError,
    ZhiQiuSessionExpiredError,
)
from .utils import rsa_encrypt

DEFAULT_TIMEOUT = 25
SEARCH_TIMEOUT = 45
PDF_TIMEOUT = 60
DEFAULT_MAX_PDF_BYTES = 32 * 1024 * 1024


class ZhiQiuClient:
    """知丘客户端：登录、全类型检索、研报原版 PDF、公众号全文、会议纪要与 AI 问答。"""

    TARGET_BROKERS: ClassVar[dict[str, str]] = {
        "国金证券": "2",
        "申万宏源研究": "3",
        "招商证券": "4",
        "国泰海通": "7",
        "长江证券": "9",
        "光大证券": "13",
        "广发证券": "14",
        "华泰证券": "16",
        "平安证券": "21",
        "兴业证券": "24",
        "银河证券": "25",
        "中信证券": "26",
        "国信证券": "28",
        "东方证券": "29",
        "中信建投": "87",
        "中泰证券": "107",
        "国投证券": "109",
        "华福证券": "182",
        "天风证券": "193",
        "东方财富证券": "196",
        "野村东方国际": "505",
    }

    USER_AGENT: ClassVar[str] = (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    )
    BASE_URL: ClassVar[str] = "https://www.kanzhiqiu.com"

    PROMPT_CORE_VIEWPOINT: ClassVar[str] = "提取该研报的核心观点，分点列出"
    PROMPT_FOCUS_COMPANIES: ClassVar[str] = (
        "提取该研报中重点关注、推荐或分析的上市公司名称，列出股票代码和公司名称"
    )
    PROMPT_SUMMARY: ClassVar[str] = "提取该研报对{{search}}未来发展的核心预期与策略建议"

    def __init__(
        self,
        username: str,
        password: str,
        anti_scrape_config: AntiScrapeConfig | None = None,
        *,
        debug_dump_failed_login: bool = False,
        raise_on_error: bool = False,
        profile_seed: str | None = None,
        profile_index: int | None = None,
        detection_config: DetectionConfig | None = None,
    ) -> None:
        self.username = username
        self.password = password
        self.session = requests.Session()
        self.session.trust_env = False  # 禁用系统代理，避免国内站点 SSL EOF
        adapter = HTTPAdapter(pool_connections=4, pool_maxsize=8)
        self.session.mount("https://", adapter)
        self.session.mount("http://", adapter)

        self._logged_in = False
        self._debug_dump_failed_login = debug_dump_failed_login
        self._raise_on_error = raise_on_error
        self.last_error: ZhiQiuError | None = None
        self.logger = logging.getLogger(__name__)

        # 每个客户端独立持有会话绑定的流量治理与浏览器画像，避免跨账号污染
        seed = profile_seed or hashlib.sha256(username.encode()).hexdigest()[:12]
        self.anti_scrape = AntiScrapeManager(
            anti_scrape_config,
            profile_seed=seed,
            profile_index=profile_index,
        )
        self.detector = AccountEjectionDetector(detection_config)
        # 在会话默认头注入一致浏览器画像，避免任意裸请求暴露 python-requests UA 触发静默 0B 空响应
        self.session.headers.update(self.anti_scrape.get_headers())

    def close(self) -> None:
        self.session.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, exc_type: object, exc_val: object, exc_tb: object) -> None:
        self.close()

    def export_cookies(self) -> dict[str, str | None]:
        """Export current session cookies (for local 0600 session reuse without re-login)."""
        return requests.utils.dict_from_cookiejar(self.session.cookies)

    def load_cookies(self, cookies: dict[str, str]) -> bool:
        """Restore session cookies; returns True if REPORT_SESSION_COOKIE is present."""
        if not isinstance(cookies, dict) or not cookies:
            return False
        for key, value in cookies.items():
            if isinstance(key, str) and isinstance(value, str):
                self.session.cookies.set(key, value, domain="www.kanzhiqiu.com", path="/")
        self._logged_in = "REPORT_SESSION_COOKIE" in self.session.cookies
        return self._logged_in

    @staticmethod
    def _parse_retry_after(response: requests.Response) -> float | None:
        raw = response.headers.get("Retry-After")
        if not raw:
            return None
        try:
            value = float(raw.strip())
            return value if value > 0 else None
        except ValueError:
            return None

    def _classify_and_raise(
        self,
        response: requests.Response,
        *,
        payload: dict[str, Any] | None = None,
        allow_text_scan: bool = True,
        expect_json: bool = False,
    ) -> None:
        text_sample = response.text[:4000] if allow_text_scan else ""
        issue = self.detector.classify_response(
            status_code=response.status_code,
            response_text=text_sample,
            payload=payload,
            final_url=str(response.url or ""),
            location_header=str(response.headers.get("Location") or ""),
            expect_json=expect_json,
        )
        if issue == "ok":
            return
        if issue == "captcha_required":
            raise ZhiQiuCaptchaError(status_code=response.status_code)
        if issue == "rate_limited":
            raise ZhiQiuRateLimitError(
                status_code=response.status_code,
                retry_after_seconds=self._parse_retry_after(response),
            )
        if issue == "session_expired":
            self._logged_in = False
            raise ZhiQiuSessionExpiredError(status_code=response.status_code)
        if issue == "server_error":
            raise ZhiQiuNetworkError(
                f"知丘服务端异常 HTTP {response.status_code}",
                status_code=response.status_code,
            )
        if issue == "business_error":
            msg = str((payload or {}).get("message") or "知丘业务接口返回错误")
            raise ZhiQiuSchemaError(msg, status_code=response.status_code)

    def _request_json_any(
        self,
        method: str,
        path: str,
        *,
        data: dict[str, Any] | None = None,
        files: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        timeout: int = SEARCH_TIMEOUT,
        is_ai_request: bool = False,
    ) -> dict[str, Any] | list[Any]:
        if not self._logged_in:
            raise ZhiQiuSessionExpiredError("未登录，请先调用 login()")

        self.last_error = None
        self.anti_scrape.before_request(is_ai_request=is_ai_request)
        req_headers = self.anti_scrape.get_headers(
            {
                "Origin": self.BASE_URL,
                "Referer": f"{self.BASE_URL}/newweb/zqsite/",
                "X-Requested-With": "XMLHttpRequest",
                **(headers or {}),
            }
        )
        url = path if path.startswith("http") else f"{self.BASE_URL}{path}"
        try:
            response = self.session.request(
                method,
                url,
                data=data,
                files=files,
                params=params,
                headers=req_headers,
                allow_redirects=False,
                timeout=timeout,
            )
        except requests.RequestException as exc:
            self.anti_scrape.after_failure()
            err = ZhiQiuNetworkError(f"请求失败: {type(exc).__name__}")
            self.last_error = err
            raise err from exc

        try:
            if response.status_code in (301, 302, 303, 307, 308):
                self._classify_and_raise(response, allow_text_scan=False)
                raise ZhiQiuSessionExpiredError(status_code=response.status_code)

            if response.status_code != 200:
                self._classify_and_raise(response, allow_text_scan=True)
                raise ZhiQiuNetworkError(
                    f"知丘接口返回状态码 {response.status_code}",
                    status_code=response.status_code,
                )

            try:
                payload = response.json()
            except ValueError as exc:
                self._classify_and_raise(response, allow_text_scan=True, expect_json=True)
                raise ZhiQiuSchemaError("知丘响应非有效 JSON", status_code=200) from exc

            if not isinstance(payload, (dict, list)):
                raise ZhiQiuSchemaError("知丘 JSON 顶层结构异常", status_code=200)

            if isinstance(payload, dict):
                self._classify_and_raise(response, payload=payload, allow_text_scan=False)
            self.anti_scrape.after_success()
            return payload
        except ZhiQiuError as exc:
            self.anti_scrape.after_failure()
            self.last_error = exc
            raise

    def _request_json(
        self,
        method: str,
        path: str,
        *,
        data: dict[str, Any] | None = None,
        files: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        timeout: int = SEARCH_TIMEOUT,
        is_ai_request: bool = False,
    ) -> dict[str, Any]:
        payload = self._request_json_any(
            method,
            path,
            data=data,
            files=files,
            params=params,
            headers=headers,
            timeout=timeout,
            is_ai_request=is_ai_request,
        )
        if not isinstance(payload, dict):
            err = ZhiQiuSchemaError("知丘 JSON 顶层结构非对象", status_code=200)
            self.last_error = err
            raise err
        return cast(dict[str, Any], payload)

    def login(self) -> bool:
        """RSA 加密登录（严格不输出账号/密码原文，不默认写盘）。"""
        self.last_error = None
        try:
            # 1. 访问首页初始化会话 Cookie
            self.anti_scrape.before_request(is_ai_request=False)
            headers = self.anti_scrape.get_headers(
                {"Accept": "text/html,application/xhtml+xml,*/*"}
            )
            init_resp = self.session.get(
                f"{self.BASE_URL}/newreport/index.htm",
                headers=headers,
                timeout=DEFAULT_TIMEOUT,
            )
            if init_resp.status_code in (403, 429):
                self.anti_scrape.after_failure()
                self.last_error = ZhiQiuRateLimitError(
                    status_code=init_resp.status_code,
                    retry_after_seconds=self._parse_retry_after(init_resp),
                )
                if self._raise_on_error:
                    raise self.last_error
                return False
            self.anti_scrape.after_success()

            # 2. 获取 RSA 公钥
            self.anti_scrape.before_request(is_ai_request=False)
            pre_headers = self.anti_scrape.get_headers(
                {
                    "Referer": f"{self.BASE_URL}/newreport/index.htm",
                    "X-Requested-With": "XMLHttpRequest",
                }
            )
            pre_resp = self.session.post(
                f"{self.BASE_URL}/user/loginPre.json",
                headers=pre_headers,
                timeout=DEFAULT_TIMEOUT,
            )
            if pre_resp.status_code != 200 or not pre_resp.text.strip():
                self.anti_scrape.after_failure()
                self.last_error = (
                    ZhiQiuRateLimitError(status_code=pre_resp.status_code)
                    if pre_resp.status_code in (403, 429)
                    else ZhiQiuNetworkError(
                        f"loginPre.json 请求失败 (status={pre_resp.status_code})",
                        status_code=pre_resp.status_code,
                    )
                )
                if self._raise_on_error:
                    raise self.last_error
                return False

            pub_key_pem = pre_resp.text.strip()
            login_data = {
                "signonForwardAction": "/newreport/index.htm",
                "login_submit": "1",
                "enc": "rsa",
                "username": rsa_encrypt(self.username, pub_key_pem),
                "password": rsa_encrypt(self.password, pub_key_pem),
                "username_f": "",
                "password_f": "",
                "j_captcha_response": "",
                "remember_name": "1",
                "btn_submit": "买方用户email方式登录成功",
            }

            # 3. 提交登录
            self.anti_scrape.before_request(is_ai_request=False)
            post_headers = self.anti_scrape.get_headers(
                {
                    "Origin": self.BASE_URL,
                    "Referer": f"{self.BASE_URL}/newreport/index.htm",
                    "Content-Type": "application/x-www-form-urlencoded",
                }
            )
            resp = self.session.post(
                f"{self.BASE_URL}/user/login.htm",
                data=login_data,
                headers=post_headers,
                allow_redirects=True,
                timeout=DEFAULT_TIMEOUT,
            )

            if "REPORT_SESSION_COOKIE" in self.session.cookies:
                self.logger.info("知丘登录成功")
                self._logged_in = True
                self.anti_scrape.after_success()
                return True

            if self._debug_dump_failed_login:
                Path("login_failed.html").write_text(resp.text, encoding="utf-8")

            issue = self.detector.classify_response(
                status_code=resp.status_code, response_text=resp.text[:8000]
            )
            self.anti_scrape.after_failure()
            if issue == "captcha_required":
                self.last_error = ZhiQiuCaptchaError(status_code=resp.status_code)
            elif issue == "rate_limited":
                self.last_error = ZhiQiuRateLimitError(
                    status_code=resp.status_code,
                    retry_after_seconds=self._parse_retry_after(resp),
                )
            else:
                self.last_error = ZhiQiuAuthError(status_code=resp.status_code)
            self.logger.warning(
                "知丘登录失败 (code=%s status=%s)", self.last_error.code, resp.status_code
            )
            if self._raise_on_error:
                raise self.last_error
            return False
        except ZhiQiuQuietHoursError as exc:
            self.last_error = exc
            raise
        except ZhiQiuError as exc:
            self.last_error = exc
            if self._raise_on_error:
                raise
            return False
        except requests.RequestException as exc:
            self.anti_scrape.after_failure()
            self.last_error = ZhiQiuNetworkError(f"登录网络异常: {type(exc).__name__}")
            if self._raise_on_error:
                raise self.last_error from exc
            return False

    def check_login_status(self) -> dict[str, Any]:
        """检查当前会话 Cookie 是否依然有效。"""
        if "REPORT_SESSION_COOKIE" not in self.session.cookies:
            self._logged_in = False
            return {"success": False, "status_code": 401}
        try:
            self.anti_scrape.before_request(is_ai_request=False)
            headers = self.anti_scrape.get_headers(
                {"Referer": f"{self.BASE_URL}/newreport/index.htm"}
            )
            response = self.session.get(
                f"{self.BASE_URL}/newreport/newReportSearch.htm",
                headers=headers,
                allow_redirects=False,
                timeout=DEFAULT_TIMEOUT,
            )
            is_valid = (
                response.status_code == 200 and "REPORT_SESSION_COOKIE" in self.session.cookies
            )
            self._logged_in = is_valid
            if is_valid:
                self.anti_scrape.after_success()
                return {"success": True, "status_code": 200}
            self.anti_scrape.after_failure()
            return {"success": False, "status_code": response.status_code}
        except requests.RequestException as exc:
            self.anti_scrape.after_failure()
            return {"success": False, "error": type(exc).__name__}

    def search_reports(
        self,
        starttime: str,
        endtime: str,
        search: str = "",
        doccolumns: str = "3",
        brokers: str = "",
        hyperSearchField: str = "title",
    ) -> dict[str, Any] | None:
        """看研报搜索：fulltext_report_news_search.json"""
        payload = {
            "starttime": starttime,
            "endtime": endtime,
            "page": "1",
            "pageSize": "100",
            "search": search,
            "doccolumns": doccolumns,
            "brokers": brokers,
            "hyperSearchField": hyperSearchField,
            "sortByTime": "true",
            "newsDealSpecialDocColumn": "true",
            "timeOut": "200",
        }
        try:
            return self._request_json(
                "POST",
                "/newsadapter/fulltextsearch/fulltext_report_news_search.json",
                data=payload,
                headers={
                    "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
                    "Referer": f"{self.BASE_URL}/newreport/newReportSearch.htm",
                },
                timeout=SEARCH_TIMEOUT,
            )
        except ZhiQiuError:
            if self._raise_on_error:
                raise
            return None

    def search_homepage(
        self,
        search: str = "",
        date_limit: str = "",
        start_date: str = "",
        end_date: str = "",
        doc_types: str | list[str] = "REPORT",
        page: int = 1,
        page_size: int = 50,
        hyper_search_fields: str = "title",
        sort_by_time: bool = True,
        brokers: str = "",
        feel: int | None = None,
        stkcodes: str = "",
    ) -> dict[str, Any] | None:
        """首页多类型检索：fulltext_search.json

        doc_types 支持: REPORT(卖方研报), NEWS(投研公众号), ZQMEETING(智能纪要),
        CJCAST(财经快讯), CJAUTONEWS(财经新闻), IMPNEWS(重要舆情/排雷),
        EVENTNODENEWS(宏观/产业事件预警), INVESTOR(投资者关系活动记录),
        INTERACTION(交易所互动易), CONF(券商路演/会议邀请), BULLETIN(A股公告),
        HKMARKETGG(港股公告), RATINGREPORT(信用评级报告), REPORTCHART(研报图表)。
        """
        form_data: dict[str, str] = {
            "search": search,
            "page": str(page),
            "pageSize": str(page_size),
            "highlightLevel": "1",
            "boostReduction": "true",
            "hyperSearchFields": hyper_search_fields,
            "timeOut": "200",
            "sortByTime": "true" if sort_by_time else "false",
            "clickFrom": "0",
            "errorCollect": "true",
        }
        if search:
            form_data["q"] = search
        if date_limit:
            form_data["dateLimit"] = date_limit
            if date_limit == "CUSTOM":
                if start_date:
                    form_data["startDate"] = start_date
                if end_date:
                    form_data["endDate"] = end_date
        else:
            if start_date:
                form_data["startDate"] = start_date
            if end_date:
                form_data["endDate"] = end_date
        if doc_types:
            form_data["type"] = (
                ",".join(doc_types) if isinstance(doc_types, list) else str(doc_types)
            )
        if brokers:
            form_data["brokers"] = brokers
        if feel is not None:
            form_data["feel"] = str(feel)
        if stkcodes:
            form_data["stkcodes"] = stkcodes

        files = {k: (None, v) for k, v in form_data.items()}
        try:
            raw_json = self._request_json(
                "POST",
                "/newsadapter/fulltextsearch/fulltext_search.json",
                files=files,
                headers={"Referer": f"{self.BASE_URL}/newreport/newReportSearch.htm"},
                timeout=SEARCH_TIMEOUT,
            )
            return self._convert_new_format(raw_json)
        except ZhiQiuError:
            if self._raise_on_error:
                raise
            return None

    def _convert_new_format(self, new_data: dict[str, Any]) -> dict[str, Any]:
        if "reportAttachMap" in new_data or "reports" in new_data:
            reports_val = new_data.get("reports", [])
            if isinstance(reports_val, dict):
                return new_data
            return {
                "reports": {
                    "reportAttachMap": new_data.get("reportAttachMap", {}),
                    "reports": reports_val,
                }
            }
        return (
            new_data
            if "reports" in new_data
            else {"reports": {"reportAttachMap": {}, "reports": []}}
        )

    def search_homepage_all_pages(
        self,
        search: str = "",
        date_limit: str = "",
        start_date: str = "",
        end_date: str = "",
        doc_types: str | list[str] = "REPORT",
        page_size: int = 50,
        hyper_search_fields: str = "title",
        sort_by_time: bool = True,
        max_pages: int = 20,
        brokers: str = "",
    ) -> dict[str, Any]:
        """翻页抓取全部结果，完整合并所有页的 reportAttachMap 附件映射。"""
        all_reports: list[dict[str, Any]] = []
        merged_attach_map: dict[str, Any] = {}
        seen_ids: set[str] = set()
        page = 1
        consecutive_empty = 0

        while page <= max_pages:
            result = self.search_homepage(
                search=search,
                date_limit=date_limit,
                start_date=start_date,
                end_date=end_date,
                doc_types=doc_types,
                page=page,
                page_size=page_size,
                hyper_search_fields=hyper_search_fields,
                sort_by_time=sort_by_time,
                brokers=brokers,
            )
            if not result:
                break

            container = result.get("reports", {})
            reports = container.get("reports", []) if isinstance(container, dict) else []
            attach_map = container.get("reportAttachMap", {}) if isinstance(container, dict) else {}
            if isinstance(attach_map, dict):
                merged_attach_map.update(attach_map)

            if not reports:
                consecutive_empty += 1
                if consecutive_empty >= 2:
                    break
                page += 1
                continue

            consecutive_empty = 0
            has_duplicate = False
            for report in reports:
                report_id = str(
                    report.get("id") or report.get("objId") or report.get("OBJID") or ""
                ).strip()
                if not report_id:
                    continue
                if report_id in seen_ids:
                    has_duplicate = True
                    break
                seen_ids.add(report_id)
                all_reports.append(report)

            if has_duplicate or len(reports) < page_size:
                break
            page += 1

        return {"reports": {"reportAttachMap": merged_attach_map, "reports": all_reports}}

    def search_cast(
        self,
        search: str = "",
        *,
        page: int = 1,
        page_size: int = 20,
    ) -> dict[str, Any] | None:
        """财经快讯检索：/newsadapter/cjcast/fulltext_cast_search.json"""
        try:
            return self._request_json(
                "POST",
                "/newsadapter/cjcast/fulltext_cast_search.json",
                data={"search": search, "page": str(page), "pageSize": str(page_size)},
                timeout=SEARCH_TIMEOUT,
            )
        except ZhiQiuError:
            if self._raise_on_error:
                raise
            return None

    def get_news_detail(self, news_id: str) -> dict[str, Any] | None:
        """获取公众号/资讯全文：/newsadapter/cjnews/read_news.json"""
        try:
            return self._request_json(
                "POST",
                "/newsadapter/cjnews/read_news.json",
                data={"id": str(news_id)},
                headers={"Referer": self.anti_scrape.referer_rotator.get_for_news(str(news_id))},
                timeout=DEFAULT_TIMEOUT,
            )
        except ZhiQiuError:
            if self._raise_on_error:
                raise
            return None

    def get_my_rights(self) -> dict[str, Any] | None:
        """获取当前账号开通的卖方机构可读/可下载白名单权限：/user/myrights.json"""
        try:
            return self._request_json(
                "POST",
                "/user/myrights.json",
                data={},
                timeout=DEFAULT_TIMEOUT,
            )
        except ZhiQiuError:
            if self._raise_on_error:
                raise
            return None

    def get_report_detail(self, doc_id: str) -> dict[str, Any] | None:
        """获取单篇研报结构化详情（附件、页数、分析师、评级、摘要）：/newreport/detail.json"""
        try:
            return self._request_json(
                "POST",
                "/newreport/detail.json",
                data={"docid": str(doc_id)},
                headers={"Referer": f"{self.BASE_URL}/newweb/zqsite/#/reportDetail?docid={doc_id}"},
                timeout=DEFAULT_TIMEOUT,
            )
        except ZhiQiuError:
            if self._raise_on_error:
                raise
            return None

    def get_stock_expectation(self, stkcode: str) -> dict[str, Any] | None:
        """获取个股卖方一致盈利预测、目标价与评级分布：/newExpect/stock.json"""
        try:
            return self._request_json(
                "POST",
                "/newExpect/stock.json",
                data={"stkcode": str(stkcode).strip()},
                headers={
                    "Referer": f"{self.BASE_URL}/newweb/zqsite/#/stockDetail?stkcode={stkcode}"
                },
                timeout=DEFAULT_TIMEOUT,
            )
        except ZhiQiuError:
            if self._raise_on_error:
                raise
            return None

    def get_stock_graph(
        self,
        stock_name: str,
        *,
        node_type: str = "STOCK",
    ) -> dict[str, Any] | None:
        """获取个股企业知识图谱（供应商/客户/竞品/伙伴）：fetchStockByNameAndType.json"""
        try:
            return self._request_json(
                "GET",
                "/newsadapter/stock/graph/fetchStockByNameAndType.json",
                params={"stockName": str(stock_name).strip(), "type": node_type},
                timeout=DEFAULT_TIMEOUT,
            )
        except ZhiQiuError:
            if self._raise_on_error:
                raise
            return None

    def get_hot_product_stocks(
        self,
        product_name: str,
        *,
        page_size: int = 20,
    ) -> dict[str, Any] | None:
        """按产业链产品名称查询关联上市公司：/newstocktree/getHotProRelationStock.json"""
        try:
            return self._request_json(
                "POST",
                "/newstocktree/getHotProRelationStock.json",
                data={"name": str(product_name).strip(), "pageSize": str(page_size)},
                timeout=DEFAULT_TIMEOUT,
            )
        except ZhiQiuError:
            if self._raise_on_error:
                raise
            return None

    def get_hot_products_rank(
        self,
        *,
        day: int = 1,
        page_size: int = 20,
    ) -> dict[str, Any] | None:
        """获取热门产品/产业链热度榜单：/newbigdata/mostreadStats.json"""
        try:
            return self._request_json(
                "POST",
                "/newbigdata/mostreadStats.json",
                data={"day": str(day), "pageSize": str(page_size), "type": "hotproducts"},
                timeout=DEFAULT_TIMEOUT,
            )
        except ZhiQiuError:
            if self._raise_on_error:
                raise
            return None

    def search_charts(
        self,
        query: str,
        *,
        size: int = 10,
    ) -> dict[str, Any] | None:
        """研报图表语义检索：/semantics/chartSearch.json"""
        try:
            return self._request_json(
                "POST",
                "/semantics/chartSearch.json",
                data={"query": str(query).strip(), "size": str(size)},
                timeout=SEARCH_TIMEOUT,
                is_ai_request=True,
            )
        except ZhiQiuError:
            if self._raise_on_error:
                raise
            return None

    def search_comments(
        self,
        search: str = "",
        *,
        page: int = 1,
        page_size: int = 20,
    ) -> dict[str, Any] | None:
        """卖方点评/观点流检索：/newsadapter/fulltextsearch/new_fulltext_search.json?type=COMMENT"""
        payload: dict[str, str] = {"page": str(page), "pageSize": str(page_size)}
        if search:
            payload["query"] = search
            payload["search"] = search
        try:
            return self._request_json(
                "POST",
                "/newsadapter/fulltextsearch/new_fulltext_search.json",
                params={"type": "COMMENT"},
                data=payload,
                timeout=SEARCH_TIMEOUT,
            )
        except ZhiQiuError:
            if self._raise_on_error:
                raise
            return None

    def search_announcements(
        self,
        stkcode: str = "",
        *,
        search: str = "",
        market: str = "A",
        date_limit: str = "DATE_LIMIT_YEAR",
        page: int = 1,
        page_size: int = 20,
    ) -> dict[str, Any] | None:
        """A股/港股公司公告检索（支持按个股代码专项查或全文检索）。"""
        market_norm = market.strip().upper()
        if stkcode and market_norm != "HK":
            data: dict[str, str] = {
                "stkcode": stkcode.strip(),
                "page": str(page),
                "pageSize": str(page_size),
            }
            if date_limit:
                data["dateLimit"] = date_limit
            if search:
                data["search"] = search
            try:
                return self._request_json(
                    "POST",
                    "/newsadapter/cjgg/fulltext_cjgg_search.json",
                    data=data,
                    timeout=SEARCH_TIMEOUT,
                )
            except ZhiQiuError:
                if self._raise_on_error:
                    raise
                return None

        doc_type = "HKMARKETGG" if market_norm == "HK" else "BULLETIN"
        return self.search_homepage(
            search=search or stkcode,
            doc_types=doc_type,
            page=page,
            page_size=page_size,
            stkcodes=stkcode,
        )

    def search_interactions(
        self,
        stkcode: str = "",
        *,
        entity: str = "",
        search: str = "",
        date_limit: str = "DATE_LIMIT_YEAR",
        page: int = 1,
        page_size: int = 20,
    ) -> dict[str, Any] | None:
        """上证e互动/深交所互动易问答检索。"""
        if stkcode:
            data: dict[str, str] = {
                "stkcode": stkcode.strip(),
                "page": str(page),
                "pageSize": str(page_size),
            }
            if entity:
                data["entity"] = entity.strip()
            if date_limit:
                data["dateLimit"] = date_limit
            if search:
                data["search"] = search
            try:
                return self._request_json(
                    "POST",
                    "/newsadapter/interaction/fulltext_interaction_search.json",
                    data=data,
                    timeout=SEARCH_TIMEOUT,
                )
            except ZhiQiuError:
                if self._raise_on_error:
                    raise
                return None
        return self.search_homepage(
            search=search or entity,
            doc_types="INTERACTION",
            page=page,
            page_size=page_size,
        )

    def search_investor_relations(
        self,
        stkcode: str = "",
        *,
        entity: str = "",
        search: str = "",
        page: int = 1,
        page_size: int = 20,
    ) -> dict[str, Any] | None:
        """投资者关系活动记录表检索（含调研记录 PDF 附件线索）。"""
        if stkcode:
            data: dict[str, str] = {
                "stkcode": stkcode.strip(),
                "page": str(page),
                "pageSize": str(page_size),
            }
            if entity:
                data["entity"] = entity.strip()
            try:
                resp = self._request_json(
                    "POST",
                    "/newsadapter/investor/fulltext_investor_search.json",
                    data=data,
                    timeout=SEARCH_TIMEOUT,
                )
                if resp.get("investorList"):
                    return resp
            except ZhiQiuError:
                if self._raise_on_error:
                    raise
                return None
        return self.search_homepage(
            search=search or entity or stkcode,
            doc_types="INVESTOR",
            page=page,
            page_size=page_size,
            stkcodes=stkcode,
        )

    def search_conferences(
        self,
        stkcode: str = "",
        *,
        entity: str = "",
        search: str = "",
        date_limit: str = "DATE_LIMIT_YEAR",
        page: int = 1,
        page_size: int = 20,
    ) -> dict[str, Any] | None:
        """券商路演/电话会议邀请检索。"""
        if stkcode:
            data: dict[str, str] = {
                "stkcode": stkcode.strip(),
                "page": str(page),
                "pageSize": str(page_size),
            }
            if entity:
                data["entity"] = entity.strip()
            if date_limit:
                data["dateLimit"] = date_limit
            try:
                resp = self._request_json(
                    "POST",
                    "/newsadapter/conf/fulltext_conf_search.json",
                    data=data,
                    timeout=SEARCH_TIMEOUT,
                )
                if resp.get("confList"):
                    return resp
            except ZhiQiuError:
                if self._raise_on_error:
                    raise
                return None
        return self.search_homepage(
            search=search or entity or stkcode,
            doc_types="CONF",
            page=page,
            page_size=page_size,
            stkcodes=stkcode,
        )

    def get_conference_calendar(
        self,
        start_date: str = "",
        *,
        page: int = 1,
        page_size: int = 20,
    ) -> dict[str, Any] | None:
        """券商路演/电话会议日历：/newsadapter/conf/fulltext_conf_calendar.json"""
        data: dict[str, str] = {"page": str(page), "pageSize": str(page_size)}
        if start_date:
            data["startDateStr"] = start_date.strip()
        try:
            return self._request_json(
                "POST",
                "/newsadapter/conf/fulltext_conf_calendar.json",
                data=data,
                timeout=DEFAULT_TIMEOUT,
            )
        except ZhiQiuError:
            if self._raise_on_error:
                raise
            return None

    def get_morning_reports(
        self,
        *,
        page: int = 1,
        page_size: int = 10,
    ) -> dict[str, Any] | None:
        """获取每日晨会集萃列表（含文本直链）：/newreport/findMorningReports.json"""
        try:
            return self._request_json(
                "POST",
                "/newreport/findMorningReports.json",
                data={"page": str(page), "pageSize": str(page_size)},
                timeout=DEFAULT_TIMEOUT,
            )
        except ZhiQiuError:
            if self._raise_on_error:
                raise
            return None

    def get_concept_daily_list(
        self,
        *,
        page: int = 1,
        page_size: int = 10,
    ) -> dict[str, Any] | None:
        """获取热门概念深度投研日报列表：/semantics/findConceptDailyList.json"""
        try:
            return self._request_json(
                "POST",
                "/semantics/findConceptDailyList.json",
                data={"page": str(page), "pageSize": str(page_size)},
                timeout=DEFAULT_TIMEOUT,
            )
        except ZhiQiuError:
            if self._raise_on_error:
                raise
            return None

    def get_concept_daily_detail(self, daily_id: str | int) -> dict[str, Any] | None:
        """获取单篇热门概念深度日报全文：/semantics/findConceptDaily.json"""
        try:
            return self._request_json(
                "POST",
                "/semantics/findConceptDaily.json",
                data={"id": str(daily_id)},
                timeout=DEFAULT_TIMEOUT,
            )
        except ZhiQiuError:
            if self._raise_on_error:
                raise
            return None

    def get_analyst_cover_stocks(
        self,
        analyst_id: str | int,
        *,
        page: int = 1,
        rows: int = 20,
    ) -> dict[str, Any] | None:
        """获取分析师档案与研究覆盖股票（含 EPS/PE 预测）：/newAnalyst/coverStocks.json"""
        try:
            return self._request_json(
                "POST",
                "/newAnalyst/coverStocks.json",
                data={"analystId": str(analyst_id), "page": str(page), "rows": str(rows)},
                headers={
                    "Referer": f"{self.BASE_URL}/newweb/zqsite/#/analystDetail?analystId={analyst_id}"
                },
                timeout=DEFAULT_TIMEOUT,
            )
        except ZhiQiuError:
            if self._raise_on_error:
                raise
            return None

    def get_analyst_cover_reports(
        self,
        analyst_id: str | int,
        *,
        page: int = 1,
        rows: int = 20,
    ) -> dict[str, Any] | None:
        """获取分析师覆盖历史研报列表：/newAnalyst/coverReport.json"""
        try:
            return self._request_json(
                "POST",
                "/newAnalyst/coverReport.json",
                data={"analystId": str(analyst_id), "page": str(page), "rows": str(rows)},
                headers={
                    "Referer": f"{self.BASE_URL}/newweb/zqsite/#/analystDetail?analystId={analyst_id}"
                },
                timeout=DEFAULT_TIMEOUT,
            )
        except ZhiQiuError:
            if self._raise_on_error:
                raise
            return None

    def get_news_focus(
        self,
        *,
        page: int = 1,
        page_size: int = 10,
    ) -> dict[str, Any] | None:
        """获取每日焦点资讯：/newsadapter/cjnews/newsFocus.json"""
        try:
            return self._request_json(
                "POST",
                "/newsadapter/cjnews/newsFocus.json",
                data={"page": str(page), "pageSize": str(page_size)},
                timeout=DEFAULT_TIMEOUT,
            )
        except ZhiQiuError:
            if self._raise_on_error:
                raise
            return None

    def get_viewpoint_news(
        self,
        *,
        page: int = 1,
        page_size: int = 10,
    ) -> dict[str, Any] | None:
        """获取每日晨报汇总观点：/shared/viewpointNews.json"""
        try:
            return self._request_json(
                "POST",
                "/shared/viewpointNews.json",
                data={"page": str(page), "pageSize": str(page_size)},
                timeout=DEFAULT_TIMEOUT,
            )
        except ZhiQiuError:
            if self._raise_on_error:
                raise
            return None

    def get_hot_search(self) -> dict[str, Any] | None:
        """获取全站热搜词榜：/cached/getHotSearch.json"""
        try:
            return self._request_json(
                "POST", "/cached/getHotSearch.json", data={}, timeout=DEFAULT_TIMEOUT
            )
        except ZhiQiuError:
            if self._raise_on_error:
                raise
            return None

    def get_hot_questions(self) -> dict[str, Any] | None:
        """获取知丘 AI 热点投研问题：/semantics/hotQuestions.json"""
        try:
            return self._request_json(
                "POST", "/semantics/hotQuestions.json", data={}, timeout=DEFAULT_TIMEOUT
            )
        except ZhiQiuError:
            if self._raise_on_error:
                raise
            return None

    def get_industries(self) -> dict[str, Any] | None:
        """获取知丘行业分类字典：/report/industries.json"""
        try:
            return self._request_json(
                "POST", "/report/industries.json", data={}, timeout=DEFAULT_TIMEOUT
            )
        except ZhiQiuError:
            if self._raise_on_error:
                raise
            return None

    def get_sectors(self) -> dict[str, Any] | None:
        """获取知丘研报栏目字典：/sector/sectors.json"""
        try:
            return self._request_json(
                "POST", "/sector/sectors.json", data={}, timeout=DEFAULT_TIMEOUT
            )
        except ZhiQiuError:
            if self._raise_on_error:
                raise
            return None

    def get_stock_quotes_close(
        self,
        stkcode: str,
        *,
        start: str = "0",
        end: str = "0",
        fq: str = "forward",
    ) -> list[Any] | None:
        """获取个股复权收盘价序列：/websocket/dq/stock_quotes_close.json"""
        try:
            payload = self._request_json_any(
                "POST",
                "/websocket/dq/stock_quotes_close.json",
                data={"stkcode": str(stkcode).strip(), "start": start, "end": end, "fq": fq},
                timeout=DEFAULT_TIMEOUT,
            )
            return payload if isinstance(payload, list) else []
        except ZhiQiuError:
            if self._raise_on_error:
                raise
            return None

    def get_meeting_detail(self, obj_id: str) -> dict[str, Any] | None:
        """获取会议纪要详情（含完整纪要、问答、发言人拆分与关联标的）。"""
        files = {"id": (None, str(obj_id)), "exData": (None, "true")}
        try:
            return self._request_json(
                "POST",
                "/meeting/getMeetingDetail.json",
                files=files,
                headers={"Referer": self.anti_scrape.referer_rotator.get_for_meeting(str(obj_id))},
                timeout=DEFAULT_TIMEOUT,
            )
        except ZhiQiuError:
            if self._raise_on_error:
                raise
            return None

    def download_pdf_bytes(
        self,
        obj_id: str,
        *,
        max_bytes: int = DEFAULT_MAX_PDF_BYTES,
    ) -> bytes:
        """单遍流式下载原版 PDF 字节并校验 %PDF 文件头与体积上限。"""
        if not self._logged_in:
            raise ZhiQiuSessionExpiredError("未登录，请先调用 login()")

        self.last_error = None
        download_urls = (
            f"{self.BASE_URL}/imageserver/report/download.htm?id={obj_id}",
            f"{self.BASE_URL}/newsadapter/download/reportAttach.htm?objId={obj_id}",
            f"{self.BASE_URL}/newweb/zqpdf/downloadPdf.json?fileid={obj_id}",
        )

        last_err: ZhiQiuError = ZhiQiuPdfError(
            "所有 PDF 下载地址均失败", code="pdf_download_failed"
        )
        for download_url in download_urls:
            self.anti_scrape.before_request(is_ai_request=False)
            headers = self.anti_scrape.get_headers(
                {"Accept": "application/pdf,*/*"},
                obj_id=str(obj_id),
                is_pdf=True,
            )
            try:
                with self.session.get(
                    download_url,
                    headers=headers,
                    stream=True,
                    allow_redirects=False,
                    timeout=PDF_TIMEOUT,
                ) as resp:
                    if resp.status_code in (301, 302, 303, 307, 308):
                        self._classify_and_raise(resp, allow_text_scan=False)
                        raise ZhiQiuSessionExpiredError(status_code=resp.status_code)
                    if resp.status_code != 200:
                        self._classify_and_raise(resp, allow_text_scan=False)
                        last_err = ZhiQiuPdfError(
                            f"PDF 下载返回状态码 {resp.status_code}",
                            status_code=resp.status_code,
                        )
                        self.anti_scrape.after_failure()
                        continue

                    content_length = resp.headers.get("Content-Length")
                    if (
                        content_length
                        and content_length.isdigit()
                        and int(content_length) > max_bytes
                    ):
                        raise ZhiQiuPdfError("PDF 体积超过上限", code="response_size_limit")

                    chunks: list[bytes] = []
                    total = 0
                    header_checked = False
                    header_buf = b""
                    for chunk in resp.iter_content(chunk_size=16384):
                        if not chunk:
                            continue
                        total += len(chunk)
                        if total > max_bytes:
                            raise ZhiQiuPdfError("PDF 体积超过上限", code="response_size_limit")
                        if not header_checked:
                            header_buf += chunk
                            if len(header_buf) >= 4:
                                header_checked = True
                                if not header_buf.startswith(b"%PDF"):
                                    snippet = header_buf[:2048].decode("utf-8", errors="ignore")
                                    issue = self.detector.classify_response(
                                        status_code=200, response_text=snippet
                                    )
                                    if issue == "session_expired":
                                        self._logged_in = False
                                        raise ZhiQiuSessionExpiredError(status_code=200)
                                    if issue == "captcha_required":
                                        raise ZhiQiuCaptchaError(status_code=200)
                                    if issue == "rate_limited":
                                        raise ZhiQiuRateLimitError(status_code=200)
                                    last_err = ZhiQiuPdfError(
                                        "下载内容非有效 PDF", code="invalid_pdf"
                                    )
                                    chunks = []
                                    break
                                chunks.append(header_buf)
                                header_buf = b""
                        else:
                            chunks.append(chunk)

                    if not header_checked and header_buf:
                        last_err = ZhiQiuPdfError("下载内容非有效 PDF", code="invalid_pdf")
                        self.anti_scrape.after_failure()
                        continue

                    if chunks:
                        self.anti_scrape.after_success()
                        return b"".join(chunks)
                    self.anti_scrape.after_failure()
            except (ZhiQiuSessionExpiredError, ZhiQiuRateLimitError, ZhiQiuCaptchaError) as exc:
                self.anti_scrape.after_failure()
                self.last_error = exc
                raise
            except ZhiQiuPdfError as exc:
                self.anti_scrape.after_failure()
                self.last_error = exc
                if exc.code == "response_size_limit":
                    raise
                last_err = exc
            except requests.RequestException as exc:
                self.anti_scrape.after_failure()
                last_err = ZhiQiuNetworkError(f"PDF 下载网络异常: {type(exc).__name__}")

        self.last_error = last_err
        raise last_err

    def _stream_binary(
        self,
        url: str,
        *,
        accept: str,
        valid_magics: tuple[bytes, ...],
        error_code: str,
        error_label: str,
        max_bytes: int,
        referer: str | None = None,
    ) -> tuple[bytes, str]:
        """Single-pass streaming binary download with magic-byte verification & size guard."""
        if not self._logged_in:
            raise ZhiQiuSessionExpiredError("未登录，请先调用 login()")
        self.last_error = None
        self.anti_scrape.before_request(is_ai_request=False)
        req_headers = self.anti_scrape.get_headers(
            {
                "Accept": accept,
                "Referer": referer or f"{self.BASE_URL}/newweb/zqsite/",
            }
        )
        try:
            with self.session.get(
                url,
                headers=req_headers,
                stream=True,
                allow_redirects=False,
                timeout=PDF_TIMEOUT,
            ) as resp:
                if resp.status_code in (301, 302, 303, 307, 308):
                    self._classify_and_raise(resp, allow_text_scan=False)
                    raise ZhiQiuSessionExpiredError(status_code=resp.status_code)
                if resp.status_code != 200:
                    self._classify_and_raise(resp, allow_text_scan=False)
                    raise ZhiQiuPdfError(
                        f"{error_label}返回状态码 {resp.status_code}",
                        code=error_code,
                        status_code=resp.status_code,
                    )
                content_length = resp.headers.get("Content-Length")
                if content_length and content_length.isdigit() and int(content_length) > max_bytes:
                    raise ZhiQiuPdfError(f"{error_label}体积超过上限", code="response_size_limit")

                chunks: list[bytes] = []
                total = 0
                header_checked = False
                header_buf = b""
                max_magic = max(len(m) for m in valid_magics)
                for chunk in resp.iter_content(chunk_size=16384):
                    if not chunk:
                        continue
                    total += len(chunk)
                    if total > max_bytes:
                        raise ZhiQiuPdfError(
                            f"{error_label}体积超过上限", code="response_size_limit"
                        )
                    if not header_checked:
                        header_buf += chunk
                        if len(header_buf) >= max_magic:
                            header_checked = True
                            if not any(header_buf.startswith(m) for m in valid_magics):
                                snippet = header_buf[:2048].decode("utf-8", errors="ignore")
                                issue = self.detector.classify_response(
                                    status_code=200, response_text=snippet
                                )
                                if issue == "session_expired":
                                    self._logged_in = False
                                    raise ZhiQiuSessionExpiredError(status_code=200)
                                if issue == "captcha_required":
                                    raise ZhiQiuCaptchaError(status_code=200)
                                if issue == "rate_limited":
                                    raise ZhiQiuRateLimitError(status_code=200)
                                raise ZhiQiuPdfError(
                                    f"下载内容非有效{error_label}", code=error_code
                                )
                            chunks.append(header_buf)
                            header_buf = b""
                    else:
                        chunks.append(chunk)

                if not header_checked:
                    if not any(header_buf.startswith(m) for m in valid_magics):
                        raise ZhiQiuPdfError(f"下载内容非有效{error_label}", code=error_code)
                    chunks.append(header_buf)

                data = b"".join(chunks)
                if not data:
                    raise ZhiQiuPdfError(f"{error_label}为空响应", code=error_code)
                self.anti_scrape.after_success()
                mime = str(resp.headers.get("Content-Type") or "").split(";")[0].strip()
                return data, mime
        except ZhiQiuError as exc:
            self.anti_scrape.after_failure()
            self.last_error = exc
            raise
        except requests.RequestException as exc:
            self.anti_scrape.after_failure()
            err = ZhiQiuNetworkError(f"{error_label}网络异常: {type(exc).__name__}")
            self.last_error = err
            raise err from exc

    def download_chart_image_bytes(
        self,
        pic_id: str,
        *,
        doc_id: str = "",
        max_bytes: int = 8 * 1024 * 1024,
    ) -> tuple[bytes, str]:
        """流式下载研报图表高清原图（PNG/JPEG/GIF/WebP 魔数校验）。"""
        url = (
            f"{self.BASE_URL}/newsadapter/uploader/download.htm"
            f"?loadType=chartpicture&id={pic_id}&docId={doc_id}"
        )
        data, mime = self._stream_binary(
            url,
            accept="image/png,image/jpeg,image/webp,image/*,*/*",
            valid_magics=(b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff", b"GIF8", b"RIFF"),
            error_code="invalid_chart_image",
            error_label="研报图表图片",
            max_bytes=max_bytes,
        )
        if not mime:
            mime = "image/png" if data.startswith(b"\x89PNG") else "image/jpeg"
        return data, mime

    def download_chart_excel_bytes(
        self,
        pic_id: str,
        *,
        max_bytes: int = 8 * 1024 * 1024,
    ) -> tuple[bytes, str]:
        """流式下载研报图表对应的原始 Excel（.xlsx/.xls）数据表。"""
        url = f"{self.BASE_URL}/chart/downloadExcel.htm?id={pic_id}"
        data, mime = self._stream_binary(
            url,
            accept="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet,*/*",
            valid_magics=(b"PK\x03\x04", b"\xd0\xcf\x11\xe0"),
            error_code="invalid_chart_excel",
            error_label="研报图表Excel",
            max_bytes=max_bytes,
        )
        if not mime:
            mime = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        return data, mime

    def download_investor_pdf_bytes(
        self,
        att_id: str,
        *,
        obj_id: str = "",
        max_bytes: int = DEFAULT_MAX_PDF_BYTES,
    ) -> bytes:
        """流式下载投资者关系活动记录表原版 PDF。"""
        target_obj = obj_id or att_id
        url = f"{self.BASE_URL}/imageserver/invrela/download.htm?id={att_id}&objid={target_obj}"
        data, _ = self._stream_binary(
            url,
            accept="application/pdf,*/*",
            valid_magics=(b"%PDF",),
            error_code="invalid_pdf",
            error_label="投资者关系PDF",
            max_bytes=max_bytes,
        )
        return data

    def fetch_morning_report_text(
        self,
        txt_url: str,
        *,
        max_bytes: int = 2 * 1024 * 1024,
    ) -> str:
        """安全拉取每日晨会集萃全文文本（严格主机白名单防止 SSRF）。"""
        parsed = urlparse(str(txt_url).strip())
        host = (parsed.hostname or "").lower()
        allowed_suffixes = ("kanzhiqiu.com", "kanyanbao.com", "bcebos.com")
        if parsed.scheme not in ("http", "https") or not any(
            host == suffix or host.endswith(f".{suffix}") for suffix in allowed_suffixes
        ):
            raise ZhiQiuSchemaError("晨会文本链接不在允许域名白名单内")

        self.anti_scrape.before_request(is_ai_request=False)
        headers = {"User-Agent": self.anti_scrape.profile.user_agent, "Accept": "text/plain,*/*"}
        try:
            with self.session.get(
                txt_url,
                headers=headers,
                stream=True,
                allow_redirects=False,
                timeout=DEFAULT_TIMEOUT,
            ) as resp:
                if resp.status_code != 200:
                    raise ZhiQiuNetworkError(
                        f"晨会正文拉取失败 HTTP {resp.status_code}",
                        status_code=resp.status_code,
                    )
                chunks: list[bytes] = []
                total = 0
                for chunk in resp.iter_content(chunk_size=16384):
                    if not chunk:
                        continue
                    total += len(chunk)
                    if total > max_bytes:
                        raise ZhiQiuPdfError("晨会正文超过大小上限", code="response_size_limit")
                    chunks.append(chunk)
                raw = b"".join(chunks)
                self.anti_scrape.after_success()
                for enc in ("utf-8-sig", "utf-8", "gb18030"):
                    try:
                        return raw.decode(enc).strip()
                    except UnicodeDecodeError:
                        continue
                return raw.decode("utf-8", errors="replace").strip()
        except ZhiQiuError:
            self.anti_scrape.after_failure()
            raise
        except requests.RequestException as exc:
            self.anti_scrape.after_failure()
            raise ZhiQiuNetworkError(f"晨会正文网络异常: {type(exc).__name__}") from exc

    def download_pdf(
        self,
        obj_id: str,
        save_path: str,
        *,
        max_bytes: int = DEFAULT_MAX_PDF_BYTES,
    ) -> bool:
        """原子写入原版 PDF 到本地路径（使用 .part 临时文件 + os.replace）。"""
        target = Path(save_path)
        if target.exists() and target.stat().st_size > 4:
            return True
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            pdf_bytes = self.download_pdf_bytes(obj_id, max_bytes=max_bytes)
            tmp_path = target.with_suffix(target.suffix + ".part")
            tmp_path.write_bytes(pdf_bytes)
            os.replace(tmp_path, target)
            return True
        except ZhiQiuQuietHoursError as exc:
            self.last_error = exc
            raise
        except ZhiQiuError as exc:
            self.last_error = exc
            if self._raise_on_error:
                raise
            return False

    def docqa(self, obj_id: str, query: str) -> str:
        """AI 问答：流式提取研报核心观点（确保流关闭不泄漏连接）。"""
        if not self._logged_in:
            raise ZhiQiuSessionExpiredError("未登录，请先调用 login()")
        self.anti_scrape.before_request(is_ai_request=True)
        headers = self.anti_scrape.get_headers(
            {
                "Accept": "text/event-stream",
                "Content-Type": "application/json; charset=UTF-8",
                "Origin": self.BASE_URL,
            },
            obj_id=str(obj_id),
            is_pdf=True,
        )
        result_parts: list[str] = []
        try:
            with self.session.post(
                f"{self.BASE_URL}/semantics/docqa.json",
                headers=headers,
                json={"query": query, "docId": str(obj_id), "docType": "REPORT", "history": []},
                stream=True,
                timeout=DEFAULT_TIMEOUT,
            ) as response:
                if response.status_code != 200:
                    self._classify_and_raise(response, allow_text_scan=False)
                    self.anti_scrape.after_failure()
                    return ""
                for raw_line in response.iter_lines(decode_unicode=True):
                    line = (
                        raw_line.decode("utf-8", errors="ignore")
                        if isinstance(raw_line, bytes)
                        else str(raw_line)
                    ).strip()
                    if not line or not line.startswith("data:"):
                        continue
                    data_str = line[5:].strip()
                    if data_str == "[DONE]":
                        break
                    try:
                        obj = json.loads(data_str)
                    except json.JSONDecodeError:
                        continue
                    if obj.get("type") == "append-text":
                        result_parts.append(str(obj.get("response", "")))
                    elif obj.get("type") == "state" and "失败" in str(obj.get("message", "")):
                        self.anti_scrape.after_failure()
                        break
                self.anti_scrape.after_success()
        except ZhiQiuError:
            self.anti_scrape.after_failure()
            if self._raise_on_error:
                raise
        except requests.RequestException:
            self.anti_scrape.after_failure()
        return "".join(result_parts)

    def extract_core_viewpoint(self, obj_id: str) -> str:
        return self.docqa(obj_id, self.PROMPT_CORE_VIEWPOINT)

    def extract_focus_companies(self, obj_id: str) -> str:
        return self.docqa(obj_id, self.PROMPT_FOCUS_COMPANIES)

    @staticmethod
    def _sanitize_filename(filename: str) -> str:
        cleaned = re.sub(r'[<>:"/\\|?*]', "_", filename)
        if len(cleaned) > 200:
            name, ext = os.path.splitext(cleaned)
            cleaned = name[:190] + ext
        return cleaned
