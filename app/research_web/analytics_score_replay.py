"""Request-local replay of an authorized scoring method and its observations."""

import hashlib
import json
from collections.abc import Callable, Iterator
from dataclasses import astuple, dataclass
from datetime import UTC, datetime
from pathlib import Path

from core.observability import get_logger

from . import analytics_scores
from .analytics_history import Calculation, Observation, review_history
from .analytics_impact import (
    BoundInput,
    CalculationContext,
    CalculationKey,
    CitationLineage,
    Dependency,
    InputProof,
    _bound,
    citation_lineage,
)

log = get_logger(__name__)


def _canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _implementation() -> str:
    try:
        return hashlib.sha256(Path(analytics_scores.__file__).read_bytes()).hexdigest()
    except OSError:
        log.warning("analytics_score_implementation_unavailable")
        raise


@dataclass(frozen=True)
class ScoreTrace:
    scope: str
    request: str
    result: str
    implementation: str
    digest: str

    def replay(self, *, scope: str) -> dict:
        """Caller reauthorizes before replay. Return the original calculation time."""
        if not scope or scope != self.scope:
            log.warning("analytics_score_replay_scope_mismatch")
            raise PermissionError("score_replay_scope_mismatch")
        if (
            self.digest != _digest(scope, self.request, self.result, self.implementation)
            or self.implementation != _implementation()
        ):
            log.warning("analytics_score_trace_changed")
            raise ValueError("score_trace_changed")
        original = json.loads(self.result)
        body = analytics_scores.ScorePreview.model_validate_json(self.request)
        fresh = analytics_scores.preview_score(body)
        fresh["calculated_at"] = original["calculated_at"]
        if _canonical(fresh) != self.result:
            log.warning("analytics_score_replay_mismatch")
            raise ValueError("score_replay_mismatch")
        return fresh


def _digest(scope: str, request: str, result: str, implementation: str) -> str:
    return hashlib.sha256(_canonical([scope, request, result, implementation]).encode()).hexdigest()


def trace_score(body: analytics_scores.ScorePreview, *, scope: str) -> ScoreTrace:
    """Freeze just the selected method, both periods and the optional weight scenario."""
    if not isinstance(scope, str) or not scope or scope.strip() != scope:
        log.warning("analytics_score_trace_scope_invalid")
        raise ValueError("score_trace_scope_invalid")
    try:
        # Revalidate nested values because callers can mutate a validated model.
        selected = analytics_scores.ScorePreview.model_validate(body.model_dump())
        selected.methods = [
            m
            for m in selected.methods
            if (m.method_id, m.version) == (selected.method_id, selected.version)
        ]
        request = _canonical(selected.model_dump())
        implementation = _implementation()
        result = _canonical(analytics_scores.preview_score(selected))
        return ScoreTrace(
            scope, request, result, implementation, _digest(scope, request, result, implementation)
        )
    except ValueError:
        log.warning("analytics_score_trace_invalid")
        raise


@dataclass(frozen=True)
class ScoreInputKey:
    scope: str
    subject_type: str
    subject: str
    period: str
    metric_id: str
    metric_version: str
    source_ref: str
    input_version: str
    unit: str


@dataclass(frozen=True)
class ScoreEvidence:
    key: ScoreInputKey
    value: float
    published_at: datetime | None
    known_at: datetime | None


@dataclass(frozen=True)
class HistoricalScore:
    trace: ScoreTrace
    signal_at: datetime
    latest_input_at: datetime


def _score_inputs(
    body: analytics_scores.ScorePreview, scope: str
) -> Iterator[tuple[ScoreInputKey, float]]:
    for snapshot in (body.current, body.previous):
        if snapshot is None:
            continue
        for obs in snapshot.observations:
            key = ScoreInputKey(
                scope,
                body.subject_type,
                body.subject,
                snapshot.period,
                obs.metric_id,
                obs.metric_version,
                obs.source_ref,
                obs.input_version,
                obs.unit,
            )
            yield key, obs.value


def replay_historical_score(
    *,
    scope: str,
    digest: str,
    authorize: Callable[[str, str], bool],
    read_record: Callable[[str, str], HistoricalScore | None],
    read_input: Callable[[ScoreInputKey], ScoreEvidence | None],
) -> dict:
    """Trusted readers authorize exact records. Recheck the entire grant before release."""

    def check_access() -> None:
        if authorize(scope, digest) is not True:
            raise PermissionError("score_history_denied")

    try:
        if not scope.strip() or not digest.strip():
            raise ValueError("score_history_identity_invalid")
        check_access()
        record = read_record(scope, digest)
        if record is None or record.trace.scope != scope or record.trace.digest != digest:
            raise ValueError("score_history_unavailable")
        trace = record.trace
        if trace.digest != _digest(scope, trace.request, trace.result, trace.implementation):
            raise ValueError("score_trace_changed")
        body = analytics_scores.ScorePreview.model_validate_json(trace.request)
        rows = []
        for key, value in _score_inputs(body, scope):
            evidence = read_input(key)
            if evidence is None or evidence.key != key or evidence.value != value:
                raise ValueError("score_history_input_mismatch")
            # Versions may be shared by different metrics or periods within one score.
            revision = _canonical(astuple(key))
            rows.append(Observation(revision, evidence.published_at, evidence.known_at))
        step = Calculation(body.method_id, record.latest_input_at, tuple(r.revision for r in rows))
        review = review_history(record.signal_at, rows, [step])
        if any(issue.stage != "execution" for issue in review.findings):
            raise ValueError("score_history_time_invalid")
        result = trace.replay(scope=scope)
        check_access()
        return result
    except (ValueError, PermissionError):
        log.warning("analytics_score_history_rejected")
        raise


def score_conclusion_lineage(
    root: BoundInput,
    score: BoundInput,
    *,
    context: CalculationContext,
    authorize: Callable[[str, str], bool],
    read_record: Callable[[str, str], HistoricalScore | None],
    read_input: Callable[[ScoreInputKey], ScoreEvidence | None],
    source_for: Callable[[ScoreInputKey], tuple[str, str] | None],
    read_proof: Callable[[BoundInput], InputProof | None],
) -> CitationLineage:
    """Trace one approved conclusion through its frozen score, never a replacement score."""
    if context.snapshot is None or not _bound(root, context) or not _bound(score, context):
        return CitationLineage(None, False)
    scope, digest = context.scope, score.source[2]

    def check_access() -> None:
        if authorize(scope, digest) is not True:
            raise PermissionError("score_lineage_denied")

    check_access()
    graph: dict[BoundInput, InputProof] = {}
    pending = [root]
    seen: set[BoundInput] = set()
    complete = True
    while pending:
        node = pending.pop()
        if node in seen or not _bound(node, context):
            continue
        seen.add(node)
        if node == score:
            record = read_record(scope, digest)
            if record is None:
                continue
            trace = record.trace
            if (
                trace.scope != scope
                or trace.digest != digest
                or digest != _digest(scope, trace.request, trace.result, trace.implementation)
            ):
                raise ValueError("score_lineage_record_mismatch")
            body = analytics_scores.ScorePreview.model_validate_json(trace.request)
            key = score.dependency.key
            if (key.subject, key.period, key.operation, key.version) != (
                body.subject,
                body.current.period,
                body.method_id,
                body.version,
            ):
                raise ValueError("score_lineage_method_mismatch")
            parents = []
            for input_key, _ in _score_inputs(body, scope):
                identity = source_for(input_key)
                if identity is None:
                    complete = False
                    continue
                kind, source_id = identity
                calculation = CalculationKey(
                    input_key.subject,
                    input_key.period,
                    input_key.metric_id,
                    input_key.metric_version,
                    input_key.unit,
                    (
                        ("source_ref", input_key.source_ref),
                        ("subject_type", input_key.subject_type),
                    ),
                )
                parents.append(
                    BoundInput(
                        Dependency(context, calculation), (kind, source_id, input_key.input_version)
                    )
                )
            if len({p.source for p in parents}) != len(parents):
                complete = False
            try:
                replay_historical_score(
                    scope=scope,
                    digest=digest,
                    authorize=authorize,
                    read_record=lambda *_, frozen=record: frozen,
                    read_input=read_input,
                )
            except ValueError:
                # A trusted frozen reference still proves a hit, never a negative.
                complete = False
            if (
                not isinstance(record.signal_at, datetime)
                or record.signal_at.utcoffset() is None
                or record.signal_at.astimezone(UTC) != context.as_of
            ):
                complete = False
            proof = InputProof(tuple(parents), complete)
        else:
            proof = read_proof(node)
        if isinstance(proof, InputProof) and isinstance(proof.inputs, tuple):
            graph[node] = proof
            pending.extend(p for p in proof.inputs if _bound(p, context))
    lineage = citation_lineage(root, graph, context=context)
    check_access()
    return CitationLineage(lineage.upstream, lineage.complete and score in seen and complete)
