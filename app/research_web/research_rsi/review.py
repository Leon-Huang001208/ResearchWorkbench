"""Separate the assigned researcher's opinion from the owner's decision."""

from core.observability import get_logger

from ..store import StoreError
from .reproduction import assignment, record, replay

log = get_logger(__name__)


def _validate(condition: object, message: str) -> None:
    if not condition:
        raise StoreError(message, "invalid_review", 422)


def _text(value: object) -> bool:
    return isinstance(value, str) and 0 < len(value.strip()) <= 2000


def _overlaps(run: dict, attempt: dict) -> bool:
    other = attempt["result"]
    return (
        attempt["action"] == "reproduce"
        and attempt["mode"] == run.get("mode", attempt["mode"])
        and other["status"] == "complete"
        and other["sample_use"] in ("tuning", "development")
        and other["input_market"] == run["input_market"]
        and other["sample_start"] <= run["sample_end"]
        and other["sample_end"] >= run["sample_start"]
    )


def contaminated(run_result: dict, attempts: list[dict]) -> bool:
    """Check owner-scoped history, including superseded generations and other drafts."""
    return run_result["sample_use"] != "holdout" or any(
        _overlaps(run_result, attempt) for attempt in attempts
    )


def audit(context: dict, row: dict) -> dict:
    run = row["result"]
    _validate(run["status"] == "complete", "仅能复核已完成的复算版本")
    reviewer = assignment(context, run["assignment_id"])
    attempts = [
        r
        for r in context.get("attempts", context["records"])
        if r["action"] == "reproduce" and r["mode"] == row["mode"]
    ]
    if reviewer != run["reviewer"] or any(r["actor"] == reviewer for r in attempts):
        raise StoreError("复核人参与过实验或与冻结委派不一致", "review_conflict", 403)
    coverage = record(context, run["coverage_id"], "check_data")["result"]
    _validate(replay(run, coverage) == run["periods"], "冻结输入未能重放，请重新核实")
    # The opinion can disclose only IDs visible in this draft and generation.
    visible = [
        r for r in context["records"] if r["action"] == "reproduce" and r["mode"] == row["mode"]
    ]
    reused = [r["id"] for r in visible if _overlaps(run, r)]
    return {
        "run_id": row["id"],
        "version": row["id"],
        "reviewer": reviewer,
        "assignment_id": run["assignment_id"],
        "sample_use": run["sample_use"],
        "attempt_ids": [r["id"] for r in visible],
        "overlapping_attempts": reused,
        "independent": not contaminated(run, attempts),
    }


def _review(payload: dict, context: dict) -> dict:
    _validate(
        set(payload) == {"run_id", "counterexamples", "conclusion", "sample_use"},
        "需指定版本、反例、结论及样本用途",
    )
    history = audit(context, record(context, payload["run_id"], "reproduce"))
    if context["actor"] != history["reviewer"]:
        raise StoreError("仅受派复核人可提交独立意见", "review_denied", 403)
    _validate(payload["sample_use"] == history["sample_use"], "不能改写冻结的样本用途")
    cases = payload["counterexamples"]
    _validate(
        isinstance(cases, list) and 1 <= len(cases) <= 30 and all(_text(c) for c in cases),
        "请提供一至三十条可复查的反例",
    )
    conclusion = payload["conclusion"]
    _validate(conclusion in ("pass", "defer", "reject", "supplement"), "未知复核结论")
    gaps = []
    if not history["independent"]:
        _validate(conclusion != "pass", "调参或开发使用过的样本不能通过独立验证")
        gaps.append(
            {
                "completed": "复算重放与样本历史核查",
                "blocked": "缺少独立留出样本",
                "impact": "仅保留研究意见，禁止批准回测",
                "resume": "重新冻结未参与开发和调参的样本并独立复验",
            }
        )
    return {**payload, **history, "status": "partial" if gaps else "complete", "gaps": gaps}


def _decide(payload: dict, context: dict) -> dict:
    if context["actor"] != context["owner"]:
        raise StoreError("仅项目所有人可作研究决定", "decision_denied", 403)
    _validate(
        set(payload) == {"review_id", "decision", "reason", "resume"},
        "请绑定复核意见、决定、理由和恢复条件",
    )
    decision = payload["decision"]
    _validate(decision in ("submit", "defer", "reject", "supplement", "approve"), "未知研究决定")
    _validate(_text(payload["reason"]) and _text(payload["resume"]), "请填写理由和恢复条件")
    opinion = record(context, payload["review_id"], "review")
    review = opinion["result"]
    history = audit(context, record(context, review["run_id"], "reproduce"))
    if opinion["actor"] != history["reviewer"] or opinion["actor"] != review["reviewer"]:
        raise StoreError("复核身份不符", "review_conflict", 403)
    if decision in ("submit", "approve"):
        _validate(history["independent"], "样本已用于开发或调参，需更换独立样本")
    if decision == "approve":
        latest = next(
            r
            for r in reversed(context["records"])
            if r["action"] == "review" and r["result"]["run_id"] == review["run_id"]
        )
        _validate(
            latest["id"] == opinion["id"]
            and review["status"] == "complete"
            and review["conclusion"] == "pass"
            and review["independent"]
            and history["independent"],
            "需最新的独立复验通过意见",
        )
    return {
        **payload,
        **history,
        "status": "complete",
        "gaps": review["gaps"],
        "backtest_allowed": decision == "approve",
        "simulation_allowed": False,
    }


def apply(action: str, payload: dict, context: dict) -> dict:
    _validate(action in ("review", "decide"), "未知研究复核操作")
    result = _review(payload, context) if action == "review" else _decide(payload, context)
    log.info("research_rsi_review", action=action, status=result["status"])
    return result
