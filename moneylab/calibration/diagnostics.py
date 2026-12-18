"""Observed characteristics versus fixed, rounded model assumptions."""

from dataclasses import dataclass
from decimal import Decimal, localcontext
from itertools import combinations
from math import prod

from moneylab.domain.values import Revision
from moneylab.economics.statistics import LognormalReference, monthly_log_parameters
from moneylab.historical._records import CanonicalRecord
from moneylab.historical.research_collections import months
from moneylab.historical.series import Period

from .conversion import construct
from .distributions import Distribution, compare
from .estimates import PRECISION, Result, fit, pearson, years
from .evidence import Evidence
from .samples import Coverage, Specification, calendar
from .temporal import Rolling, Temporal, rolling_dependence, temporal


@dataclass(frozen=True, slots=True)
class Growth:
    period: Period
    observed: Decimal
    model_median: Decimal
    model_fifth: Decimal
    model_ninety_fifth: Decimal


@dataclass(frozen=True, slots=True)
class Characteristics:
    role: str
    coverage: Coverage
    monthly: Distribution
    complete_years: tuple[int, ...]
    annual: Distribution
    compounded: tuple[Growth, ...]


@dataclass(frozen=True, slots=True)
class Relationship:
    left: str
    right: str
    n: int
    observed: Decimal | None
    implied: Decimal | None


@dataclass(frozen=True, slots=True)
class Comparison:
    characteristics: tuple[Characteristics, ...]
    joint: Coverage
    relationships: tuple[Relationship, ...]


@dataclass(frozen=True, slots=True)
class ConditionalError:
    """IID Gaussian approximation for the fit, distinct from future process SD."""
    role: str
    n: int
    monthly_log_mean: Decimal
    annual_log_sd: Decimal
    annual_geometric: Decimal


@dataclass(frozen=True, slots=True)
class PairResearch:
    relationship: Relationship
    fisher_z_se: Decimal | None
    rolling: tuple[Rolling, ...]


@dataclass(frozen=True, slots=True)
class Diagnostics(CanonicalRecord):
    result_id: str
    parameter_id: str
    comparison: Comparison
    iid_standard_errors: tuple[ConditionalError, ...]
    temporal: tuple[Temporal, ...]
    pairs: tuple[PairResearch, ...]
    methodology: Revision = Revision("calendar-gaussian-diagnostics", "1")


def _characteristics(item, coverage, values):
    model = monthly_log_parameters(item)
    dates = coverage.dates()
    x = tuple(values[d] for d in dates)
    # Keep even twelve products of minimum positive (1+r) factors away
    # from an artificial -100% observation when converting back to logs.
    with localcontext() as context:
        context.prec = 12 * 78 + 1
        annual = years(dates, x)
    growth = []
    for span in coverage.included:
        # Analytical history may exceed the path generator's horizon limit.
        n = months(span)
        reference = LognormalReference(n * model.mean, Decimal(n).sqrt() * model.standard_deviation)
        z = Decimal("1.644853626951472")
        factor = prod(1+values[d] for d in calendar(span))
        with localcontext() as context:
            context.prec += max(0, -factor.adjusted())
            observed = factor - 1
        growth.append(Growth(span, observed,
                             reference.median_simple_return, reference.quantile(-z), reference.quantile(z)))
    return Characteristics(item.series.id, coverage, compare(x, model), tuple(y for y, _ in annual),
                           compare(tuple(v for _, v in annual), model, 12), tuple(growth))


def _relationship(correlation, joint, logs, a, b):
    ids = correlation.series_ids
    model = correlation.rows[ids.index(a)][ids.index(b)] if a in ids and b in ids else None
    x, y = (tuple(logs[k][d] for d in joint.dates()) for k in (a, b))
    return Relationship(a, b, joint.count, pearson(x, y), model)


def evaluate(evidence, parameters, coverages, joint):
    """Caller supplies the evaluation masks, which may differ from the estimation masks."""
    values = dict(zip(evidence.reference.roles, map(dict, evidence.columns), strict=True))
    stats, logs = [], {}
    for item, coverage in zip(parameters.series, coverages, strict=True):
        role = item.series.id
        column = values[role]
        if any(column[d] == -1 for d in coverage.dates()):
            raise ValueError(f"{role}/incompatible-total-loss")
        stats.append(_characteristics(item, coverage, column))
        logs[role] = {d: (1+column[d]).ln() for d in coverage.dates()}
    relationships = tuple(_relationship(parameters.correlation, joint, logs, a, b)
                          for a, b in combinations(evidence.reference.roles, 2))
    return Comparison(tuple(stats), joint, relationships), values, logs


def _error(estimate):
    n = estimate.log.n
    mean_error = estimate.log.sd / Decimal(n).sqrt()
    return ConditionalError(estimate.role, n, mean_error, estimate.annual_log_sd / Decimal(2*(n-1)).sqrt(),
                            12*(1+estimate.geometric)*mean_error)


def diagnose(evidence: Evidence, result: Result) -> Diagnostics:
    if fit(evidence, result.sample.specification) != result:
        raise ValueError("irreproducible training result")
    parameters = construct(result).require()
    with localcontext(PRECISION):
        sample = result.sample
        comparison, values, logs = evaluate(evidence, parameters, sample.selected, sample.common)
        time = tuple(temporal(c.coverage.included, values[c.role], logs[c.role])
                     for c in comparison.characteristics)
        pairs = tuple(PairResearch(r, Decimal(1)/Decimal(r.n-3).sqrt()
                                   if r.n > 3 and r.observed is not None and abs(r.observed) < 1 else None,
                                   rolling_dependence(sample.common.included, logs[r.left], logs[r.right]))
                      for r in comparison.relationships)
        return Diagnostics(result.content_id, parameters.content_id, comparison,
                           tuple(map(_error, result.selected)), time, pairs)


@dataclass(frozen=True, slots=True)
class Sensitivity(CanonicalRecord):
    results: tuple[Result, ...]
    methodology: Revision = Revision("fixed-source-period-method-comparison", "1")


def sensitivity(evidence: Evidence, specifications: tuple[Specification, ...]) -> Sensitivity:
    """Keep unsuccessful periods visible alongside the estimates and exact masks."""
    if len(specifications) < 2 or len(set(specifications)) != len(specifications):
        raise ValueError("compare at least two distinct specifications")
    return Sensitivity(tuple(fit(evidence, s) for s in sorted(specifications, key=lambda s: s.content_id)))
