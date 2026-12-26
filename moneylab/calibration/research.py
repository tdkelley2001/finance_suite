"""Portable private calibration studies. Persist and verify by expected content ID."""

from dataclasses import dataclass
from datetime import date
from enum import Enum

from moneylab.domain.values import Revision
from moneylab.economics.parameters import _correlation_ldl
from moneylab.economics.paths import EconomicPath, GeneratedPathMetadata
from moneylab.economics.stochastic import generate_economic_path
from moneylab.historical._records import CanonicalRecord, require_digest
from moneylab.historical.provenance import PermissionStatus
from moneylab.historical.research_catalog import CollectionDefinition

from .alternatives import ParameterSet, Proposal, calibrated, resolve_tree
from .conversion import Construction, construct
from .diagnostics import Diagnostics, diagnose
from .estimates import Result, fit
from .evidence import FIXTURE, PRIVATE, Evidence, Usage, open_evidence
from .holdout import Holdout, Split, validate
from .samples import Interval, Method, Specification


class Status(str, Enum):
    READY = "private_research"
    UNAVAILABLE = "unavailable"
    BLOCKED = "blocked"
    INVALID = "invalid"


@dataclass(frozen=True, slots=True)
class Investigation(CanonicalRecord):
    """Failure to open historical evidence. No estimates or affirmative use claim."""
    definition: CollectionDefinition
    method: Method
    interval: Interval
    status: Status
    reason: str
    methodology: Revision = Revision("private-calibration-investigation", "1")

    def __post_init__(self):
        if self.status not in (Status.BLOCKED, Status.INVALID) or not self.reason:
            raise ValueError("expected a failed investigation")


@dataclass(frozen=True, slots=True)
class Assessment:
    result: Result
    conversion: Construction

    @property
    def status(self):
        if self.conversion.parameters:
            return Status.READY
        if any(f.startswith("conversion/") or f == "invalid-empirical-matrix" for f in self.conversion.failures):
            return Status.INVALID
        return Status.UNAVAILABLE


@dataclass(frozen=True, slots=True)
class Research(CanonicalRecord):
    primary: Assessment
    comparisons: tuple[Assessment, ...]
    diagnostics: Diagnostics | None
    holdout: Holdout | None
    parameter_sets: tuple[ParameterSet, ...]
    methodology: Revision = Revision("private-calibration-study", "1")


def _assess(evidence, spec):
    result = fit(evidence, spec)
    return Assessment(result, construct(result))


def study(evidence: Evidence, primary: Specification, *, comparisons: tuple[Specification, ...] = (),
          splits: tuple[Split, ...] = (), proposals: tuple[Proposal, ...] = ()) -> Research:
    if len({primary, *comparisons}) != 1+len(comparisons):
        raise ValueError("duplicate study specification")
    main = _assess(evidence, primary)
    others = tuple(_assess(evidence, s) for s in sorted(comparisons, key=lambda s: s.content_id))
    training = validate(evidence, primary.method, splits) if splits else None
    if main.status is not Status.READY:
        if proposals:
            raise ValueError("cannot override a failed calibration")
        return Research(main, others, None, training, ())
    root = calibrated(evidence, main.result)
    return Research(main, others, diagnose(evidence, main.result), training, resolve_tree(root, proposals))


def investigate(stores, definition, method, interval=Interval()) -> Research | Investigation:
    """Report a failed preflight without copying machine-specific exception paths."""
    try:
        evidence, = open_evidence(stores, (definition,))
    except PermissionError:
        return Investigation(definition, method, interval, Status.BLOCKED, "unapproved-use-or-access")
    except (ValueError, OSError) as error:
        return Investigation(definition, method, interval, Status.INVALID, type(error).__name__)
    return study(evidence, Specification(evidence.reference, method, interval))


def reopen(evidence: Evidence, payload: str, expected_id: str) -> Research:
    """Rebuild every stage, including proposals, from verified inputs."""
    require_digest(expected_id)
    saved = Research.from_json(payload)
    if saved.content_id != expected_id or saved.to_json() != payload:
        raise ValueError("noncanonical or unexpected study identity")
    splits = tuple(f.split for f in saved.holdout.folds) if saved.holdout else ()
    refit = study(evidence, saved.primary.result.sample.specification,
                  comparisons=tuple(a.result.sample.specification for a in saved.comparisons),
                  splits=splits, proposals=tuple(p.proposal for p in saved.parameter_sets if p.proposal))
    if refit.content_id != expected_id:
        raise ValueError("inconsistent study, permissions or parent chain")
    return refit


@dataclass(frozen=True, slots=True)
class Realization(CanonicalRecord):
    set_id: str
    result_id: str
    usage: Usage
    path: EconomicPath
    innovation_roles: tuple[str, ...]
    methodology: Revision = Revision("indexed-private-realization", "1")

    def __post_init__(self):
        require_digest(self.set_id)
        require_digest(self.result_id)
        if self.usage not in (PRIVATE, FIXTURE):
            raise PermissionError("unreviewed simulation use")
        if not isinstance(self.path.metadata, GeneratedPathMetadata):
            raise ValueError("expected indexed generator metadata")
        active = self.path.metadata.generation.stochastic_series_ids
        if tuple(k for k in active if k in self.innovation_roles) != self.innovation_roles:
            raise ValueError("invalid innovation roles")


def innovation_roles(parameters) -> tuple[str, ...]:
    """Canonical independent columns used by the indexed Gaussian generator."""
    _, pivots = _correlation_ldl(parameters.correlation.rows)
    return tuple(role for role, pivot in zip(parameters.correlation.series_ids, pivots) if pivot)


def realize(parameters: ParameterSet, start_on: date, months: int, *, seed: int, index: int) -> Realization:
    if parameters.usage.private_simulation is not PermissionStatus.PERMITTED:
        raise PermissionError("private simulation lacks permission")
    p = parameters.effective
    path = generate_economic_path(p, start_on, months, master_seed=seed, path_index=index)
    return Realization(parameters.content_id, parameters.result_id, parameters.usage, path, innovation_roles(p))


def reopen_realization(parameters: ParameterSet, payload: str, expected_id: str) -> Realization:
    """Reproduce from a verified parameter set, including software and path identity."""
    saved = Realization.from_json(payload)
    if saved.content_id != expected_id or saved.to_json() != payload or saved.set_id != parameters.content_id:
        raise ValueError("unexpected realization or parameter identity")
    metadata = saved.path.metadata
    generation = metadata.generation
    regenerated = realize(parameters, generation.start_on, generation.horizon_months,
                          seed=metadata.seed, index=metadata.path_index)
    if regenerated.content_id != expected_id:
        raise ValueError("realization or generator environment differs")
    return regenerated


def same_draw_addresses(a: Realization, b: Realization) -> bool:
    """Conservative comparison for regenerated paths. Loadings may still differ."""
    def key(record):
        m = record.path.metadata
        g = m.generation
        return (m.methodology, m.random_algorithm, g.seed_derivation, m.seed, m.path_index,
                g.start_on, g.horizon_months, g.stochastic_series_ids, record.innovation_roles,
                g.numpy_version, g.python_version, g.system, g.machine)
    return key(a) == key(b)
