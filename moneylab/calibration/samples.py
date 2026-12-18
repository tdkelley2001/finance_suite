"""Explicit retrospective calendar selection and project research policy."""

from dataclasses import dataclass
from datetime import date
from enum import Enum

from moneylab._calendar import month_boundary
from moneylab.domain.values import Revision
from moneylab.historical._records import CanonicalRecord
from moneylab.historical.research_catalog import COSTS
from moneylab.historical.research_collections import Gap, months
from moneylab.historical.series import Period

from .evidence import Evidence, EvidenceReference


class Method(str, Enum):
    MARGINAL = "individual"
    COMMON = "common"
    HYBRID = "hybrid"


class Sufficiency(str, Enum):
    INSUFFICIENT = "insufficient"
    LIMITED = "limited"
    MODERATE = "moderate"
    SUBSTANTIAL = "substantial"
    EXTENSIVE = "extensive"


def classify(count: int) -> Sufficiency:
    if type(count) is not int or count < 0:
        raise ValueError("expected nonnegative sample size")
    return tuple(Sufficiency)[sum(count >= n for n in (36, 120, 240, 360))]


@dataclass(frozen=True, slots=True)
class Interval:
    period: Period | None = None
    trailing_years: int | None = None

    def __post_init__(self):
        p, y = self.period, self.trailing_years
        if p is not None and (not isinstance(p, Period) or p.start_on.day != 1 or p.end_before.day != 1):
            raise ValueError("expected monthly interval")
        if y is not None and (type(y) is not int or y not in (10, 20, 30) or p is None or months(p) != 12*y):
            raise ValueError("trailing windows require exactly 10, 20 or 30 calendar years")

    @classmethod
    def trailing(cls, years: int, end_before: date):
        return cls(Period(month_boundary(end_before, -12 * years), end_before), years)


@dataclass(frozen=True, slots=True)
class Methodology:
    revision: Revision = Revision("empirical-monthly-log-gaussian", "1")
    estimates: Revision = Revision("sample-n-minus-one-pearson-calendar-years", "1")
    alignment: Revision = Revision("available-marginals-synchronized-joint-no-fill", "1")
    sufficiency: Revision = Revision("minimum-36-bands-120-240-360", "1")
    rates: Revision = Revision("nominal-monthly-fractions-separate-inflation", "1")
    costs: Revision = COSTS
    currency: str = "USD"


@dataclass(frozen=True, slots=True)
class Specification(CanonicalRecord):
    source: EvidenceReference
    method: Method
    interval: Interval = Interval()
    methodology: Methodology = Methodology()

    def __post_init__(self):
        if (not isinstance(self.source, EvidenceReference) or not isinstance(self.method, Method)
                or not isinstance(self.interval, Interval) or self.methodology != Methodology()):
            raise ValueError("unsupported calibration specification")


@dataclass(frozen=True, slots=True)
class Coverage:
    included: tuple[Period, ...]
    excluded: tuple[Gap, ...]
    count: int
    classification: Sufficiency

    def __post_init__(self):
        if sum(map(months, self.included)) != self.count or self.classification != classify(self.count):
            raise ValueError("inconsistent sample coverage")

    def dates(self):
        return tuple(d for span in self.included for d in calendar(span))


@dataclass(frozen=True, slots=True)
class Sample(CanonicalRecord):
    specification: Specification
    marginal: tuple[Coverage, ...]
    common: Coverage
    unavailable: tuple[str, ...]

    @property
    def selected(self):
        if self.specification.method is Method.COMMON:
            return (self.common,) * len(self.marginal)
        return self.marginal


def calendar(period):
    return (month_boundary(period.start_on, i) for i in range(months(period)))


def _coverage(reasons):
    runs = []
    n = 0
    for day, reason in reasons:
        n += reason is None
        if not runs or runs[-1][1] != reason:
            runs.append((day, reason))
    ends = [d for d, _ in runs[1:]]
    if runs:
        ends.append(month_boundary(day, 1))
    spans = [(Period(start, end), reason) for (start, reason), end in zip(runs, ends)]
    return Coverage(tuple(p for p, r in spans if r is None),
                    tuple(Gap(p, r) for p, r in spans if r is not None), n, classify(n))


def resolve(evidence: Evidence, spec: Specification) -> Sample:
    if spec.source != evidence.reference:
        raise ValueError("evidence differs from specification")
    p = spec.interval.period
    roles = spec.source.roles
    available = [set(dict(c)) for c in evidence.columns]
    days = set().union(*available)
    gaps = {}
    if (collection := spec.source.collection) is not None:
        for m, h in zip(collection.definition.members, collection.histories, strict=True):
            role = m.mapping.exposure or "inflation"
            gaps[role] = {d: g.reason for g in h.gaps for d in calendar(g.period)}
            if h.nominal:
                days.update(calendar(h.nominal))
    if p:
        days.update(calendar(p))
    grid = tuple(calendar(Period(min(days), month_boundary(max(days), 1)))) if days else ()

    def reason(day, role, dates):
        if p and not p.start_on <= day < p.end_before:
            return "outside-request"
        if day not in dates:
            return gaps.get(role, {}).get(day, "absent")

    marginal = tuple(_coverage((d, reason(d, r, dates)) for d in grid)
                     for r, dates in zip(roles, available))
    joint = set.intersection(*available)
    common = _coverage((d, "outside-request" if p and not p.start_on <= d < p.end_before
                        else None if d in joint else "incomplete-case") for d in grid)
    failures = []
    for role, cov in zip(roles, marginal):
        if cov.count < 36:
            failures.append(f"{role}/insufficient")
        if p and (not cov.included or cov.included[0].start_on != p.start_on
                  or cov.included[-1].end_before != p.end_before
                  or (spec.interval.trailing_years and cov.count != months(p))):
            failures.append(f"{role}/requested-coverage-unavailable")
    if spec.method is not Method.MARGINAL and common.count < 36:
        failures.append("common/insufficient")
    return Sample(spec, marginal, common, tuple(failures))
