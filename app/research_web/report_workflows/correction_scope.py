"""Resolve a trusted correction against one approved report, without changing delivery state."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from core.observability import get_logger

from ..store import StoreError

log = get_logger(__name__)


@dataclass(frozen=True)
class Report:
    principal_id: str
    run_id: str
    version_sha256: str
    approval_digest: str


@dataclass(frozen=True)
class Source:
    source_kind: str
    source_id: str
    source_version: str


@dataclass(frozen=True)
class Citation:
    citation_id: str
    source: Source
    # The lineage provider supplies transitive inputs. Only an attested leaf has ().
    upstream: tuple[Source, ...] | None


@dataclass(frozen=True)
class CorrectionEvidence:
    """Host snapshot including whole-report and all-source authorization for the live actor."""

    report: Report
    actor_id: str
    correction_id: str
    corrected: Source
    citations: tuple[Citation, ...]
    evidence_id: str
    authorized: bool
    complete: bool
    disputed: bool = False


@dataclass(frozen=True)
class Impact:
    report: Report
    correction_id: str
    source_kind: str
    source_id: str
    old_version: str
    result: Literal["hit", "excluded", "unknown"]
    reason: str
    citation_ids: tuple[str, ...]
    complete: bool
    evidence_id: str
    disputed: bool = False


def _identifier(value: str) -> bool:
    return isinstance(value, str) and bool(value) and value == value.strip()


def _versioned(source: Source) -> bool:
    return isinstance(source, Source) and all(
        _identifier(value)
        for value in (source.source_kind, source.source_id, source.source_version)
    )


@dataclass(frozen=True)
class CorrectionResolver:
    """Read current, unfiltered Host evidence once per decision. Never accept a browser analysis."""

    actor_id: str
    load: Callable[[str, Report, str], CorrectionEvidence | None]

    def resolve(self, report: Report, correction_id: str) -> Impact:
        def unknown(reason: str) -> Impact:
            return Impact(report, correction_id, "", "", "", "unknown", reason, (), False, "")

        if not all(
            _identifier(v)
            for v in (self.actor_id, report.principal_id, report.run_id, correction_id)
        ) or not all(
            isinstance(v, str) and re.fullmatch(r"[0-9a-f]{64}", v)
            for v in (report.version_sha256, report.approval_digest)
        ):
            return unknown("invalid_binding")
        try:
            evidence = self.load(self.actor_id, report, correction_id)
        except (StoreError, OSError, ValueError, LookupError, RuntimeError):
            # Provider failures and permission denials must not reveal source metadata.
            log.warning("report_correction_evidence_unavailable")
            return unknown("evidence_unavailable")
        if (
            not isinstance(evidence, CorrectionEvidence)
            or evidence.authorized is not True
            or evidence.actor_id != self.actor_id
            or evidence.report != report
            or evidence.correction_id != correction_id
        ):
            return unknown("evidence_unavailable")
        if (
            not _identifier(evidence.evidence_id)
            or not isinstance(evidence.disputed, bool)
            or not isinstance(evidence.citations, tuple)
            or not evidence.citations
        ):
            return unknown("incomplete_evidence")
        source = evidence.corrected
        if not _versioned(source):
            return unknown("unknown_source_version")

        checked: set[str] = set()
        matched: list[str] = []
        direct = derived = False
        complete = evidence.complete is True
        for citation in evidence.citations:
            if (
                not isinstance(citation, Citation)
                or not _identifier(citation.citation_id)
                or citation.citation_id in checked
            ):
                return unknown("invalid_citation")
            checked.add(citation.citation_id)
            if not _versioned(citation.source):
                return unknown("unknown_source_version")
            if citation.upstream is None:
                complete = False
            elif not isinstance(citation.upstream, tuple) or not all(
                map(_versioned, citation.upstream)
            ):
                return unknown("unknown_source_version")
            is_direct = citation.source == source
            is_derived = source in (citation.upstream or ())
            if is_direct or is_derived:
                matched.append(citation.citation_id)
                direct |= is_direct
                derived |= is_derived

        if matched:
            reason = "direct_reference" if direct else "derived_reference"
            if direct and derived:
                reason = "direct_and_derived"
        elif complete:
            reason = "no_matching_reference"
        else:
            return unknown("incomplete_lineage")
        return Impact(
            report,
            correction_id,
            source.source_kind,
            source.source_id,
            source.source_version,
            "hit" if matched else "excluded",
            reason,
            tuple(matched) if matched else tuple(c.citation_id for c in evidence.citations),
            complete,
            evidence.evidence_id,
            evidence.disputed,
        )
