"""DataHub adapters for the signed-in user's installed read-only financial tools."""

import asyncio
import hashlib
import json
import os
import re
import shutil
from pathlib import Path

from core.observability import get_logger

from .desk_sources import _clean
from .external_sources import local_research_allowed, readable_endpoints
from .providers import MAX_RESPONSE_BYTES, ProviderError, Result

log = get_logger(__name__)
IFIND = {
    "stock": "search_stocks get_stock_summary get_stock_info get_stock_performance get_stock_shareholders get_stock_financials get_risk_indicators get_stock_events get_esg_data stock_highfreq_quotes",
    "fund": "search_funds get_fund_profile get_fund_market_performance get_fund_ownership get_fund_portfolio get_fund_financials get_fund_company_info fund_highfreq_quotes",
    "edb": "search_edb get_edb_data",
    "news": "search_news search_notice search_trending_news",
    "index": "index_data sector_data index_highfreq_quotes",
    "global_stock": "search_global_stocks global_stock_profile global_stock_quotes global_stock_financial global_stock_events",
    "bond": "bond_basic_info bond_market_data bond_financial_data bond_special_data bond_highfreq_quotes",
    "future": "future_profile future_quotes",
    "market": "security_market_judge market_statistics get_security_sections",
    "enterprise": "kuaicha_tool_discover",
    "law": "case_search case_browser legal_article_search law_content_visit",
}
TV = frozenset((
    "top_gainers", "top_losers", "bollinger_scan", "rating_filter", "coin_analysis",
    "consecutive_candles_scan", "advanced_candle_pattern", "volume_breakout_scanner",
    "volume_confirmation_analysis", "smart_volume_scanner", "multi_agent_analysis",
    "egx_market_overview", "egx_sector_scan", "egx_sector_scanner", "egx_index_analysis",
    "multi_timeframe_analysis", "egx_stock_screener", "egx_trade_plan",
    "egx_fibonacci_retracement", "market_sentiment", "financial_news", "combined_analysis",
    "backtest_strategy", "compare_strategies", "walk_forward_backtest_strategy", "yahoo_price",
    "market_snapshot",
))
_HELPER_HASH = "ede50f90ede974a32fc90d7a0bcf73f6be67f3b1a36c5799b51ec4149b69792e"
_NODE = """
const {call,listTools}=require(process.argv[1]);
const {group,tool,params}=JSON.parse(require('fs').readFileSync(0,'utf8'));
(async()=>{
  const response=tool==='list_tools'?await listTools(group):await call(group,tool,params);
  if(!response.ok || response.data?.result?.isError)process.exit(2);
  const result=response.data.result;
  const body=JSON.stringify(tool==='list_tools'?result.tools.map(t=>t.name):result.content);
  if(!body || Buffer.byteLength(body)>1048576)process.exit(3);
  process.stdout.write(body);
})().catch(()=>process.exit(2));
"""
_IFIND_SLOTS = asyncio.Semaphore(2)
_TV_SLOTS = asyncio.Semaphore(2)


def local_parameters(dataset, raw):
    args = json.loads(raw or "{}")
    if not isinstance(args, dict) or set(args) - {"tool", "params"}:
        raise ProviderError("external_arguments_forbidden")
    tool, params = args.get("tool"), args.get("params", {})
    group = dataset.split("_", 1)[1]
    allowed = TV if dataset == "tradingview_market" else IFIND.get(group, "").split()
    if not isinstance(tool, str) or (tool not in allowed and tool != "list_tools"):
        raise ProviderError("external_tool_forbidden")
    if not isinstance(params, dict) or len(params) > 12 or (tool == "list_tools" and params):
        raise ProviderError("external_parameters_invalid")
    fields = {
        "query", "market", "keyword", "industry_name", "security", "time_start", "time_end",
        "time_scope", "size", "symbols", "indicators", "data_mode", "interval", "case_number",
        "law_name", "law_id", "goal", "max_length", "item", "page",
    }
    for k, v in params.items():
        if dataset.startswith("ifind_") and k not in fields:
            raise ProviderError("external_parameters_forbidden")
        if not re.fullmatch(r"[a-z][a-z_]{0,40}", k) or re.search("url|path|auth|key|token|password|secret", k.replace("keyword", "")):
            raise ProviderError("external_parameters_forbidden")
        if isinstance(v, str):
            if not re.fullmatch(r"[\w .,%&+^，。：、（）()：\-至]{1,260}", v):
                raise ProviderError("external_parameters_invalid")
        elif type(v) not in (int, float, bool) or not -1000000 <= v <= 1000000:
            raise ProviderError("external_parameters_invalid")
        if k in {"size", "limit", "page", "lookback", "max_length"} and (
            type(v) is not int or not 1 <= v <= {"lookback": 300, "max_length": 8000}.get(k, 30)
        ):
            raise ProviderError("external_parameters_invalid")
    return group, tool, params


async def _ifind(group, tool, params):
    # Only the official local helper resolves the user's credential. Do not
    # load arbitrary modules, copy the config or pass secrets in argv/env.
    path = Path.home() / ".codex/skills/ifind-finance-data/scripts/call-node.js"
    node = os.getenv("RESEARCH_NODE_BINARY") or shutil.which("node")
    if not node or not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != _HELPER_HASH:
        raise ProviderError("ifind_helper_unavailable")
    config = path.parent.parent / "config/mcp_config.json"
    if not config.is_file() or config.is_symlink() or config.stat().st_size > 16384:
        raise ProviderError("blocked_config")
    value = json.loads(config.read_text(encoding="utf-8-sig")).get("auth_token")
    if not isinstance(value, str) or not value.strip() or re.search(
        r"(?i)your[_ ]|xxxx|填入|请输入|密钥|替换|<token>", value
    ):
        raise ProviderError("blocked_config")
    async with _IFIND_SLOTS:
        start = asyncio.get_running_loop().time()
        proc = await asyncio.create_subprocess_exec(
            node, "-e", _NODE, str(path), stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
            env={"PATH": str(Path(node).parent)},
        )
        try:
            raw, _ = await proc.communicate(json.dumps({"group": group, "tool": tool, "params": params}).encode())
        finally:
            if proc.returncode is None:
                proc.kill()
                await proc.wait()
        await asyncio.sleep(max(0, 1 - (asyncio.get_running_loop().time() - start)))
        if proc.returncode or not raw or len(raw) > MAX_RESPONSE_BYTES:
            raise ProviderError("ifind_tool_unavailable")
        if value.encode() in raw:
            raise ProviderError("credential_reflection")
        return json.loads(raw)


async def _tradingview(tool, params):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    path = Path.home() / ".local/share/uv/tools/tradingview-mcp-server/bin/tradingview-mcp"
    if not path.is_file():
        raise ProviderError("tradingview_not_installed")
    async with _TV_SLOTS:
        with await asyncio.to_thread(open, os.devnull, "w") as errors:
            async with (
                stdio_client(StdioServerParameters(command=str(path)), errlog=errors) as streams,
                ClientSession(*streams) as session,
            ):
                await session.initialize()
                catalog = {t.name: t.input_schema for t in (await session.list_tools()).tools if t.name in TV}
                if tool == "list_tools":
                    return sorted(catalog)
                if tool not in catalog or set(params) - catalog[tool]["properties"].keys():
                    raise ProviderError("external_tool_forbidden")
                reply = await session.call_tool(tool, params)
                if reply.is_error:
                    raise ProviderError("tradingview_tool_unavailable")
                return [{"text": v.text} for v in reply.content if v.type == "text"]


async def local_result(query, text):
    dataset = query.parameters["dataset"]
    if (not local_research_allowed() or query.source != "ext_alphadesk" or query.as_of
            or query.purpose == "backtest" or dataset not in {e["id"] for e in readable_endpoints(query.source)}):
        raise ProviderError("data_source_unavailable")
    group, tool, params = local_parameters(dataset, query.parameters.get("arguments_json"))
    is_tv = dataset == "tradingview_market"
    provider = "TradingView MCP" if is_tv else "同花顺 iFinD MCP"
    try:
        async with asyncio.timeout(10):
            result = await (_tradingview(tool, params) if is_tv else _ifind(group, tool, params))
    except (ExceptionGroup, OSError, TimeoutError, ValueError) as exc:
        log.warning("local_finance_unavailable", dataset=dataset, error_type=type(exc).__name__)
        raise ProviderError("local_finance_unavailable") from None
    rows = []
    if tool == "list_tools":
        allowed = TV if is_tv else IFIND[group].split()
        rows = [{"tool": name, "provider": provider} for name in result if name in allowed]
    else:
        for entry in result[:40]:
            value = entry.get("text")
            if not isinstance(value, str) or not value.strip():
                continue
            try:
                value = json.loads(value)
            except ValueError:
                if re.search(r"(?i)error|failed|unauthorized|权限不足|暂无数据|无匹配", value):
                    continue
            if isinstance(value, dict):
                if (value.get("error") or value.get("success") is False
                        or value.get("code") not in (None, 0, 1, 200, "0", "1", "200")):
                    continue
                value = value.get("data", value)
            if value in (None, "", "null", "[]", "{}", [], {}):
                continue
            rows.append({"data": _clean(value, text), "sources": [{"title": f"{provider} · {tool}", "provider": provider}]})
    raw = json.dumps(rows, ensure_ascii=False, allow_nan=False).encode()
    if len(raw) > MAX_RESPONSE_BYTES:
        raise ProviderError("response_too_large")
    log.info("local_finance_query_finished", dataset=dataset, tool=tool, count=len(rows))
    return Result(provider_id=query.source, rows=rows, raw=[raw], raw_bytes=len(raw),
                  status="snapshot" if rows else "empty", pages_fetched=1,
                  source_url=f"local://research-workbench/{dataset}/{tool}",
                  limitations=["本机授权查询，按返回字段核验日期与单位。工具目录和指标搜索结果只作线索。"])
