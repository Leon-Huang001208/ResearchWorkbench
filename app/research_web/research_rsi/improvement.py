"""Isolated historical corrections and paired post-simulation research opinions."""

from copy import deepcopy
from decimal import Decimal

from core.observability import get_logger

from ..store import StoreError
from . import simulation
from .ledger import amount, exchange, post
from .reproduction import replay
from .review import audit

log = get_logger(__name__)


def _require(condition: object, message: str) -> None:
    if not condition:
        raise StoreError(message, "invalid_improvement", 422)


def _record(records: list[dict], key: object, action: str) -> dict:
    row = next((item for item in records if item["id"] == key), None)
    if not row:
        raise StoreError("未找到复盘关联记录", "rsi_record_missing", 404)
    _require(row["action"] == action, "复盘记录类型不匹配")
    return row


def _affected(records: list[dict], parent: str) -> list[str]:
    # Records are append-only and each edge points to a preceding record.
    seen = {parent}
    affected = []
    for row in records:
        if seen.intersection(row["inputs"]):
            seen.add(row["id"])
            affected.append(row["id"])
    return affected


def _correct(payload: dict, records: list[dict], now: str) -> dict:
    parent = _record(records, payload.get("record_id"), "check_data")
    changes = payload["changes"]
    _require(
        isinstance(changes, dict) and set(changes) == {"field", "period", "value"},
        "请指定修订字段、期间和新值",
    )
    value = changes["value"]
    _require(
        type(value) in (int, float) and -1e308 < value < 1e308,
        "更正值必须为有限数值",
    )
    snapshot = deepcopy(parent["result"])
    points = [
        point
        for field in snapshot["fields"]
        if field["field"] == changes["field"]
        for point in field["points"]
        if point["period"] == changes["period"]
    ]
    _require(len(points) == 1 and points[0].get("status") == "ready", "只能修订已核实的唯一历史值")
    point = points[0]
    _require(point["value"] != value, "更正前后数值相同")
    difference = {
        "field": changes["field"],
        "period": changes["period"],
        "before": point["value"],
        "after": value,
    }
    # Keep vintage evidence on the original only. A manual correction is a
    # counterfactual input, never a fact visible at the old decision cutoff.
    cutoff = point["cutoff"]
    point.clear()
    point.update(
        period=changes["period"],
        cutoff=cutoff,
        value=value,
        status="ready",
        visible_at=now,
        version="correction:" + now,
        counterfactual=True,
    )
    affected = _affected(records, parent["id"])
    runs = []
    gaps = []
    for row in records:
        if (
            row["action"] != "reproduce"
            or parent["id"] not in row["inputs"]
            or row["result"]["status"] != "complete"
        ):
            continue
        run = row["result"]
        try:
            original = replay(run, parent["result"])
            _require(original == run["periods"], "原时点重放不一致")
            revised = replay(run, snapshot)
            _require(
                [p["period"] for p in original] == [p["period"] for p in revised],
                "修订改变了冻结窗口",
            )
        except StoreError as exc:
            gaps.append(
                {
                    "completed": "已保存隔离更正与依赖清单",
                    "blocked": row["id"] + "/" + exc.code,
                    "impact": "无法判定该版本仓位影响",
                    "resume": "复核原始输入和计算版本后重算",
                }
            )
            continue
        first = next(
            (
                {"period": new["period"], "before": old["target"], "after": new["target"]}
                for old, new in zip(original, revised)
                if old["target"] != new["target"]
            ),
            None,
        )
        runs.append({"run_id": row["id"], "periods": revised, "first_difference": first})
    return {
        "status": "partial" if gaps else "complete",
        "gaps": gaps,
        "record_id": parent["id"],
        "original_at": parent["created_at"],
        "corrected_at": now,
        "affected": affected,
        "first_difference": difference,
        "snapshot": snapshot,
        "replays": runs,
        "approved": False,
        "isolated": True,
    }


def _compare(records: list[dict], baseline: dict, candidate: dict) -> dict:
    old, new = baseline["result"], candidate["result"]
    _require(old["status"] == new["status"] == "complete", "请先完成两版复现")
    data = [r for r in records if r["action"] == "check_data" and r["id"] in baseline["inputs"]]
    _require(len(data) == 1 and data[0]["id"] in candidate["inputs"], "两版须使用同一数据快照")
    _require(
        all(old[key] == new[key] for key in ("source", "rule", "tolerance", "sample_use")),
        "不得改变容差或样本用途",
    )
    a, b = old["parameters"], new["parameters"]
    _require(
        a.keys() == b.keys() and {k for k in a if a[k] != b[k]} == {"threshold"},
        "请隔离改变一个策略阈值，保持其他条件不变",
    )
    _require(
        old["periods"] and replay(old, data[0]["result"]) == old["periods"], "冻结对照未能重现"
    )
    _require(
        [(p["period"], p["pb"]) for p in old["periods"]]
        == [(p["period"], p["pb"]) for p in new["periods"]],
        "配对输入不一致",
    )
    differences = [
        {"period": x["period"], "before": x["target"], "after": y["target"]}
        for x, y in zip(old["periods"], new["periods"])
        if x["target"] != y["target"]
    ]
    return {
        "baseline_id": baseline["id"],
        "candidate_id": candidate["id"],
        "coverage_id": data[0]["id"],
        "factor": "threshold",
        "before": a["threshold"],
        "after": b["threshold"],
        "paired": len(old["periods"]),
        "differences": differences,
    }


def _signal_pair(row: dict, baseline: dict, candidate: dict) -> dict:
    # The first simulation signal can already be months beyond the research
    # cutoff. Replay both versions on that signal's frozen inputs, not today's.
    result = row["result"]
    signal = result.get("signal") or {}
    window = result.get("signal_window")
    _require(isinstance(window, dict), "缺少当期信号的冻结窗口")
    original = replay(baseline["result"], window)[-1]
    alternative = replay(candidate["result"], window)[-1]
    _require(
        signal.get("id") == result["event_id"]
        and signal.get("version") == baseline["id"]
        and signal.get("period") == original["period"]
        and signal.get("target") == original["target"],
        "信号与当期获批策略重放不符",
    )
    return {
        "signal_record_id": row["id"],
        "signal_id": result["event_id"],
        "version": baseline["id"],
        "period": original["period"],
        "approved_target": original["target"],
        "candidate_target": alternative["target"],
    }


def _events(
    start: dict, history: list[dict], baseline: dict, candidate: dict
) -> tuple[list[dict], list[str], list[dict]]:
    orders = {}
    signals = {}
    origins = {}
    deviations = []
    failures = []
    book, vehicle = start["ledger"], start["vehicle"]
    for row in history:
        result = row["result"]
        if result["status"] == "blocked":
            failures.append(row["id"])
            continue
        event = result.get("event") or {}
        kind = event.get("kind", "")
        identifier = event.get("order_id")
        if kind == "signal":
            signals[result["event_id"]] = _signal_pair(row, baseline, candidate)
        elif kind == "order":
            source = signals.get(event.get("signal_id"))
            if not source:
                raise StoreError("委托缺少本次运行的前置信号", "missing_signal", 409)
            origins[identifier] = {
                **source,
                "order_record_id": row["id"],
                "ordered_quantity": event["quantity"],
            }
            orders[identifier] = row
        elif kind in ("fill", "fee", "dividend", "fx", "mark"):
            actual = post(book, vehicle, event)
            _require(
                all(actual[k] == result["ledger"][k] for k in actual if k != "settlement"),
                "模拟账本无法重现，须先复核流水",
            )
            # Compare each execution against the matching order for its filled
            # quantity only. Keep price, FX, explicit slippage and costs separate.
            if kind in ("fill", "fee", "dividend"):
                order = orders.get(identifier) if kind == "fill" else None
                _require(kind != "fill" or order, "成交记录缺少原委托")
                reference = dict(event, fee=0, tax=0, slippage=0)
                fx = exchange(event, vehicle)
                costs = {"税费": (amount(event.get("fee", 0)) + amount(event.get("tax", 0))) * fx}
                if order:
                    quote = order["result"]["event"]
                    size = event["quantity"]
                    price = amount(quote["price"])
                    rate = exchange(quote, vehicle)
                    reference.update(price=quote["price"], fx=quote.get("fx", 1))
                    costs["成交价差"] = size * (amount(event["price"]) - price) * fx
                    costs["汇率变化"] = size * price * (fx - rate)
                    costs["滑点"] = abs(size) * amount(event.get("slippage", 0)) * fx
                if any(costs.values()):
                    expected = post(book, vehicle, reference)
                    deviations.append(
                        {
                            "record_id": row["id"],
                            **(origins[identifier] if order else {}),
                            "cause": "、".join(k for k, v in costs.items() if v),
                            "costs": {k: str(v) for k, v in costs.items()},
                            "cash_difference": str(
                                amount(actual["cash"]) - amount(expected["cash"])
                            ),
                        }
                    )
        if kind in ("cancel", "pause") or (
            row["action"] == "reconcile" and result.get("differences")
        ):
            _require(kind != "cancel" or identifier in origins, "撤单记录缺少原委托")
            failures.append(row["id"])
            deviations.append(
                {
                    "record_id": row["id"],
                    **(origins[identifier] if kind == "cancel" else {}),
                    "cause": {"cancel": "撤单", "pause": "中断"}.get(kind, "对账差异"),
                    "differences": result.get("differences"),
                }
            )
        book = result["ledger"]
    return deviations, failures, list(signals.values())


def _improve(payload: dict, records: list[dict], context: dict) -> dict:
    if context["actor"] != context["owner"]:
        raise StoreError("仅项目所有人可作改进决定", "improvement_denied", 403)
    start = _record(records, payload.get("start_id"), "start")
    baseline = _record(records, payload.get("baseline_id"), "reproduce")
    candidate = _record(records, payload.get("candidate_id"), "reproduce")
    review = _record(records, payload.get("review_id"), "review")
    decision = payload.get("decision")
    _require(decision in ("adopt", "reject"), "请选择采用或拒绝意见")
    _require(
        start["id"] in _affected(records, baseline["id"])
        and start["result"]["version"] == baseline["id"],
        "模拟未绑定该对照版本",
    )
    verified = audit(context, candidate)
    control = _compare(records, baseline, candidate)
    verdict = review["result"]
    _require(
        verdict["run_id"] == candidate["id"]
        and verified["independent"]
        and verified["reviewer"] == review["actor"]
        and verdict["status"] == "complete"
        and verdict.get("independent") is True
        and review["actor"] == verdict["reviewer"] != candidate["actor"],
        "缺少候选的独立复核",
    )
    _require(
        decision == "reject" or verdict["conclusion"] == "pass",
        "候选复验未通过，不能建议采用",
    )
    latest = next(
        row
        for row in reversed(records)
        if row["action"] == "review" and row["result"]["run_id"] == candidate["id"]
    )
    _require(latest["id"] == review["id"], "请使用候选最新复核意见")
    history = [
        r
        for r in records
        if r["action"] in ("event", "reconcile", "resume")
        and r["result"].get("start_id") == start["id"]
    ]
    # Re-evaluate the frozen end event rather than extending the observation
    # horizon to a later settlement, reconciliation or research decision.
    observed = bool(history) and simulation.verify_history(start, history, context)
    deviations, failures, pairs = _events(start["result"], history, baseline, candidate)
    control["simulation_pairs"] = pairs
    # A retried window may subsequently succeed. Keep its original gaps
    # separate from the unresolved observation gates for this decision.
    control["signal_gaps"] = [
        {
            "record_id": row["id"],
            "period": row["result"]["signal_window"].get("end_month"),
            "gaps": row["result"]["signal_window"]["gaps"],
        }
        for row in history
        if row["result"]["status"] == "blocked" and row["result"].get("signal_window")
    ]
    gaps = []
    if not observed or not deviations:
        gaps.append(
            {
                "completed": "两版配对重算与独立复核",
                "blocked": "缺少完整连续观察或可重现偏差",
                "impact": "无法形成采用或拒绝结论",
                "resume": "按原冻结要求补齐连续事件和对账，定位偏差",
            }
        )
    attempt_ids = set(verified["attempt_ids"])
    failures.extend(
        r["id"]
        for r in context.get("attempts", records)
        if r["id"] in attempt_ids and r["result"]["status"] != "complete"
    )
    failures.extend(
        r["id"]
        for r in records
        if r["action"] == "review"
        and r["result"].get("run_id") in attempt_ids
        and r["result"].get("conclusion") != "pass"
    )
    return {
        "status": "blocked" if gaps else "complete",
        "gaps": gaps,
        "start_id": start["id"],
        "review_id": review["id"],
        "control": control,
        "inputs": [r["id"] for r in history],
        "deviation": deviations,
        "cause": [d["cause"] for d in deviations],
        "attempts": verified["attempt_ids"],
        "cost": {
            "fees": history[-1]["result"]["ledger"]["fees"] if history else None,
            "slippage": str(sum(Decimal(d.get("costs", {}).get("滑点", "0")) for d in deviations)),
        },
        "failures": failures,
        "decision": None if gaps else decision,
        "activated": False,
        "requires_revalidation": True,
    }


def apply(action: str, payload: dict, context: dict) -> dict:
    keys = (
        {"record_id", "changes", "reason"}
        if action == "correct"
        else {"start_id", "baseline_id", "candidate_id", "review_id", "decision", "reason"}
    )
    _require(set(payload) == keys, "请按要求提供完整复盘参数")
    reason = payload["reason"]
    _require(isinstance(reason, str) and reason.strip(), "请填写更正或复盘理由")
    records = [r for r in context["records"] if r["mode"] == context["mode"]]
    if action == "correct":
        result = _correct(payload, records, context["now"])
    elif action == "improve":
        result = _improve(payload, records, context)
    else:
        raise StoreError("未知复盘操作", "invalid_improvement", 422)
    log.info("research_rsi_improvement", action=action, status=result["status"])
    return {**result, "reason": reason.strip()}
