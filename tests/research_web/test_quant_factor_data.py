"""Unit tests for the 10th business domain `quant_factor_data` and index-enforced MySQL provider."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Any

import pytest

from app.research_web.datahub.broker import resolve
from app.research_web.datahub.catalog import build_catalog
from app.research_web.datahub.connections import MySQLConfiguration
from app.research_web.datahub.contracts import BusinessQuery
from app.research_web.datahub.domains import DOMAINS, domain
from app.research_web.datahub.providers import ProviderError
from app.research_web.datahub.providers_quant_mysql import _query_ai_scores, fetch
from app.research_web.datahub.task_contracts import (
    TASKS,
    browse_business_domains,
    business_query,
    describe_business_tool,
)


class _FakeCursor:
    def __init__(self, handler):
        self._handler = handler
        self._rows: list[dict[str, Any]] = []
        self.executed: list[tuple[str, Any]] = []

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def execute(self, sql: str, params: Any = None):
        self.executed.append((sql, params))
        self._rows = self._handler(sql, params)

    def fetchall(self):
        return list(self._rows)

    def fetchone(self):
        return self._rows[0] if self._rows else None


class _FakeConnection:
    def __init__(self, handler):
        self.cursor_obj = _FakeCursor(handler)
        self.rolled_back = False
        self.closed = False

    def cursor(self):
        return self.cursor_obj

    def rollback(self):
        self.rolled_back = True

    def close(self):
        self.closed = True


def _sample_cfg() -> MySQLConfiguration:
    return MySQLConfiguration(
        label="阿里云量化因子库",
        host="47.100.228.38",
        port=3306,
        user="huangxushen",
        charset="gbk",
        tls_mode="required_no_verify",
    )


def test_quant_factor_data_domain_tools_catalog_and_query_translation():
    assert len(DOMAINS) == 10
    quant = domain("quant_factor_data")
    assert quant.status == "credential_required"
    assert quant.tools == (
        "search_quant_factors",
        "get_quant_factor_values",
        "get_risk_model",
        "get_quant_portfolios_signals",
        "search_quant_papers",
    )
    for name in quant.tools:
        assert name in TASKS
        desc = describe_business_tool(name)
        assert desc["domain_id"] == "quant_factor_data"

    browsed = browse_business_domains()
    assert browsed["total_domains"] == 10

    _, q_fac = business_query(
        "search_quant_factors", {"request_id": "q-fac", "query": "dividend", "limit": 10}
    )
    assert q_fac.capability == "quant_factor_data"
    assert q_fac.source == "mysql"
    assert q_fac.parameters == {"dataset": "factor_catalog", "query": "dividend", "limit": 10}

    _, q_val = business_query(
        "get_quant_factor_values",
        {"request_id": "q-val", "factor_name": "Lncap", "trade_date": "2026-12-08", "limit": 20},
    )
    assert q_val.parameters["dataset"] == "factor_values"
    assert q_val.parameters["factor_name"] == "Lncap"

    _, q_cne6 = business_query(
        "get_risk_model", {"request_id": "q-cne6", "view": "exposure", "asset": "600519.SH"}
    )
    assert q_cne6.parameters["dataset"] == "cne6_risk"

    _, q_ai = business_query(
        "get_quant_portfolios_signals",
        {"request_id": "q-ai", "view": "ai_scores", "model": "score_version5", "limit": 10},
    )
    assert q_ai.source == "mysql"
    assert q_ai.parameters["dataset"] == "ai_scores"

    _, q_gold = business_query(
        "get_macro_allocation_signals",
        {"request_id": "q-gold", "view": "gold_daily", "limit": 15},
    )
    assert q_gold.source == "mysql"
    assert q_gold.parameters["dataset"] == "gold_timing"
    assert q_gold.parameters["view"] == "daily"

    _, q_paper = business_query(
        "search_quant_papers", {"request_id": "q-paper", "query": "momentum", "limit": 5}
    )
    assert q_paper.parameters["dataset"] == "quant_papers"

    catalog = build_catalog(
        environ={},
        mysql_status={
            "configured": True,
            "secret_configured": True,
            "credential_store_available": True,
        },
    )
    cap_ids = {c["id"] for c in catalog["capabilities"]}
    assert "quant_factor_data" in cap_ids

    res = resolve(
        q_fac,
        mysql_status={
            "configured": True,
            "secret_configured": True,
            "credential_store_available": True,
        },
    )
    assert res.provider_id == "mysql"


@pytest.mark.asyncio
async def test_quant_mysql_provider_all_six_datasets_and_index_guards(monkeypatch):
    def fake_handler(sql: str, params: Any):
        upper = sql.upper()
        if "SHOW GRANTS" in upper:
            return [{"Grants": "GRANT SELECT ON *.* TO `huangxushen`@`%`"}]
        if "START TRANSACTION" in upper or "SET SESSION" in upper:
            return []
        if "FROM `ASTOCK`.`FACTOR_INFO`" in upper:
            return [
                {
                    "FACTOR_ID": 3,
                    "FACTOR_NAME": "TTM_dividend_rate",
                    "DESCRIPTION": "近四季度预案股息率",
                    "DIRECTION": 1,
                    "CREATOR": "杨怡玲",
                    "MAX_TRADE_DT": dt.date(2026, 12, 8),
                    "UPDATE_TIME": dt.datetime(2026, 12, 8, 21, 41, 6),
                }
            ]
        if "FROM `ASTOCK`.`FACTOR_VALUE`" in upper:
            assert "FACTOR_ID = %S" in upper and "TRADE_DT" in upper
            return [
                {
                    "TRADE_DT": dt.date(2026, 12, 8),
                    "S_INFO_WINDCODE": "600519.SH",
                    "FACTOR_ID": 3,
                    "FACTOR_VALUE": Decimal("0.0425"),
                }
            ]
        if "FROM `HYSC_CNE6_RISKFAC`.`FACTOR_EXPOSURE`" in upper:
            if "MAX(TRADE_DT)" in upper:
                return [{"max_dt": "20261207"}]
            assert "20261207" in (params or [])
            return [{"trade_dt": "20261207", "stock_code": "600519.SH", "size": 2.41, "beta": 0.78}]
        if "FROM `DEEPLEARNING`.`SCORE_VERSION5`" in upper:
            if "MAX(TRADE_DT)" in upper:
                return [{"max_dt": dt.date(2026, 12, 8)}]
            return [
                {
                    "TRADE_DT": dt.date(2026, 12, 8),
                    "S_INFO_WINDCODE": "600519.SH",
                    "FACTOR_VALUE": Decimal("1.8821"),
                }
            ]
        if "FROM `GOLDTIMING`.`SIGNAL_DAILY`" in upper:
            return [
                {
                    "bar_date": dt.date(2026, 12, 8),
                    "bottom_rebound": 1,
                    "fused_signal": 1,
                }
            ]
        if "FROM `QUANT_PAPER`.`PAPERS`" in upper:
            return [
                {
                    "paper_id": "2201-00223-v1",
                    "title": "Factor Momentum Everywhere",
                    "title_zh": "无处不在的因子动量",
                    "authors": "Ehsani, Linnainmaa",
                    "publication_date": dt.date(2025, 6, 1),
                    "citation_count": 420,
                }
            ]
        return []

    monkeypatch.setattr(
        "app.research_web.datahub.providers_quant_mysql._connect",
        lambda cfg, pwd: _FakeConnection(fake_handler),
    )

    cfg = _sample_cfg()

    r_cat = await fetch(
        BusinessQuery(
            capability="quant_factor_data",
            source="mysql",
            parameters={"dataset": "factor_catalog", "query": "dividend"},
        ),
        cfg,
        "pw",
    )
    assert r_cat.status == "complete"
    assert r_cat.rows[0]["FACTOR_NAME"] == "TTM_dividend_rate"

    # Factor values auto-resolves factor_name -> FACTOR_ID and binds MAX_TRADE_DT on PRIMARY index
    r_val = await fetch(
        BusinessQuery(
            capability="quant_factor_data",
            source="mysql",
            parameters={"dataset": "factor_values", "factor_name": "TTM_dividend_rate"},
        ),
        cfg,
        "pw",
    )
    assert r_val.rows[0]["FACTOR_VALUE"] == "0.0425"
    assert r_val.rows[0]["FACTOR_NAME"] == "TTM_dividend_rate"
    assert r_val.metadata["effective_trade_date"] == "2026-12-08"

    # CNE6 exposure normalizes ISO date to YYYYMMDD
    r_cne6 = await fetch(
        BusinessQuery(
            capability="quant_factor_data",
            source="mysql",
            parameters={
                "dataset": "cne6_risk",
                "view": "exposure",
                "asset": "600519.SH",
                "trade_date": "2026-12-07",
            },
        ),
        cfg,
        "pw",
    )
    assert r_cne6.rows[0]["size"] == 2.41

    r_ai = await fetch(
        BusinessQuery(
            capability="quant_factor_data",
            source="mysql",
            parameters={"dataset": "ai_scores", "model": "score_version5", "limit": 5},
        ),
        cfg,
        "pw",
    )
    assert r_ai.rows[0]["model"] == "score_version5"
    assert r_ai.rows[0]["FACTOR_VALUE"] == "1.8821"

    r_gold = await fetch(
        BusinessQuery(
            capability="quant_factor_data",
            source="mysql",
            parameters={"dataset": "gold_timing", "view": "daily", "limit": 10},
        ),
        cfg,
        "pw",
    )
    assert r_gold.rows[0]["fused_signal"] == 1

    r_paper = await fetch(
        BusinessQuery(
            capability="quant_factor_data",
            source="mysql",
            parameters={"dataset": "quant_papers", "query": "Momentum", "limit": 5},
        ),
        cfg,
        "pw",
    )
    assert r_paper.rows[0]["paper_id"] == "2201-00223-v1"

    # Rejects missing factor identifier on 7.39B-row table & unsupported model
    with pytest.raises(ProviderError, match="factor_identifier_required"):
        await fetch(
            BusinessQuery(
                capability="quant_factor_data",
                source="mysql",
                parameters={"dataset": "factor_values"},
            ),
            cfg,
            "pw",
        )
    with pytest.raises(ProviderError, match="unsupported_model"):
        await fetch(
            BusinessQuery(
                capability="quant_factor_data",
                source="mysql",
                parameters={"dataset": "ai_scores", "model": "drop_table_evil"},
            ),
            cfg,
            "pw",
        )


def test_score_hk_binds_wind_code_only_for_padded_hk_assets():
    for model, asset, expected in (
        ("score_hk", "00700.HK", "0700.HK"),
        ("score_hk", "09988.hk", "9988.HK"),
        ("score_hk", "0700.HK", "0700.HK"),
        ("score_hk", "89988.HK", "89988.HK"),
        ("score_version5", "00700.HK", "00700.HK"),
        ("score_version5", "000001.SZ", "000001.SZ"),
    ):
        cursor = _FakeCursor(lambda sql, params: [])
        _query_ai_scores(cursor, {"model": model, "asset": asset, "trade_date": "20260923"})
        sql, params = cursor.executed[0]
        assert "S_INFO_WINDCODE = %s" in sql
        assert params[:2] == ["2026-09-23", expected]


def test_scores_missing_column_is_a_schema_failure():
    from pymysql.err import OperationalError

    def missing_column(sql, params):
        if "MAX(TRADE_DT)" in sql:
            return [{"max_dt": "2026-12-16"}]
        raise OperationalError(1054, "Unknown column 'FACTOR_VALUE'")

    with pytest.raises(ProviderError, match="^vendor_schema_invalid$"):
        _query_ai_scores(_FakeCursor(missing_column), {"model": "scores"})

    def unrelated_error(sql, params):
        raise OperationalError(2013, "connection lost")

    with pytest.raises(OperationalError, match="connection lost"):
        _query_ai_scores(
            _FakeCursor(unrelated_error), {"model": "scores", "trade_date": "20261216"}
        )


def test_scores_missing_table_is_a_schema_failure():
    from pymysql.err import ProgrammingError

    def missing_table(sql, params):
        raise ProgrammingError(1146, "Table does not exist")

    with pytest.raises(ProviderError, match="^vendor_schema_invalid$"):
        _query_ai_scores(_FakeCursor(missing_table), {"model": "score_v4"})
