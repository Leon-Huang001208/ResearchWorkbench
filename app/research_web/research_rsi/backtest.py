"""Daily historical replay of a reviewed strategy, a vehicle and a funded account."""

from calendar import monthrange
from datetime import date
from decimal import Decimal

from core.observability import get_logger

from ..store import StoreError
from .ledger import (
    amount,
    day,
    exchange,
    gap,
    identifier,
    instant,
    money,
    opening,
    post,
    quantity,
    record,
    references,
    require,
    unavailable,
)

log = get_logger(__name__)


def restriction(vehicle, event, when):
    if vehicle.get("kind") not in ("etf", "stock", "fund"):
        return "指数或未经核实的载体不可交易"
    if when < day(vehicle.get("listed_at")):
        return "尚未上市"
    if vehicle.get("delisted_at") and when >= day(vehicle["delisted_at"]):
        return "已退市"
    if (
        vehicle.get("eligible") is not True
        or event.get("eligible", True) is not True
        or (vehicle.get("eligible_from") and when < day(vehicle["eligible_from"]))
        or (vehicle.get("eligible_until") and when > day(vehicle["eligible_until"]))
    ):
        return "当日无交易资格"
    if event.get("trading_day") is not True:
        return "非交易日或日历未知"
    if event.get("suspended") is not False:
        return "停牌或状态未知"
    if event.get("limit_locked", False) is not False:
        return "涨跌停限制"
    if "volume_limit" in event and abs(quantity(event, vehicle)) > amount(event["volume_limit"]):
        return "超过可成交量"
    return ""


def _review(payload, context):
    decision = record(context, payload.get("decision_id"), "decide")
    result = decision["result"]
    require(
        result.get("decision") == "approve" and decision["actor"] == context["owner"],
        "需要用户批准回测",
        409,
    )
    version = result.get("run_id")
    latest = {}
    for row in context["records"]:
        if row["action"] in ("review", "decide") and row["result"].get("run_id") == version:
            latest[row["action"]] = row["id"]
    require(
        latest.get("decide") == decision["id"] and latest.get("review") == result["review_id"],
        "复核或批准已变更",
        409,
    )
    run = record(context, version, "reproduce")["result"]
    require(run.get("periods"), "缺少可重放的策略信号", 409)
    return version, run["periods"]


def apply(action: str, payload: dict, context: dict) -> dict:
    require(action == "backtest", "回测动作无效")
    version, periods = _review(payload, context)
    refs = references(action, payload, context)
    if refs is None:
        return {
            **unavailable(),
            "version": version,
            "theory": {"periods": periods},
            "vehicle": None,
            "account": None,
            "ledger": None,
            "differences": {},
        }
    vehicle, account, events = (payload.get(k) for k in ("vehicle", "account", "events"))
    if not isinstance(vehicle, dict) or not isinstance(account, dict):
        raise StoreError("须指定载体与账户", "rsi_account_invalid", 422)
    if not isinstance(events, list) or not 0 < len(events) <= 1500:
        raise StoreError("流水须含 1 至 1500 项事件", "rsi_account_invalid", 422)
    identifier(account.get("id"))
    symbol = identifier(vehicle.get("symbol"))
    identifier(vehicle.get("currency"))
    capital = amount(account.get("cash"), positive=True)
    book = opening(account["cash"])
    targets = {row["period"]: amount(row["target"]) for row in periods}
    signal = None
    target = Decimal(0)
    benchmark = capital
    strategy = capital
    slippage = Decimal(0)
    signals = set()
    units = None
    distributions = Decimal(0)
    marked = False
    entries = []
    previous = date.min
    today = instant(context["now"]).date()
    for event in events:
        require(isinstance(event, dict) and event.get("symbol", symbol) == symbol, "流水未匹配载体")
        when = day(event.get("date"))
        require(previous <= when <= today, "流水须按时间排序且不得使用未来数据")
        previous = when
        kind = event.get("kind")
        reason = ""
        if kind == "signal":
            month = when.isoformat()[:7]
            require(
                month in targets
                and month not in signals
                and when.day == monthrange(when.year, when.month)[1],
                "信号须对应已批准的月末决策",
            )
            signals.add(month)
            signal, target = when, targets[month]
        elif kind == "fill":
            reason = restriction(vehicle, event, when)
            if not reason and (signal is None or when <= signal):
                reason = "收盘信号最早于下一交易日执行"
            if not reason:
                size = quantity(event, vehicle)
                price = amount(event.get("price"), positive=True) * exchange(event, vehicle)
                held = book["positions"].get(symbol, 0)
                desired = (amount(book["cash"]) + held * price) * target / price
                slip = abs(size) * amount(event.get("slippage", 0)) * exchange(event, vehicle)
                cost = (amount(event.get("fee", 0)) + amount(event.get("tax", 0))) * exchange(
                    event, vehicle
                )
                if size * (desired - held) <= 0 or abs(size) > abs(desired - held):
                    reason = "成交方向或数量偏离获批目标"
                elif size + held < 0 or price * size + slip + cost > amount(book["cash"]):
                    reason = "可用资金或持仓不足"
                else:
                    book = post(book, vehicle, event)
                    slippage += slip
                    if units is None:
                        units = capital / price
        elif kind in ("mark", "fx", "fee", "dividend"):
            book = post(book, vehicle, event)
            if kind == "dividend" and units is not None:
                distributions += units * amount(event["per_share"]) * exchange(event, vehicle)
            if kind == "mark" and "index_return" in event:
                change = amount(event["index_return"], signed=True)
                require(change >= -1, "指数单期收益率不得低于 -100%")
                benchmark *= 1 + change
                strategy *= 1 + target * change
                money(benchmark)
                money(strategy)
                marked = signal is not None and when > signal
        else:
            require(False, "不支持的回测事件")
        entries.append(
            {
                "event": event,
                "target": float(target),
                "reason": reason,
                "theory_nav": money(strategy) if marked else None,
                "posted": not reason and kind != "signal",
                "ledger": book,
            }
        )
    gaps = []
    if units is None:
        gaps.append(
            gap(
                "已核对信号与可交易性",
                "没有合格成交",
                "仅保留理论序列和未成交原因",
                "补齐合格载体、交易日及实际价格",
            )
        )
    if context["mode"] == "real" and signals != set(targets):
        gaps.append(
            gap(
                "已重放所提供的决策期",
                "部分获批决策期缺少信号",
                "不能据此模拟",
                "补齐全部决策期及交易证据",
            )
        )
    if not marked:
        gaps.append(gap("已重放账户流水", "缺少指数全收益", "无法核算跟踪差额", "补齐同期指数收益"))
    holding = (
        None
        if units is None
        else units * amount(book["price"]) * amount(book["fx"]) + distributions
    )
    differences = {}
    if holding is not None:
        net = amount(book["nav"])
        fees = amount(book["fees"])
        differences = {
            "tracking": money(holding - benchmark) if marked else None,
            "exposure": money(benchmark - strategy) if marked else None,
            "execution_and_cash": money(net + fees + slippage - holding),
            "slippage": money(-slippage),
            "fees": money(-fees),
            "account_vs_theory": money(net - strategy) if marked else None,
        }
    log.info("rsi_backtest_replayed", entries=len(entries), gaps=len(gaps))
    return {
        "status": "partial" if gaps else "complete",
        "gaps": gaps,
        "version": version,
        "decision_id": payload["decision_id"],
        "evidence_refs": refs,
        "theory": {
            "periods": periods,
            "nav": money(strategy) if marked else None,
            "index_nav": money(benchmark) if marked else None,
        },
        "vehicle": {**vehicle, "nav": money(holding) if holding is not None else None},
        "account": {"id": account["id"], "cash": account["cash"], "nav": book["nav"]},
        "ledger": book,
        "entries": entries,
        "differences": differences,
    }
