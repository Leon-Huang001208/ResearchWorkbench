"""Read-only point-in-time identity lookup over trusted DataHub master records."""

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

from core.observability import get_logger

log = get_logger(__name__)


def _utc(value: datetime) -> datetime:
    if not isinstance(value, datetime) or value.utcoffset() is None:
        raise ValueError("identity_time_requires_timezone")
    return value.astimezone(UTC)


def _required(*values: str) -> None:
    if any(not isinstance(v, str) or not v.strip() or v.strip() != v for v in values):
        raise ValueError("invalid_identity_field")


@dataclass(frozen=True)
class Evidence:
    source: str
    record_id: str
    valid_from: datetime
    known_at: datetime
    valid_to: datetime | None = None

    def __post_init__(self) -> None:
        _required(self.source, self.record_id)
        start = _utc(self.valid_from)
        _utc(self.known_at)
        if self.valid_to is not None and _utc(self.valid_to) <= start:
            raise ValueError("invalid_identity_interval")

    def visible(self, at: datetime) -> bool:
        instant = _utc(at)
        return (
            _utc(self.known_at) <= instant
            and _utc(self.valid_from) <= instant
            and (self.valid_to is None or instant < _utc(self.valid_to))
        )


@dataclass(frozen=True)
class Subject:
    kind: Literal["company", "security"]
    uid: str

    def __post_init__(self) -> None:
        _required(self.uid)
        if self.kind not in ("company", "security"):
            raise ValueError("invalid_subject_kind")


@dataclass(frozen=True)
class Identifier:
    subject: Subject
    kind: Literal["name", "alias", "code"]
    value: str
    evidence: Evidence

    def __post_init__(self) -> None:
        _required(self.value)
        if self.kind not in ("name", "alias", "code") or not isinstance(self.subject, Subject):
            raise ValueError("invalid_subject_identifier")
        if not isinstance(self.evidence, Evidence):
            raise TypeError("missing_identity_evidence")


@dataclass(frozen=True)
class Issuance:
    company: Subject
    security: Subject
    evidence: Evidence

    def __post_init__(self) -> None:
        if not isinstance(self.company, Subject) or self.company.kind != "company":
            raise ValueError("invalid_issuer")
        if not isinstance(self.security, Subject) or self.security.kind != "security":
            raise ValueError("invalid_security")
        if not isinstance(self.evidence, Evidence):
            raise TypeError("missing_issuance_evidence")


@dataclass(frozen=True)
class Resolution:
    status: Literal["matched", "ambiguous", "no_match", "insufficient_evidence"]
    matches: tuple[Identifier, ...] = ()
    issuances: tuple[Issuance, ...] = ()
    related: tuple[Identifier, ...] = ()


def resolve_subject(
    query: str | Subject,
    *,
    at: datetime,
    identifiers: Iterable[Identifier],
    issuances: Iterable[Issuance],
    authorized: Callable[[Evidence], bool],
    covered: bool = False,
) -> Resolution:
    """Use a trusted, account-scoped snapshot. Coverage concerns identity lookup only.

    Only exact names, aliases, codes as supplied or typed stable IDs match. An empty
    issuance list never proves absence of a relationship. Never accept authority,
    snapshot contents or coverage directly from an HTTP caller.
    """
    at = _utc(at)
    if not isinstance(query, Subject):
        _required(query)
    if covered is not True:
        return Resolution("insufficient_evidence")

    def visible(proof: Evidence) -> bool:
        if not proof.visible(at):
            return False
        try:
            return authorized(proof) is True
        except Exception as exc:
            raise PermissionError("identity_authorization_unavailable") from exc

    try:
        rows = tuple(row for row in identifiers if visible(row.evidence))
        matches = tuple(
            row
            for row in rows
            if query == row.subject
            or (isinstance(query, str) and row.value.casefold() == query.casefold())
        )
        subjects = {row.subject for row in matches}
        if not subjects:
            return Resolution("no_match" if rows else "insufficient_evidence")
        if len(subjects) > 1:
            return Resolution("ambiguous", matches)
        subject = subjects.pop()
        known = {row.subject for row in rows}
        edges = tuple(
            edge
            for edge in issuances
            if edge.company in known and edge.security in known and visible(edge.evidence)
        )
    except (OSError, RuntimeError, ValueError):
        log.warning("DataHub subject lookup could not verify the authorized snapshot")
        return Resolution("insufficient_evidence")

    links = tuple(edge for edge in edges if subject in (edge.company, edge.security))
    securities = {edge.security for edge in links}
    issuers: dict[Subject, set[Subject]] = {}
    for edge in edges:
        if edge.security in securities:
            issuers.setdefault(edge.security, set()).add(edge.company)
    if any(len(companies) > 1 for companies in issuers.values()):
        return Resolution("ambiguous", matches)
    others = {s for edge in links for s in (edge.company, edge.security) if s != subject}
    return Resolution(
        "matched", matches, links, tuple(row for row in rows if row.subject in others)
    )
