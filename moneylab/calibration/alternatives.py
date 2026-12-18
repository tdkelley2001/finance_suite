"""Immutable, fixed-assumption research branches from an exact calibration."""

from dataclasses import dataclass
from decimal import Decimal
from enum import Enum

from moneylab.domain.values import Revision, decimal_value, distinct_records, identifier
from moneylab.economics.parameters import (
    AnnualExpectation, ConstantSeries, GaussianSeries, LogCorrelation, ParameterProvenance,
    ParameterSourceKind, SeriesParameters, StochasticParameters,
)
from moneylab.historical._records import CanonicalRecord, require_digest

from .conversion import construct, verify
from .estimates import Result
from .evidence import Evidence
from .samples import Specification


class Origin(str, Enum):
    EMPIRICAL = "historical_calibration"
    FORWARD = "forward_looking_research"
    SCENARIO = "alternative_scenario"
    CUSTOM = "custom_assumptions"
    SYNTHETIC = "synthetic_validation"


_KINDS = {
    Origin.FORWARD: ParameterSourceKind.USER_HYPOTHESIS,
    Origin.CUSTOM: ParameterSourceKind.USER_HYPOTHESIS,
    Origin.SCENARIO: ParameterSourceKind.SCENARIO_ALTERNATIVE,
    Origin.SYNTHETIC: ParameterSourceKind.SYNTHETIC_VALIDATION,
    Origin.EMPIRICAL: ParameterSourceKind.RESEARCH_CALIBRATION,
}
RESOLUTION = Revision("explicit-fixed-parameter-inheritance", "1")


@dataclass(frozen=True, slots=True)
class Edit:
    role: str
    expectation: Decimal | None = None
    convention: AnnualExpectation | None = None
    annual_log_sd: Decimal | None = None

    def __post_init__(self):
        identifier(self.role)
        if self.expectation is None and self.annual_log_sd is None:
            raise ValueError("empty edit")
        if self.expectation is not None:
            decimal_value(self.expectation)
            if not isinstance(self.convention, AnnualExpectation):
                raise ValueError("expectation requires an explicit convention")
        elif self.convention is not None:
            raise ValueError("changing convention requires a new expectation")
        if self.annual_log_sd is not None:
            decimal_value(self.annual_log_sd, minimum=0)


@dataclass(frozen=True, slots=True)
class Proposal(CanonicalRecord):
    parent_id: str
    revision: Revision
    origin: Origin
    source: Revision
    reason: str
    edits: tuple[Edit, ...] = ()
    correlation: LogCorrelation | None = None
    methodology: Revision = RESOLUTION

    def __post_init__(self):
        require_digest(self.parent_id)
        identifier(self.reason)
        if (not isinstance(self.origin, Origin) or self.origin is Origin.EMPIRICAL
                or not isinstance(self.source, Revision) or not isinstance(self.revision, Revision)
                or self.methodology != RESOLUTION):
            raise ValueError("invalid override origin or methodology")
        object.__setattr__(self, "edits", distinct_records(self.edits, Edit, key=lambda e: e.role))
        if self.correlation is not None and not isinstance(self.correlation, LogCorrelation):
            raise ValueError("expected a complete log correlation matrix")
        if not self.edits and self.correlation is None:
            raise ValueError("missing overrides")


@dataclass(frozen=True, slots=True)
class Ancestor:
    identity: str
    revision: Revision

    def __post_init__(self):
        require_digest(self.identity)


@dataclass(frozen=True, slots=True)
class Change:
    before: SeriesParameters
    after: SeriesParameters


@dataclass(frozen=True, slots=True)
class ParameterSet(CanonicalRecord):
    specification: Specification
    result_id: str
    origin: Origin
    effective: StochasticParameters
    ancestors: tuple[Ancestor, ...] = ()
    proposal: Proposal | None = None
    changes: tuple[Change, ...] = ()
    original_correlation: LogCorrelation | None = None
    methodology: Revision = RESOLUTION

    @property
    def revision(self):
        return self.proposal.revision if self.proposal else self.effective.revision

    @property
    def usage(self):
        return self.specification.source.usage

    def __post_init__(self):
        require_digest(self.result_id)
        source = self.specification.source
        p = self.effective
        if (self.methodology != RESOLUTION or not isinstance(self.origin, Origin)
                or p.provenance.kind is not _KINDS[self.origin]
                or p.provenance.dataset != Revision("evidence", source.evidence_id)
                or p.provenance.calibration != Revision("calibration", self.result_id)
                or tuple(s.series.id for s in p.series) != source.roles
                or p.currency != self.specification.methodology.currency):
            raise ValueError("incompatible parameter lineage")
        if (len(set(a.identity for a in self.ancestors)) != len(self.ancestors)
                or len({a.revision for a in self.ancestors} | {self.revision}) != len(self.ancestors)+1):
            raise ValueError("cyclic or repeated parameter ancestry")
        if self.proposal is None:
            expected = Origin.EMPIRICAL if source.collection else Origin.SYNTHETIC
            if self.origin is not expected or self.ancestors or self.changes or self.original_correlation:
                raise ValueError("invalid calibration root")
        elif (not self.ancestors or self.proposal.parent_id != self.ancestors[-1].identity
              or self.origin is not self.proposal.origin
              or p.provenance.source != Revision("parameter-proposal", self.proposal.content_id)):
            raise ValueError("inconsistent proposal or parent")


def calibrated(evidence: Evidence, result: Result) -> ParameterSet:
    conversion = construct(result)
    verify(evidence, result, conversion)
    origin = Origin.EMPIRICAL if evidence.reference.collection else Origin.SYNTHETIC
    return ParameterSet(result.sample.specification, result.content_id, origin, conversion.require())


def _edit(item, edit, provenance):
    if isinstance(item, ConstantSeries):
        value, convention, vol = item.annual_effective_rate, AnnualExpectation.GEOMETRIC_GROWTH, Decimal(0)
    else:
        value, convention, vol = item.annual_expectation, item.expectation_convention, item.annual_log_volatility
    original = value, convention, vol
    if edit.expectation is not None:
        value, convention = edit.expectation, edit.convention
    if edit.annual_log_sd is not None:
        vol = edit.annual_log_sd
    if original == (value, convention, vol):
        raise ValueError(f"unchanged assumption for {edit.role}")
    # Retain the convention even at zero volatility for subsequent inheritance.
    return GaussianSeries(item.series, value, convention, vol, provenance)


def derive(parent: ParameterSet, proposal: Proposal) -> ParameterSet:
    if parent.content_id != proposal.parent_id:
        raise ValueError("wrong parent parameter set")
    if proposal.origin is Origin.SYNTHETIC and parent.specification.source.collection is not None:
        raise ValueError("cannot relabel historical evidence as synthetic")
    previous = parent.effective
    provenance = ParameterProvenance(_KINDS[proposal.origin], Revision("parameter-proposal", proposal.content_id),
                                     previous.provenance.dataset, previous.provenance.calibration)
    edits = {e.role: e for e in proposal.edits}
    changes, series = [], []
    for old in previous.series:
        if edit := edits.pop(old.series.id, None):
            new = _edit(old, edit, provenance)
            changes.append(Change(old, new))
            series.append(new)
        else:
            series.append(old)
    if edits:
        raise ValueError("cannot change roles or introduce a new exposure")
    if proposal.correlation == previous.correlation:
        raise ValueError("redundant correlation override")
    # StochasticParameters checks the exact post-edit active set. No implicit
    # column insertion, deletion, projection or regularization is permitted.
    effective = StochasticParameters(Revision("alternative", proposal.content_id), previous.currency,
                                     tuple(series), provenance, proposal.correlation or previous.correlation)
    ancestors = (*parent.ancestors, Ancestor(parent.content_id, parent.revision))
    return ParameterSet(parent.specification, parent.result_id, proposal.origin, effective, ancestors, proposal,
                        tuple(changes), previous.correlation if proposal.correlation is not None else None)


def resolve_tree(root: ParameterSet, proposals: tuple[Proposal, ...]) -> tuple[ParameterSet, ...]:
    """Canonical breadth-first resolution. Missing parents and cycles cannot resolve."""
    if root.proposal:
        raise ValueError("expected calibration root")
    pending = distinct_records(proposals, Proposal, key=lambda p: (p.revision.id, p.revision.version))
    nodes = {root.content_id: root}
    while pending:
        ready = tuple(p for p in pending if p.parent_id in nodes)
        if not ready:
            raise ValueError("missing parent or cyclic inheritance")
        for p in ready:
            child = derive(nodes[p.parent_id], p)
            nodes[child.content_id] = child
        pending = tuple(p for p in pending if p not in ready)
    return tuple(nodes.values())
