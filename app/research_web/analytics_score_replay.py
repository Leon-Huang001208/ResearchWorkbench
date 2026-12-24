"""Request-local replay of an authorized scoring method and its observations."""

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

from core.observability import get_logger

from . import analytics_scores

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
