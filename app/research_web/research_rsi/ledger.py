"""Deterministic CNY cash ledger shared by replay and isolated paper accounts."""

from datetime import UTC, date, datetime
from decimal import Decimal
from math import isfinite

from core.observability import get_logger

from ..store import StoreError
from .contracts import canonical

log = get_logger(__name__)


def require(condition, message, status=422):
    if not condition:
        raise StoreError(message, "rsi_account_invalid", status)


def identifier(value):
    require(
        isinstance(value, str) and 0 < len(value) <= 128 and value.strip() == value,
        "编号缺失或格式有误",
    )
    return value


def day(value):
    try:
        parsed = date.fromisoformat(value)
        require(parsed.isoformat() == value, "日期请使用 YYYY-MM-DD")
        return parsed
    except (ValueError, TypeError) as exc:
        raise StoreError("交易日期无效", "rsi_date", 422) from exc


def instant(value):
    try:
        parsed = datetime.fromisoformat(value)
        require(parsed.tzinfo is not None, "时间须含时区")
        return parsed.astimezone(UTC)
    except (TypeError, ValueError, OverflowError) as exc:
        raise StoreError("时间无效", "rsi_time", 422) from exc


def amount(value, *, positive=False, signed=False):
    require(
        type(value) in (int, float) and abs(value) <= 10**14 and isfinite(value), "金额或数量无效"
    )
    result = Decimal(str(value))
    require(result.as_tuple().exponent >= -8, "金额或数量最多八位小数")
    require((signed or result >= 0) and (not positive or result > 0), "金额或数量超出范围")
    return result


def money(value):
    require(abs(value) <= 10**14, "账本金额超过支持范围")
    return float(round(value, 8))


def record(context, key, action):
    identifier(key)
    for row in reversed(context["records"]):
        if row["id"] == key:
            require(
                row["action"] == action and row["mode"] == context["mode"],
                "引用类型或用途不符",
                409,
            )
            require(row["result"]["status"] == "complete", "前序核验未完成", 409)
            return row
    raise StoreError("未找到前序记录", "rsi_account_missing", 404)


def references(action, payload, context):
    """Only the bound reader can attest to a real statement or market event."""
    if context["mode"] == "sample":
        return []
    reader = context.get("verify_account")
    if callable(reader):
        verified = reader(action, payload, context)
        if isinstance(verified, dict):
            refs = verified.get("evidence_refs")
            body = {k: v for k, v in verified.items() if k != "evidence_refs"}
            if canonical(body) == canonical(payload) and isinstance(refs, list) and refs:
                return [identifier(ref) for ref in refs]
    log.warning("rsi_account_evidence_missing", action=action)
    return None


def gap(completed, blocked, impact, resume):
    return {"completed": completed, "blocked": blocked, "impact": impact, "resume": resume}


def unavailable():
    return {
        "status": "blocked",
        "gaps": [
            gap(
                "已检查账户资料来源",
                "缺少服务端核验的历史交易规则、流水或独立对账凭据",
                "无法据此入账或晋升",
                "接入获授权的账户与市场记录并重新核对",
            )
        ],
    }


def opening(cash):
    capital = money(amount(cash, positive=True))
    return {
        "cash": capital,
        "positions": {},
        "fees": 0,
        "settlement": 0,
        "dividends": 0,
        "fx": 1,
        "price": 0,
        "nav": capital,
        "fx_pnl": 0,
    }


def quantity(event, vehicle):
    count = event.get("quantity")
    lot = vehicle.get("lot")
    require(
        type(lot) is int
        and lot > 0
        and type(count) is int
        and 0 < abs(count) <= 10**10
        and count % lot == 0,
        "数量须为有效交易单位的整数倍",
    )
    return count


def exchange(event, vehicle):
    fx = amount(event.get("fx", 1 if vehicle["currency"] == "CNY" else None), positive=True)
    require(vehicle["currency"] != "CNY" or fx == 1, "人民币本币汇率必须为 1")
    return fx


def post(book, vehicle, event):
    """Post unadjusted prices and local-currency costs. Leave prior snapshots intact."""
    kind = event.get("kind")
    require(kind in ("fill", "mark", "dividend", "fee", "fx"), "不支持的入账事件")
    symbol = vehicle["symbol"]
    count = book["positions"].get(symbol, 0)
    cash = amount(book["cash"])
    fx = exchange(event, vehicle)
    prior_price = amount(book["price"])
    price = prior_price
    fx_pnl = amount(book["fx_pnl"], signed=True) + count * prior_price * (fx - amount(book["fx"]))
    fees = amount(book["fees"])
    dividends = amount(book["dividends"])
    if kind in ("fill", "mark"):
        require(
            event.get("adjusted", False) is False and "index_price" not in event,
            "必须使用载体未复权价格",
        )
        price = amount(event.get("price"), positive=True)
    if kind in ("fill", "fee", "dividend"):
        cost = (amount(event.get("fee", 0)) + amount(event.get("tax", 0))) * fx
        cash -= cost
        fees += cost
    if kind == "fill":
        size = quantity(event, vehicle)
        count += size
        cash -= (size * price + abs(size) * amount(event.get("slippage", 0))) * fx
    elif kind == "dividend":
        income = count * amount(event.get("per_share"), positive=True) * fx
        dividends += income
        cash += income
    require(cash >= 0 and count >= 0, "可用资金或持仓不足")
    return {
        **book,
        "cash": money(cash),
        "positions": {symbol: count} if count else {},
        "fees": money(fees),
        "dividends": money(dividends),
        "price": money(price),
        "fx": money(fx),
        "fx_pnl": money(fx_pnl),
        "nav": money(cash + count * price * fx),
    }
