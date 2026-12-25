"""Plan recomputation over explicit, preauthorized metric dependencies without writing results."""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from graphlib import CycleError, TopologicalSorter

from core.observability import get_logger

log = get_logger(__name__)


@dataclass(frozen=True)
class CalculationContext:
    scope: str
    as_of: datetime
    universe: str
    snapshot: str | None = None

    def __post_init__(self) -> None:
        if (
            not isinstance(self.as_of, datetime)
            or self.as_of.utcoffset() is None
            or not _valid(self.scope, self.universe)
            or (self.snapshot is not None and not _valid(self.snapshot))
        ):
            log.warning("analytics_impact_context_invalid")
            raise ValueError("impact_context_invalid")
        object.__setattr__(self, "as_of", self.as_of.astimezone(UTC))


def _valid(*labels: str) -> bool:
    return all(isinstance(v, str) and v and v.strip() == v for v in labels)


@dataclass(frozen=True, order=True)
class CalculationKey:
    subject: str
    period: str
    operation: str
    version: str
    basis: str
    parameters: tuple[tuple[str, str], ...] = ()

    def __post_init__(self) -> None:
        if (
            not _valid(self.subject, self.period, self.operation, self.version, self.basis)
            or not isinstance(self.parameters, tuple)
            or not all(
                isinstance(pair, tuple) and len(pair) == 2 and _valid(*pair)
                for pair in self.parameters
            )
            or len(dict(self.parameters)) != len(self.parameters)
        ):
            log.warning("analytics_impact_key_invalid")
            raise ValueError("impact_key_invalid")
        object.__setattr__(self, "parameters", tuple(sorted(self.parameters)))


@dataclass(frozen=True)
class Dependency:
    context: CalculationContext
    key: CalculationKey


@dataclass(frozen=True)
class Affected:
    target: Dependency
    causes: tuple[Dependency, ...]


def revision_impact(
    graph: Mapping[Dependency, Iterable[Dependency]],
    changed: Iterable[Dependency],
    *,
    context: CalculationContext,
) -> tuple[Affected, ...]:
    """Return each changed input and affected consumer once, producers before consumers."""
    try:
        if context.snapshot is not None:
            raise ValueError("impact_snapshot_frozen")
        roots = set(changed)
        if any(node.context != context for node in roots):
            raise ValueError("impact_context_mismatch")
        deps = {node: set(sources) for node, sources in graph.items() if node.context == context}
        if not roots <= deps.keys():
            raise ValueError("impact_revision_unknown")
        sorter: TopologicalSorter[Dependency] = TopologicalSorter()
        for node in sorted(deps, key=lambda n: n.key):
            sources = deps[node]
            if any(source.context != context for source in sources):
                raise ValueError("impact_context_mismatch")
            if not sources <= deps.keys():
                raise ValueError("impact_dependency_unknown")
            sorter.add(node, *sorted(sources, key=lambda n: n.key))
        affected = set(roots)
        plan = []
        for node in sorter.static_order():
            causes = tuple(sorted(deps[node] & affected, key=lambda n: n.key))
            if node in roots or causes:
                affected.add(node)
                plan.append(Affected(node, causes))
        return tuple(plan)
    except CycleError as exc:
        log.warning("analytics_impact_cycle")
        raise ValueError("impact_cycle") from exc
    except ValueError:
        log.warning("analytics_impact_rejected")
        raise


# Host-issued (source_kind, source_id, source_version), separate from formula version.
SourceRef = tuple[str, str, str]


@dataclass(frozen=True)
class BoundInput:
    dependency: Dependency
    source: SourceRef


@dataclass(frozen=True)
class InputProof:
    inputs: tuple[BoundInput, ...]
    complete: bool
    leaf: bool = False


@dataclass(frozen=True)
class CitationLineage:
    upstream: tuple[SourceRef, ...] | None
    complete: bool


def _bound(item: BoundInput, context: CalculationContext) -> bool:
    return (
        isinstance(item, BoundInput)
        and isinstance(item.dependency, Dependency)
        and item.dependency.context == context
        and isinstance(item.dependency.key, CalculationKey)
        and isinstance(item.source, tuple)
        and len(item.source) == 3
        and _valid(*item.source)
    )


def citation_lineage(
    root: BoundInput,
    proofs: Mapping[BoundInput, InputProof],
    *,
    context: CalculationContext,
) -> CitationLineage:
    """Read one authorized snapshot. Preserve known hits even across incomplete branches."""
    if context.snapshot is None or not _bound(root, context):
        log.warning("analytics_citation_binding_invalid")
        return CitationLineage(None, False)
    pending = [root]
    seen: set[BoundInput] = set()
    sources: set[SourceRef] = set()
    sorter: TopologicalSorter[BoundInput] = TopologicalSorter()
    complete = True
    while pending:
        node = pending.pop()
        if node in seen:
            continue
        seen.add(node)
        proof = proofs.get(node)
        if not isinstance(proof, InputProof) or not isinstance(proof.inputs, tuple):
            complete = False
            continue
        if proof.complete is not True or proof.leaf is not (len(proof.inputs) == 0):
            complete = False
        for parent in proof.inputs:
            if not _bound(parent, context):
                complete = False
                continue
            sources.add(parent.source)
            sorter.add(node, parent)
            pending.append(parent)
    try:
        sorter.prepare()
    except CycleError:
        complete = False
    if not complete:
        log.warning("analytics_citation_lineage_incomplete")
    return CitationLineage(tuple(sorted(sources)) if sources or complete else None, complete)
