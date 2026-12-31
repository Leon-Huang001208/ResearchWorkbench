"""Approval-bound paper journal. No broker dispatch or personal-account writes."""

import calendar
from datetime import UTC, date, datetime, timedelta
from math import isfinite
from typing import Any

from core.observability import get_logger

from . import coverage
from .backtest import restriction
from .contracts import digest
from .ledger import (
    amount,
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
from .reproduction import replay

log = get_logger(__name__)
RECEIPTS = ("fill", "settle", "cancel")
KINDS = (*RECEIPTS, "signal", "order", "pause", "mark", "dividend", "fee", "fx", "end")
TERMS = ("account", "version", "limits", "duration", "required_events", "backtest_id")


def _bound(payload, frozen):
    for key in TERMS:
        if key in payload:
            require(
                digest(payload[key]) == digest(frozen[key]), "模拟条件已变，请重新冻结审批", 409
            )


def unsettled(records, account=None) -> bool:
    """Each run owns its own outstanding receipts, even on a reused account."""
    runs = {}
    for row in records:
        result = row["result"]
        if row["action"] == "start" and (account is None or account == result["account"]):
            runs[row["id"]] = result
        elif row["action"] in ("event", "resume", "reconcile") and result.get("start_id") in runs:
            runs[result["start_id"]] = result
    return any(r["state"] != "ended" or r["pending"] or not r["reconciled"] for r in runs.values())


def _freeze(payload, context):
    backtest = record(context, payload.get("backtest_id"), "backtest")["result"]
    account = backtest["account"]
    require(
        payload.get("account") == account["id"] and payload.get("version") == backtest["version"],
        "账户或版本不符",
        409,
    )
    require(not unsettled(context["records"], account["id"]), "同一账户须先结束并核清旧模拟", 409)
    duration = payload.get("duration")
    events = payload.get("required_events")
    limits = payload.get("limits")
    require(type(duration) is int and 1 <= duration <= 3650, "请冻结 1 至 3650 天的观察期")
    require(
        isinstance(events, list)
        and events
        and all(k in KINDS and k != "end" for k in events)
        and len(set(events)) == len(events),
        "必经事件为空、重复或不受支持",
    )
    require(isinstance(limits, dict) and set(limits) == {"max_order_value"}, "须明确单笔风险限额")
    amount(limits["max_order_value"], positive=True)
    return {
        **{k: payload[k] for k in TERMS},
        "state": "frozen",
        "vehicle": backtest["vehicle"],
        "ledger": opening(account["cash"]),
        "pending": [],
        "differences": {},
        "status": "complete",
        "gaps": [],
    }


def _authorize(action, payload, context):
    now = instant(context["now"])
    if action == "approve":
        source = record(context, payload.get("freeze_id"), "freeze")
        require(payload.get("decision") in ("approve", "reject"), "请明确批准或拒绝")
        approved = payload["decision"] == "approve"
        require(not approved or instant(payload.get("expires_at")) > now, "批准须指定未来有效期")
        values = {
            "state": "approved" if approved else "rejected",
            "freeze_id": source["id"],
            "decision": payload["decision"],
            "expires_at": payload.get("expires_at"),
        }
    else:
        source = record(context, payload.get("approval_id"), "approve")
        approved = source["result"]
        require(
            not unsettled(context["records"], approved["account"]), "该模拟账户仍有未结运行", 409
        )
        require(
            source["actor"] == context["owner"]
            and approved["state"] == "approved"
            and now < instant(approved["expires_at"]),
            "批准已拒绝或过期",
            409,
        )
        frozen = record(context, approved["freeze_id"], "freeze")
        require(
            instant(frozen["created_at"]) < instant(source["created_at"]), "须在批准前冻结", 409
        )
        stop = context.get("stop_at")
        require(
            not context.get("simulation_paused")
            and (not stop or instant(frozen["created_at"]) > instant(stop)),
            "停止后须先恢复研究、重新冻结并审批",
            409,
        )
        values = {
            "state": "running",
            "approval_id": source["id"],
            "started_at": context["now"],
            "first_period": (
                record(context, approved["version"], "reproduce")["result"]["periods"][-1]["period"]
                if context["mode"] == "sample"
                else _month(now.year * 12 + now.month - 2)
            ),
            "observation_complete": False,
            "sample_complete": False,
            "reconciled": False,
            "orders": {},
            "settlements": {},
        }
    _bound(payload, source["result"])
    require(instant(source["created_at"]) < now, "须在前序记录之后操作", 409)
    for row in reversed(context["records"]):
        if row["id"] == source["id"]:
            break
        if (
            row["action"] in ("freeze", "approve", "start")
            and row["result"].get("account") == source["result"]["account"]
        ):
            require(False, "冻结或批准已更新、已使用", 409)
    result = {**source["result"], **values}
    if action == "start":
        result["rebalance_advisory"] = _advisory_from_state(result, start_id=None, as_of=now)
    return result


def _month(index):
    year, month = divmod(index, 12)
    return f"{year:04d}-{month+1:02d}"


def _periods(result, now):
    start = instant(result["started_at"])
    count = (now.year - start.year) * 12 + now.month - start.month + 1
    # Sample clocks advance the approved example by one decision month at a
    # time. A real account always starts with the last completed UTC month.
    first = result.get("first_period") or _month(start.year * 12 + start.month - 2)
    offset = int(first[:4]) * 12 + int(first[5:]) - 1
    return [_month(offset + i) for i in range(count)]


def _decision(result, context, now, window):
    version = result["version"]
    run = record(context, version, "reproduce")["result"]
    approved = record(context, run["coverage_id"], "check_data")["result"]
    period = _periods(result, now)[-1]
    require(
        isinstance(window, dict)
        and window.get("status") == "complete"
        and window.get("end_month") == period
        and all(
            window.get(k) == approved.get(k)
            for k in ("data_rule", "target_market", "input_market", "extract_id")
        ),
        "本期核验窗口与批准版本不符",
        409,
    )
    require(replay(run, approved) == run["periods"], "策略版本无法重放", 409)
    decision = replay(run, window)[-1]
    require(
        decision["period"] == period
        and instant(decision["cutoff"]) < now
        and decision["effective"] == "next_tradable_time",
        "决策尚未生效",
        409,
    )
    return {
        "version": version,
        "period": period,
        "observation_month": now.date().isoformat()[:7],
        "target": decision["target"],
        "percentile": decision.get("percentile"),
        "cutoff": decision["cutoff"],
        "data_version": decision["version"],
        "variant": run["variant"],
        "market": run["parameters"]["market"],
        "triggered": decision["triggered"],
        "window_digest": digest(window),
    }


def _signal(result, event, key, context, now, history):
    period = _periods(result, now)[-1]
    require(
        not result["pending"] and (result.get("signal") or {}).get("period") != period,
        "本期已有信号或在途委托",
        409,
    )
    require(event.get("period", period) == period, "仅可生成当前决策期信号", 409)
    run = record(context, result["version"], "reproduce")["result"]
    approved = record(context, run["coverage_id"], "check_data")["result"]
    if "replay_window" in context:
        window = context["replay_window"]
    elif context["mode"] == "sample" and period == approved["end_month"]:
        window = approved
    else:
        window = coverage.simulation_window(context, approved, period)
    require(isinstance(window, dict), "缺少原信号窗口", 409)
    result["signal_window"] = window
    if window["status"] != "complete":
        result.update(status="blocked", gaps=list(window["gaps"]), reconciled=False)
        return
    # The initial approval cannot detect revisions to months added later.
    # Compare the overlap with the last accepted signal as well.
    prior = next(
        (
            row["result"]["signal_window"]
            for row in reversed(history)
            if row["result"].get("event", {}).get("kind") == "signal"
        ),
        None,
    )
    if prior:
        for before, after in zip(prior["fields"], window["fields"], strict=True):
            points = {point["period"]: point for point in before["points"]}
            require(
                before["field"] == after["field"]
                and all(points.get(point["period"], point) == point for point in after["points"]),
                "模拟期间历史事实或凭据变化，需重新核验",
                409,
            )
    decision = _decision(result, context, now, window)
    require(
        set(event) <= {"kind", "date", "symbol", "account", *decision}, "信号仅允许引用冻结决策"
    )
    for field, value in decision.items():
        require(
            field not in event or digest(event[field]) == digest(value), "信号与获批策略不符", 409
        )
    result.pop("order_check", None)
    result["signal"] = {**decision, "created_at": context["now"], "id": key, "used": False}


def _order(result, event, history, now, context):
    vehicle = result["vehicle"]
    book = result["ledger"]
    order_id = identifier(event.get("order_id"))
    signal = result.get("signal")
    require(
        signal and not signal["used"] and event.get("signal_id") == signal["id"],
        "需关联本次运行中未使用的获批信号",
        409,
    )
    require(signal.get("period") == _periods(result, now)[-1], "旧月信号已过期", 409)
    source = next(
        (
            r
            for r in reversed(history)
            if r["result"].get("event_id") == signal["id"] and r["result"].get("signal_window")
        ),
        None,
    )
    require(source and source["result"]["signal"] == signal, "未找到对应的信号窗口", 409)
    decision = _decision(result, context, now, source["result"]["signal_window"])
    require(
        instant(signal["created_at"]) < now and all(signal[k] == v for k, v in decision.items()),
        "信号已变更或尚未到执行时点",
        409,
    )
    require(not result["pending"], "须先核清在途与结算", 409)
    require(
        not any(row["result"].get("event", {}).get("order_id") == order_id for row in history),
        "委托号已使用",
        409,
    )
    eligibility = (
        event if context["mode"] == "real" else {"trading_day": True, "suspended": False, **event}
    )
    reason = restriction(vehicle, eligibility, now.date())
    require(not reason, reason)
    size = quantity(event, vehicle)
    fx = exchange(event, vehicle)
    price = amount(event.get("price"), positive=True) * fx
    held = book["positions"].get(vehicle["symbol"], 0)
    lot = vehicle["lot"]
    capital = amount(book["cash"]) + held * price
    target = amount(signal["target"])
    desired = int(capital * target / (price * lot)) * lot
    cap = int(amount(result["limits"]["max_order_value"]) / (price * lot)) * lot
    expected = min(cap, max(-cap, desired - held))
    side = "buy" if expected > 0 else "sell"
    require(
        size == expected
        and event.get("side", side) == side
        and event.get("direction", side) == side,
        "委托方向或数量偏离获批信号和风险限额",
        409,
    )
    require(size * price <= amount(book["cash"]) and size + held >= 0, "现金或持仓不足")
    check = {
        "signal_id": signal["id"],
        "expected_quantity": expected,
        "target_quantity": desired,
        "position": held,
        "price": event["price"],
        "fx": money(fx),
        "side": side,
        "target": signal["target"],
        "period": signal["period"],
        "version": signal["version"],
        "limit_quantity": cap,
    }
    require(
        set(event)
        <= {
            "kind",
            "symbol",
            "date",
            "order_id",
            "quantity",
            "direction",
            "account",
            "trading_day",
            "suspended",
            "limit_locked",
            "eligible",
            "volume_limit",
            *check,
            *decision,
        },
        "委托含未获批准的字段",
    )
    require(
        all(
            k not in event or (not isinstance(event[k], bool) and event[k] == v)
            for k, v in check.items()
        )
        and all(k not in event or digest(event[k]) == digest(v) for k, v in decision.items()),
        "委托声明与计算结果不一致",
        409,
    )
    result["order_check"] = check
    result["signal"] = {**signal, "used": True}
    result["orders"] = {order_id: {"remaining": size, "spent": 0}}


def _receipt(result, event):
    kind, key = event["kind"], identifier(event.get("order_id"))
    orders = dict(result["orders"])
    settlements = dict(result["settlements"])
    book = result["ledger"]
    if kind == "settle":
        require(key in settlements and key not in orders, "没有可结算的成交", 409)
        del settlements[key]
    else:
        require(key in orders, "没有匹配的在途委托", 409)
        order = orders.pop(key)
        if kind == "fill":
            size = quantity(event, result["vehicle"])
            remaining = order["remaining"]
            require(size * remaining > 0 and abs(size) <= abs(remaining), "成交与委托数量不符")
            posted = post(book, result["vehicle"], event)
            change = amount(book["cash"]) - amount(posted["cash"])
            spent = amount(order["spent"]) + abs(size) * amount(posted["price"]) * amount(
                posted["fx"]
            )
            require(spent <= amount(result["limits"]["max_order_value"]), "成交超过风险限额")
            if size != remaining:
                orders[key] = {"remaining": remaining - size, "spent": money(spent)}
            settlements[key] = money(amount(settlements.get(key, 0), signed=True) + change)
            book = posted
    result.update(
        orders=orders,
        settlements=settlements,
        ledger={
            **book,
            "settlement": money(sum(amount(v, signed=True) for v in settlements.values())),
        },
    )


def _event(result, payload, history, now, context):
    key, event = identifier(payload.get("event_id")), payload.get("event")
    require(isinstance(event, dict) and event.get("kind") in KINDS, "未知模拟事件")
    kind = event["kind"]
    for row in history:
        if row["result"].get("event_id") == key:
            require(digest(row["result"]["event"]) == digest(event), "回执编号冲突", 409)
            result.update(duplicate_of=row["id"])
            return
    _bound(event, result)
    symbol = result["vehicle"]["symbol"]
    require(
        event.get("symbol", symbol) == symbol
        and event.get("date", now.date().isoformat()) == now.date().isoformat(),
        "事件载体或观察日期有误",
    )
    if kind in RECEIPTS:
        check = result.get("order_check", {})
        require(
            all(
                field not in event or check.get(field) == event[field]
                for field in ("side", "signal_id", "target", "period")
            ),
            "回执与委托信号不符",
            409,
        )
        _receipt(result, event)
    elif kind == "end":
        require(result["state"] != "ended", "模拟已结束", 409)
        result["ended_at"] = context["now"]
        result["ended_from"] = result["state"]
        result["state"] = "ended"
    else:
        require(
            result["state"] == "running" and now < instant(result["expires_at"]),
            "模拟未运行或批准过期",
            409,
        )
        if kind == "signal":
            _signal(result, event, key, context, now, history)
            if result["status"] == "blocked":
                return
        elif kind == "order":
            _order(result, event, history, now, context)
        elif kind == "pause":
            result["state"] = "paused"
        else:
            result["ledger"] = post(result["ledger"], result["vehicle"], event)
    result.update(
        event=event,
        event_id=key,
        pending=sorted(set(result["orders"]) | set(result["settlements"])),
    )
    if kind != "end":
        result["reconciled"] = False


def _reconcile(result, statement):
    require(isinstance(statement, dict), "须提供对账单")
    expected = {k: result["ledger"][k] for k in ("cash", "positions", "fees", "settlement")}
    expected["pending"] = result["pending"]
    differences = {
        k: {"expected": expected.get(k), "actual": statement.get(k)}
        for k in sorted(set(expected) | set(statement))
        if k not in expected
        or k not in statement
        or statement[k] != expected[k]
        or isinstance(statement[k], bool)
    }
    positions = statement.get("positions")
    if isinstance(positions, dict) and any(type(v) is not int for v in positions.values()):
        differences["positions"] = {"expected": expected["positions"], "actual": positions}
    clean = not differences and not result["pending"]
    result.update(statement=statement, differences=differences, reconciled=clean)
    if not clean:
        if result["state"] != "ended":
            result["state"] = "paused"
        result.update(
            status="partial",
            gaps=[
                gap(
                    "已逐项对账",
                    "存在差异、未知项或在途",
                    "禁止恢复或晋升",
                    "核清回执及差额后重新对账",
                )
            ],
        )


def _observe(result, history, now, mode):
    start = instant(result["started_at"])
    # End fixes the observation horizon. Later receipts may settle but cannot
    # make an early end count as a longer observation or fill a missing day.
    end = instant(result["ended_at"]) if "ended_at" in result else now
    days = set()
    seen = set()
    observed_periods = set()
    entries = [(row["result"], instant(row["created_at"])) for row in history]
    entries.append((result, now))
    # A later statement can reconcile balances but cannot attest to a missing
    # account event. Keep the first interruption visible even after cleanup.
    interruption = next(
        (
            timestamp
            for entry, timestamp in entries
            if entry["status"] == "blocked" and not entry.get("signal_window")
        ),
        None,
    )
    if interruption is not None:
        result["gaps"].append(
            gap(
                "已保留账户核验记录",
                f"{interruption.isoformat()} 账户凭据缺失，连续观察中断",
                "后续对账仅用于核清账户，本次运行不能通过观察或晋升",
                "恢复服务端账户核验，结束并核清本次运行后重新冻结审批",
            )
        )
    for previous, timestamp in entries:
        if timestamp > end:
            break
        if previous["status"] == "blocked":
            days.discard(timestamp.date())
        if previous.get("event"):
            kind = previous["event"]["kind"]
            if kind != "end":
                days.discard(timestamp.date())
            seen.add(kind)
            if (
                kind == "signal"
                and previous.get("signal_window")
                and previous["status"] == "complete"
            ):
                observed_periods.add(previous["signal"]["period"])
        if "statement" in previous:
            if previous["reconciled"]:
                days.add(timestamp.date())
            else:
                days.discard(timestamp.date())
    missing_periods = [p for p in _periods(result, end) if p not in observed_periods]
    missing = sorted(set(result["required_events"]) - seen)
    elapsed = (end.date() - start.date()).days
    absent = max(0, elapsed + 1 - len(days))
    ready = (
        result["state"] == "ended"
        and result.get("ended_from") == "running"
        and not result.get("invalidated")
        and interruption is None
        and result["reconciled"]
        and not missing
        and not missing_periods
        and not absent
        and end - start >= timedelta(days=result["duration"])
        and end < instant(result["expires_at"])
    )
    result.update(
        observation_complete=ready and mode == "real",
        sample_complete=ready and mode == "sample",
        missing_events=missing,
        missing_periods=missing_periods,
        missing_days=absent,
        elapsed_days=elapsed,
    )
    if not ready:
        result["gaps"].append(
            gap(
                "已记录模拟进度",
                "连续观察尚未完成或存在缺期",
                "不可用于持续运行验收",
                "每月核验窗口并生成信号、逐日对账、补齐必经事件，期满后结束。已结束或缺期需另行审批新运行",
            )
        )


def apply(action: str, payload: dict, context: dict) -> dict:
    require(context["actor"] == context["owner"], "仅本人可操作模拟账户", 403)
    if action == "freeze":
        return _freeze(payload, context)
    if action in ("approve", "start"):
        return _authorize(action, payload, context)
    require(action in ("event", "reconcile", "resume"), "模拟动作无效")
    start = record(context, payload.get("start_id"), "start")
    history = [
        row
        for row in context["records"]
        if row["action"] in ("event", "reconcile", "resume")
        and row["result"].get("start_id") == start["id"]
    ]
    # Failed proof checks must invalidate the previous reconciliation. Only
    # attested events change positions, orders, and the observation clock.
    last = history[-1] if history else start
    now = instant(context["now"])
    require(now >= instant(last["created_at"]), "观察时间发生回退", 409)
    result = {**last["result"], "start_id": start["id"], "status": "complete", "gaps": []}
    result["inputs"] = [last["id"]]
    for key in (
        "event",
        "event_id",
        "duplicate_of",
        "statement",
        "reconciliation_id",
        "evidence_refs",
        "external_stop_at",
        "signal_window",
        "rebalance_advisory",
    ):
        result.pop(key, None)
    _bound(payload, result)
    stop = context.get("stop_at")
    if (
        result.get("invalidated")
        or context.get("simulation_invalid")
        or now >= instant(result["expires_at"])
    ):
        event = payload.get("event")
        require(
            action == "reconcile"
            or (
                action == "event"
                and isinstance(event, dict)
                and event.get("kind") in (*RECEIPTS, "end")
            ),
            "运行已失效，仅允许善后",
            409,
        )
        result["invalidated"] = True
    if (
        context.get("simulation_paused")
        and result["state"] != "ended"
        and not any(
            row["action"] == "resume" and stop and instant(row["created_at"]) > instant(stop)
            for row in history
        )
    ):
        result["state"] = "paused"
        if action != "resume":
            result["external_stop_at"] = stop
    if action == "resume":
        require(
            result["state"] == "paused" and now < instant(result["expires_at"]),
            "仅可恢复有效期内已暂停的模拟",
            409,
        )
        require(
            last["action"] == "reconcile"
            and payload.get("reconciliation_id") == last["id"]
            and result["reconciled"]
            and (not stop or instant(last["created_at"]) > instant(stop)),
            "须先完成停止后的最新对账",
            409,
        )
        result.update(state="running", reconciliation_id=last["id"])
    else:
        # Ending is the owner's local instruction. It cannot create a market
        # fact and must remain available even if the account reader is offline.
        event = payload.get("event")
        ending = action == "event" and isinstance(event, dict) and event.get("kind") == "end"
        internal_signal = (
            action == "event" and isinstance(event, dict) and event.get("kind") == "signal"
        )
        refs = [] if ending or internal_signal else references(action, payload, context)
        if refs is None:
            if result["state"] != "ended":
                result["state"] = "paused"
            result.update(**unavailable(), reconciled=False)
            _observe(result, history, now, context["mode"])
            result["rebalance_advisory"] = _advisory_from_state(
                result, start_id=start["id"], as_of=now, history=history
            )
            return result
        result["evidence_refs"] = refs
        if action == "event":
            _event(result, payload, history, now, context)
        else:
            _reconcile(result, payload.get("statement"))
    _observe(result, history, now, context["mode"])
    result["rebalance_advisory"] = _advisory_from_state(
        result, start_id=start["id"], as_of=now, history=history
    )
    log.info("rsi_paper_journal", action=action, state=result["state"])
    return result


def verify_history(start: dict, history: list[dict], context: dict) -> bool:
    """Recheck the paper journal locally against the immutable approved strategy."""
    mode = context["mode"]
    completion = "sample_complete" if mode == "sample" else "observation_complete"
    if not history or start["mode"] != mode or not history[-1]["result"].get(completion):
        return False
    previous = start["result"]
    prior_time = instant(start["created_at"])
    completed = False
    ids = set()
    for index, row in enumerate(history):
        current = row["result"]
        now = instant(row["created_at"])
        if (
            row["mode"] != mode
            or current.get("start_id") != start["id"]
            or now < prior_time
            or current.get("invalidated")
        ):
            return False
        if (
            mode == "real"
            and (
                row["action"] == "reconcile"
                or (current.get("event") and current["event"]["kind"] not in ("end", "signal"))
            )
            and not current.get("evidence_refs")
        ):
            return False
        _bound(current, start["result"])
        expected = {**previous, "gaps": [], "status": "complete"}
        for field in ("event", "event_id", "statement", "duplicate_of", "signal_window"):
            expected.pop(field, None)
        # Stop is an account/project control, not a strategy event. Replay its
        # server-side timestamp on receipts, including a stop during commit.
        if current.get("external_stop_at"):
            if expected["state"] == "ended" or not (
                row["action"] == "reconcile"
                or current.get("duplicate_of")
                or current.get("event", {}).get("kind") in (*RECEIPTS, "end")
            ):
                return False
            expected["state"] = "paused"
        if current["status"] == "blocked":
            # A missing window publishes no event. A later successful signal
            # and fresh statement still have to satisfy the original horizon.
            window = current.get("signal_window")
            if (
                row["action"] != "event"
                or any(k in current for k in ("event", "event_id", "statement", "duplicate_of"))
                or not isinstance(window, dict)
                or window.get("status") not in ("partial", "blocked")
                or not window.get("gaps")
                or window.get("end_month") != _periods(expected, now)[-1]
                or expected["state"] != "running"
                or expected["pending"]
                or now >= instant(expected["expires_at"])
            ):
                return False
            expected.update(reconciled=False, signal_window=window)
        elif row["action"] == "event" and current.get("event"):
            if current["event_id"] in ids:
                return False
            ids.add(current["event_id"])
            _event(
                expected,
                current,
                history[:index] if current["event"]["kind"] in ("signal", "order") else [],
                now,
                {
                    **context,
                    "now": row["created_at"],
                    "replay_window": current.get("signal_window"),
                },
            )
            if current["event"]["kind"] == "end":
                _observe(expected, history[:index], now, mode)
                completed = expected[completion] and current[completion]
        elif row["action"] == "reconcile":
            _reconcile(expected, current.get("statement"))
        elif row["action"] == "resume":
            if (
                previous["state"] != "paused"
                or not previous["reconciled"]
                or not index
                or history[index - 1]["action"] != "reconcile"
                or current.get("reconciliation_id") != history[index - 1]["id"]
                or (
                    previous.get("external_stop_at")
                    and prior_time <= instant(previous["external_stop_at"])
                )
                or now >= instant(previous["expires_at"])
            ):
                return False
            expected["state"] = "running"
        elif not current.get("duplicate_of"):
            return False
        for field in (
            "signal",
            "signal_window",
            "order_check",
            "ledger",
            "pending",
            "orders",
            "settlements",
            "reconciled",
            "state",
            "ended_at",
            "ended_from",
        ):
            if expected.get(field) != current.get(field):
                return False
        previous, prior_time = current, now
    return (
        completed
        and previous["state"] == "ended"
        and previous["reconciled"]
        and not previous["pending"]
    )


DRIFT_HOLD_TOLERANCE = 0.005

_ACTION_LABELS = {
    "buy": "加仓",
    "sell": "减仓",
    "hold": "持仓不动",
    "initial_entry": "待首笔建仓",
    "await_signal": "等待月末信号",
    "paused_or_ended": "已暂停或结束",
}


def _finite_number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    numeric = float(value)
    return numeric if isfinite(numeric) else None


def _parse_as_of_utc(as_of: datetime | date | str | None) -> tuple[date, datetime]:
    if as_of is None:
        now_dt = datetime.now(UTC)
        return now_dt.date(), now_dt
    if isinstance(as_of, datetime):
        dt = as_of.astimezone(UTC) if as_of.tzinfo is not None else as_of.replace(tzinfo=UTC)
        return dt.date(), dt
    if isinstance(as_of, date):
        return as_of, datetime(as_of.year, as_of.month, as_of.day, tzinfo=UTC)
    if isinstance(as_of, str):
        text = as_of.strip()
        if text:
            try:
                if len(text) == 10 and text[4] == "-" and text[7] == "-":
                    parsed_date = date.fromisoformat(text)
                    return parsed_date, datetime(
                        parsed_date.year, parsed_date.month, parsed_date.day, tzinfo=UTC
                    )
                parsed_dt = datetime.fromisoformat(text)
                dt = (
                    parsed_dt.astimezone(UTC)
                    if parsed_dt.tzinfo is not None
                    else parsed_dt.replace(tzinfo=UTC)
                )
                return dt.date(), dt
            except ValueError:
                log.warning("rsi_advisory_invalid_as_of", as_of=text)
    now_dt = datetime.now(UTC)
    return now_dt.date(), now_dt


def _parse_period_index(period: Any) -> int | None:
    if not isinstance(period, str) or len(period) < 7:
        return None
    raw = period[:7]
    if raw[4] != "-":
        return None
    try:
        year = int(raw[:4])
        month = int(raw[5:7])
    except ValueError:
        return None
    if not (1 <= month <= 12 and 1900 <= year <= 9999):
        return None
    return year * 12 + (month - 1)


def _month_end_date(year: int, month: int) -> date:
    return date(year, month, calendar.monthrange(year, month)[1])


def _schedule_from_as_of(as_of_date: date, signal_period: str | None) -> tuple[str, int, bool]:
    as_of_idx = as_of_date.year * 12 + (as_of_date.month - 1)
    sig_idx = _parse_period_index(signal_period)
    if sig_idx is not None and sig_idx >= as_of_idx:
        next_year, next_month_zero = divmod(as_of_idx + 1, 12)
        next_date = _month_end_date(next_year, next_month_zero + 1)
    else:
        next_date = _month_end_date(as_of_date.year, as_of_date.month)
    days_to_next = max(0, (next_date - as_of_date).days)
    signal_stale = sig_idx is not None and (as_of_idx - sig_idx) > 1
    return next_date.isoformat(), days_to_next, signal_stale


def _extract_signal_info(
    latest_result: dict[str, Any], history: list[dict[str, Any]] | None = None
) -> tuple[float | None, str | None, str | None, str | None]:
    signal = latest_result.get("signal")
    source_created_at: str | None = None
    if not isinstance(signal, dict) and history:
        for row in reversed(history):
            res = row.get("result")
            if isinstance(res, dict) and isinstance(res.get("signal"), dict):
                signal = res["signal"]
                created = row.get("created_at")
                source_created_at = created if isinstance(created, str) else None
                break
    if not isinstance(signal, dict):
        return None, None, None, None

    raw_target = signal.get("target_weight")
    if raw_target is None:
        raw_target = signal.get("target")
    target = _finite_number(raw_target)
    if target is not None and not (0.0 <= target <= 1.0):
        target = None

    raw_period = signal.get("period")
    signal_period = raw_period if isinstance(raw_period, str) and raw_period.strip() else None

    signal_date: str | None = None
    for candidate in (
        signal.get("date"),
        signal.get("cutoff"),
        signal.get("created_at"),
        source_created_at,
    ):
        if isinstance(candidate, str) and len(candidate.strip()) >= 10:
            signal_date = candidate.strip()[:10]
            break

    raw_id = signal.get("id")
    signal_id = raw_id if isinstance(raw_id, str) and raw_id.strip() else None
    return target, signal_period, signal_date, signal_id


def _format_pct(value: float | None) -> str:
    if value is None:
        return "--"
    return f"{value * 100:.1f}%"


def _format_signed_pct(value: float | None) -> str:
    if value is None:
        return "--"
    prefix = "+" if value > 0 else ""
    return f"{prefix}{value * 100:.1f}%"


def _format_money(value: float | None) -> str:
    if value is None:
        return "--"
    return f"{value:,.2f}"


def _advisory_from_state(
    latest_result: dict[str, Any] | None,
    *,
    start_id: str | None,
    as_of: datetime | date | str | None,
    history: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    as_of_date, as_of_dt = _parse_as_of_utc(as_of)

    if not isinstance(latest_result, dict):
        next_date, days_to_next, _ = _schedule_from_as_of(as_of_date, None)
        return {
            "has_run": False,
            "start_id": start_id,
            "account": None,
            "symbol": None,
            "state": "none",
            "expired": False,
            "as_of": as_of_date.isoformat(),
            "signal_id": None,
            "signal_period": None,
            "signal_date": None,
            "target_weight": None,
            "actual_weight": None,
            "drift_weight": None,
            "nav": None,
            "cash": None,
            "position_value": None,
            "max_order_value": None,
            "suggested_trade_value": None,
            "uncapped_trade_value": None,
            "action": "await_signal",
            "action_label": _ACTION_LABELS["await_signal"],
            "next_signal_date": next_date,
            "days_to_next_signal": days_to_next,
            "signal_stale": False,
            "pending_count": 0,
            "reconciled": False,
            "reconcile_required": False,
            "limit_exceeded": False,
            "expires_at": None,
            "summary_note": (
                f"尚未启动模拟运行，距下次月末复核（{next_date}）还有 {days_to_next} 天。"
            ),
        }

    raw_account = latest_result.get("account")
    if isinstance(raw_account, dict):
        account = raw_account.get("id") if isinstance(raw_account.get("id"), str) else None
    elif isinstance(raw_account, str) and raw_account.strip():
        account = raw_account.strip()
    else:
        account = None

    vehicle = latest_result.get("vehicle")
    symbol = (
        vehicle.get("symbol")
        if isinstance(vehicle, dict) and isinstance(vehicle.get("symbol"), str)
        else None
    )

    state = str(latest_result.get("state") or "unknown")
    expires_raw = latest_result.get("expires_at")
    expires_at = expires_raw if isinstance(expires_raw, str) and expires_raw.strip() else None
    expired = False
    if expires_at is not None:
        try:
            expires_dt = datetime.fromisoformat(expires_at)
            expires_dt = (
                expires_dt.astimezone(UTC)
                if expires_dt.tzinfo is not None
                else expires_dt.replace(tzinfo=UTC)
            )
            expired = as_of_dt >= expires_dt
        except ValueError:
            expired = False

    invalidated = bool(latest_result.get("invalidated"))
    pending_list = latest_result.get("pending")
    pending_count = len(pending_list) if isinstance(pending_list, list) else 0
    reconciled = bool(latest_result.get("reconciled"))
    differences = latest_result.get("differences")
    has_differences = isinstance(differences, dict) and len(differences) > 0
    reconcile_required = (not reconciled) or pending_count > 0 or has_differences

    limits = latest_result.get("limits")
    max_order_value = (
        _finite_number(limits.get("max_order_value")) if isinstance(limits, dict) else None
    )
    if max_order_value is not None and max_order_value <= 0:
        max_order_value = None

    target_weight, signal_period, signal_date, signal_id = _extract_signal_info(
        latest_result, history
    )
    next_date, days_to_next, signal_stale = _schedule_from_as_of(as_of_date, signal_period)

    ledger_raw = latest_result.get("ledger")
    ledger = ledger_raw if isinstance(ledger_raw, dict) else {}
    cash = _finite_number(ledger.get("cash"))
    price = _finite_number(ledger.get("price"))
    fx = _finite_number(ledger.get("fx"))
    if fx is None or fx <= 0:
        fx = 1.0
    nav_raw = _finite_number(ledger.get("nav"))

    positions_raw = ledger.get("positions")
    positions = positions_raw if isinstance(positions_raw, dict) else {}
    numeric_positions = {
        k: qty for k, v in positions.items() if (qty := _finite_number(v)) is not None
    }
    has_nonzero_position = any(abs(qty) > 0 for qty in numeric_positions.values())
    if not has_nonzero_position:
        position_value: float | None = 0.0
    elif price is not None and price > 0:
        if symbol and symbol in numeric_positions:
            qty = numeric_positions[symbol]
        else:
            qty = sum(numeric_positions.values())
        position_value = round(qty * price * fx, 2)
    else:
        position_value = None

    if nav_raw is not None and nav_raw > 0:
        nav: float | None = round(nav_raw, 2)
    elif cash is not None and position_value is not None and (cash + position_value) > 0:
        nav = round(cash + position_value, 2)
    else:
        nav = None

    if has_nonzero_position:
        if (
            nav is not None
            and nav > 0
            and position_value is not None
            and price is not None
            and price > 0
        ):
            actual_weight: float | None = round(position_value / nav, 6)
        else:
            actual_weight = None
    else:
        if (nav is not None and nav > 0) or (cash is not None and cash > 0):
            actual_weight = 0.0
        else:
            actual_weight = None

    drift_weight: float | None = (
        round(actual_weight - target_weight, 6)
        if actual_weight is not None and target_weight is not None
        else None
    )

    uncapped_trade_value: float | None = (
        round((target_weight - actual_weight) * nav, 2)
        if target_weight is not None and actual_weight is not None and nav is not None and nav > 0
        else None
    )

    if state != "running" or expired or invalidated:
        action = "paused_or_ended"
    elif target_weight is None:
        action = "await_signal"
    elif actual_weight is None or abs(drift_weight or 0.0) <= DRIFT_HOLD_TOLERANCE:
        action = "hold"
    elif actual_weight == 0.0 and target_weight > DRIFT_HOLD_TOLERANCE:
        action = "initial_entry"
    elif (target_weight - actual_weight) > DRIFT_HOLD_TOLERANCE:
        action = "buy"
    else:
        action = "sell"

    if action in ("paused_or_ended", "await_signal"):
        suggested_trade_value: float | None = None
        limit_exceeded = False
    elif (
        action == "hold" and drift_weight is not None and abs(drift_weight) <= DRIFT_HOLD_TOLERANCE
    ):
        suggested_trade_value = 0.0
        uncapped_trade_value = 0.0
        limit_exceeded = False
    elif uncapped_trade_value is not None:
        limit_exceeded = bool(
            max_order_value is not None and abs(uncapped_trade_value) > max_order_value + 1e-9
        )
        if limit_exceeded and max_order_value is not None:
            suggested_trade_value = round(
                max_order_value if uncapped_trade_value > 0 else -max_order_value, 2
            )
        else:
            suggested_trade_value = uncapped_trade_value
    else:
        suggested_trade_value = None
        limit_exceeded = False

    action_label = _ACTION_LABELS[action]

    # Build concise Chinese advisory sentence
    notes: list[str] = []
    if action == "paused_or_ended":
        if state == "ended":
            notes.append("本次模拟运行已结束，不再发起调仓。")
        elif expired or invalidated:
            notes.append("模拟审批已过期或失效，仅允许善后回执与对账。")
        else:
            notes.append("模拟运行已暂停，请先核清对账并恢复运行后再调仓。")
    elif action == "await_signal":
        notes.append(f"尚无已登记策略信号，距下次月末复核（{next_date}）还有 {days_to_next} 天。")
    elif action == "initial_entry":
        notes.append(
            f"目标仓位 {_format_pct(target_weight)}，当前空仓，建议首笔建仓 {_format_money(abs(suggested_trade_value) if suggested_trade_value is not None else None)}。"
        )
    elif action == "buy":
        notes.append(
            f"当前仓位 {_format_pct(actual_weight)} 低于目标 {_format_pct(target_weight)}（偏离 {_format_signed_pct(drift_weight)}），建议加仓 {_format_money(abs(suggested_trade_value) if suggested_trade_value is not None else None)}。"
        )
    elif action == "sell":
        notes.append(
            f"当前仓位 {_format_pct(actual_weight)} 高于目标 {_format_pct(target_weight)}（偏离 {_format_signed_pct(drift_weight)}），建议减仓 {_format_money(abs(suggested_trade_value) if suggested_trade_value is not None else None)}。"
        )
    else:
        if actual_weight is None:
            notes.append(
                f"目标仓位 {_format_pct(target_weight)}，但持仓缺少最新价格，请先登记估值或对账后再核算偏离。"
            )
        else:
            notes.append(
                f"当前仓位 {_format_pct(actual_weight)} 与目标 {_format_pct(target_weight)} 一致，建议持仓不动。"
            )

    if limit_exceeded and max_order_value is not None:
        notes.append(
            f"已触发单笔限额上限（{_format_money(max_order_value)}），建议按限额分笔执行。"
        )
    if pending_count > 0:
        notes.append(f"存在 {pending_count} 笔在途委托待成交或结算。")
    elif reconcile_required:
        notes.append("台账尚未完成最新逐日对账。")
    if signal_stale and signal_period:
        notes.append(f"信号期 {signal_period} 已滞后超 1 个月，请复核当月信号。")

    return {
        "has_run": True,
        "start_id": start_id,
        "account": account,
        "symbol": symbol,
        "state": state,
        "expired": expired,
        "as_of": as_of_date.isoformat(),
        "signal_id": signal_id,
        "signal_period": signal_period,
        "signal_date": signal_date,
        "target_weight": target_weight,
        "actual_weight": actual_weight,
        "drift_weight": drift_weight,
        "nav": nav,
        "cash": cash,
        "position_value": position_value,
        "max_order_value": max_order_value,
        "suggested_trade_value": suggested_trade_value,
        "uncapped_trade_value": uncapped_trade_value,
        "action": action,
        "action_label": action_label,
        "next_signal_date": next_date,
        "days_to_next_signal": days_to_next,
        "signal_stale": signal_stale,
        "pending_count": pending_count,
        "reconciled": reconciled,
        "reconcile_required": reconcile_required,
        "limit_exceeded": limit_exceeded,
        "expires_at": expires_at,
        "summary_note": "".join(notes),
    }


def build_rebalance_advisory(
    records: list[dict[str, Any]],
    *,
    start_id: str | None = None,
    as_of: datetime | date | str | None = None,
) -> dict[str, Any]:
    """Read-only monthly rebalance advisory & position drift diagnostics for a simulation run."""
    runs: dict[str, dict[str, Any]] = {}
    run_order: list[str] = []
    for row in records or ():
        if not isinstance(row, dict) or row.get("current") is False:
            continue
        action = row.get("action")
        result = row.get("result")
        if not isinstance(result, dict):
            continue
        if action == "start":
            rid = row.get("id")
            if isinstance(rid, str) and rid:
                runs[rid] = {"latest": row, "history": [row]}
                run_order.append(rid)
        elif action in ("event", "reconcile", "resume"):
            rid = result.get("start_id")
            if isinstance(rid, str) and rid in runs:
                runs[rid]["latest"] = row
                runs[rid]["history"].append(row)

    selected_id: str | None = None
    if start_id is not None:
        if start_id in runs:
            selected_id = start_id
        else:
            return _advisory_from_state(None, start_id=start_id, as_of=as_of)
    elif run_order:
        active_id = next(
            (
                rid
                for rid in reversed(run_order)
                if (runs[rid]["latest"].get("result") or {}).get("state") != "ended"
            ),
            None,
        )
        selected_id = active_id or run_order[-1]

    if selected_id is None:
        return _advisory_from_state(None, start_id=None, as_of=as_of)

    chosen = runs[selected_id]
    latest_result = chosen["latest"].get("result")
    return _advisory_from_state(
        latest_result,
        start_id=selected_id,
        as_of=as_of,
        history=chosen["history"],
    )
