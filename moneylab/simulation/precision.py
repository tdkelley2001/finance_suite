"""Precommitted finite looks. Uncertainty refers only to conditional Monte Carlo sampling."""

from dataclasses import dataclass
from decimal import Decimal, ROUND_CEILING, localcontext
from enum import Enum

from moneylab.domain.values import Revision, identifier, integer
from moneylab.historical._records import CanonicalRecord

from .comparisons import Mode, compatibility, differences, funding_pair
from .execution import Sample, Status, batches
from .outcomes import Basis, PRECISION, quantile, tail_mean, wealth
from .specification import Environment, Gaussian, count


class Metric(str, Enum):
    SHORTFALL = "shortfall_probability"
    COMPLETION = "completion_probability"
    MEAN = "completed_mean"
    QUANTILE = "completed_quantile"
    LOWER_TAIL = "completed_lower_tail_mean"
    PAIRED_MEAN = "paired_terminal_mean"
    PAIRED_QUANTILE = "paired_terminal_quantile"
    PAIRED_BINARY = "paired_shortfall_probability_change"


PAIRED = (Metric.PAIRED_MEAN, Metric.PAIRED_QUANTILE, Metric.PAIRED_BINARY)
PROBABILITIES = (Metric.SHORTFALL, Metric.COMPLETION, Metric.PAIRED_BINARY)


def _finite(value):
    if not isinstance(value, Decimal) or not value.is_finite():
        raise ValueError("expected a finite Decimal")


@dataclass(frozen=True, slots=True)
class Bounds:
    low: Decimal
    high: Decimal
    justification: str

    def __post_init__(self):
        _finite(self.low)
        _finite(self.high)
        identifier(self.justification)
        if self.low >= self.high:
            raise ValueError("unordered support")


@dataclass(frozen=True, slots=True)
class Target:
    metric: Metric
    absolute: Decimal
    relative: Decimal = Decimal(0)
    case: int = 0
    basis: Basis = Basis.NOMINAL
    probability: Decimal | None = None
    support: Bounds | None = None
    primary: bool = True

    def __post_init__(self):
        integer(self.case, minimum=0)
        _finite(self.absolute)
        _finite(self.relative)
        if (not isinstance(self.metric, Metric) or not isinstance(self.basis, Basis)
                or type(self.primary) is not bool or min(self.absolute, self.relative) < 0
                or max(self.absolute, self.relative) == 0 or self.relative >= 1
                or (self.metric in PAIRED and not self.case)):
            raise ValueError("invalid convergence target")
        if self.support is not None and (not isinstance(self.support, Bounds) or self.metric in PROBABILITIES):
            raise ValueError("invalid external bounds")
        if self.metric in (Metric.QUANTILE, Metric.PAIRED_QUANTILE, Metric.LOWER_TAIL):
            _finite(self.probability)
            if not 0 < self.probability < 1:
                raise ValueError("invalid quantile or tail mass")
        elif self.probability is not None:
            raise ValueError("unexpected probability")


@dataclass(frozen=True, slots=True)
class Plan(CanonicalRecord):
    targets: tuple[Target, ...]
    looks: tuple[int, ...]
    minimum: int
    confidence: Decimal = Decimal(".95")
    methodology: Revision = Revision("finite-looks-hoeffding-dkw", "1")

    def __post_init__(self):
        targets, looks = tuple(self.targets), tuple(self.looks)
        _finite(self.confidence)
        count(self.minimum)
        if (not 0 < self.confidence < 1 or not targets or not all(isinstance(t, Target) for t in targets)
                or not any(t.primary for t in targets) or not looks or len(set(targets)) != len(targets)
                or tuple(sorted(set(map(count, looks)))) != looks or self.minimum > looks[-1]
                or self.methodology != Revision("finite-looks-hoeffding-dkw", "1")):
            raise ValueError("invalid prespecified precision plan")
        object.__setattr__(self, "targets", targets)
        object.__setattr__(self, "looks", looks)

    @property
    def maximum(self):
        return self.looks[-1]

    @property
    def alpha(self):
        with localcontext(PRECISION):
            return ((1-self.confidence)/(len(self.targets)*len(self.looks))).next_minus()


def profile(name):
    """Engineering examples for one 95% shortfall objective."""
    tolerance, looks = {
        "quick": (".02", (500, 1500, 3500, 7000)),
        "standard": (".01", (2000, 10000, 26000, 50000)),
        "research": (".0025", (10000, 100000, 410000, 1000000)),
    }[name]
    return Plan((Target(Metric.SHORTFALL, Decimal(tolerance)),), looks, looks[0])


@dataclass(frozen=True, slots=True)
class Interval:
    eligible: int
    estimate: Decimal | None
    lower: Decimal | None
    upper: Decimal | None
    precise: bool
    reason: str


def radius(n, alpha):
    count(n)
    _finite(alpha)
    if not 0 < alpha < 1:
        raise ValueError("invalid error allocation")
    with localcontext(PRECISION):
        # Round the concentration radius outward, including intermediate operations.
        ratio = (2/alpha).next_plus()
        return ((ratio.ln().next_plus()/(2*n)).next_plus()).sqrt().next_plus()


def interval(target, values, alpha):
    """One prespecified look on IID eligible observations. No distribution fitting."""
    x = tuple(Decimal(v) for v in values)
    n = len(x)
    if not n:
        return Interval(0, None, None, None, False, "no-eligible-observations")
    if not all(v.is_finite() for v in x):
        raise ValueError("invalid statistical data")
    with localcontext(PRECISION):
        r = radius(n, alpha)
        t, p = target.metric, target.probability
        lower = upper = None
        bounds = target.support
        if t in PROBABILITIES:
            bounds = Bounds(Decimal(-1 if t is Metric.PAIRED_BINARY else 0), Decimal(1), "indicator range")
            if any(v not in (-1, 0, 1) for v in x):
                raise ValueError("invalid indicator")
        if bounds and (min(x) < bounds.low or max(x) > bounds.high):
            raise ValueError("observation contradicts asserted support")
        if t in (Metric.QUANTILE, Metric.PAIRED_QUANTILE):
            ordered = sorted(x)
            estimate = quantile(ordered, p)
            def inverse(u):
                return ordered[int((n*u).to_integral_value(rounding=ROUND_CEILING))-1]
            if p-r > 0:
                lower = inverse(p-r)
            elif bounds:
                lower = bounds.low
            if p+r < 1:
                upper = inverse(p+r)
            elif bounds:
                upper = bounds.high
        elif t is Metric.LOWER_TAIL:
            ordered = sorted(x)
            estimate = tail_mean(ordered, p)
            if n*p < 2:
                return Interval(n, estimate, None, None, False, "insufficient-tail")
            if bounds:
                # Integrate the inverse CDF envelope over [0,p].
                def integral(u):
                    mass = max(Decimal(0), min(Decimal(1), u))
                    return mass*tail_mean(ordered, mass) if mass else Decimal(0)
                lower = (bounds.low*min(r, p)+integral(p-r))/p
                upper = (integral(p+r)-integral(r)+bounds.high*min(p, max(0, p+r-1)))/p
        else:
            estimate = sum(x)/n
            if bounds:
                margin = (bounds.high-bounds.low)*r
                lower = max(bounds.low, estimate-margin)
                upper = min(bounds.high, estimate+margin)
        if lower is None or upper is None:
            reason = "insufficient-rank-coverage" if t in (Metric.QUANTILE, Metric.PAIRED_QUANTILE) else "unsupported-unbounded"
            return Interval(n, estimate, lower, upper, False, reason)
        # Use the smallest magnitude consistent with the interval for relative precision.
        floor = 0 if lower <= 0 <= upper else min(abs(lower), abs(upper))
        precise = max(abs(estimate-lower), abs(upper-estimate)) <= max(target.absolute, target.relative*floor)
        return Interval(n, estimate, lower, upper, precise, "precision-met" if precise else "too-wide")


def validate_plan(spec, plan):
    if not all(isinstance(c.source, Gaussian) for c in spec.cases):
        raise ValueError("precision requires independent indexed stochastic trials")
    for t in plan.targets:
        if t.case >= len(spec.cases):
            raise ValueError("unknown target case")
        if t.metric in PAIRED and compatibility(spec, t.case).mode is Mode.INDEPENDENT:
            raise ValueError("paired inference requires verified paired streams")


def values(sample, t):
    j = t.case
    if t.metric in (Metric.PAIRED_MEAN, Metric.PAIRED_QUANTILE):
        return differences(sample, j, t.basis)
    if t.metric is Metric.PAIRED_BINARY:
        return tuple(int(b.status is Status.SHORTFALL)-int(a.status is Status.SHORTFALL)
                     for row in sample.trials for a, b in [(row.outcomes[0], row.outcomes[j])]
                     if funding_pair(a, b))
    observations = (row.outcomes[j] for row in sample.trials)
    if t.metric in PROBABILITIES:
        event = Status.SHORTFALL if t.metric is Metric.SHORTFALL else Status.COMPLETED
        return tuple(int(o.status is event) for o in observations
                     if o.status in (Status.COMPLETED, Status.SHORTFALL))
    return tuple(v for o in observations if (v := wealth(o.terminal, t.basis)) is not None)


@dataclass(frozen=True, slots=True)
class Look:
    n: int
    intervals: tuple[Interval, ...]
    reason: str


def assess(sample, plan):
    validate_plan(sample.specification, plan)
    n = len(sample.trials)
    if (sample.errors or n not in plan.looks or sample.environment != Environment.current()
            or any(t.index != i for i, t in enumerate(sample.trials))):
        raise ValueError("inference requires an error-free compatible scheduled prefix")
    intervals = tuple(interval(t, values(sample, t), plan.alpha) for t in plan.targets)
    required = [i for t, i in zip(plan.targets, intervals) if t.primary]
    if n < plan.minimum:
        reason = "below-minimum"
    elif all(i.precise for i in required):
        reason = "converged"
    elif any(i.reason == "unsupported-unbounded" for i in required):
        reason = "unsupported"
    elif n == plan.maximum:
        reason = "maximum"
    else:
        reason = "continue"
    return Look(n, intervals, reason)


@dataclass(frozen=True, slots=True)
class Analysis(CanonicalRecord):
    sample: Sample
    plan: Plan
    history: tuple[Look, ...]
    reason: str


def adaptive(spec, plan, *, size=32, budget=None) -> Analysis:
    validate_plan(spec, plan)
    limit = plan.maximum if budget is None else min(plan.maximum, count(budget))
    history, rows = [], []
    env = Environment.current()
    for look in plan.looks:
        for group in batches(spec, min(limit, look), first=len(rows), size=size):
            rows.extend(group)
            if any(o.status is Status.ERROR for r in group for o in r.outcomes):
                return Analysis(Sample(spec, env, plan.maximum, tuple(rows)), plan, tuple(history), "execution-error")
        sample = Sample(spec, env, plan.maximum, tuple(rows))
        if look > limit:
            return Analysis(sample, plan, tuple(history), "resource-limit")
        history.append(assess(sample, plan))
        if history[-1].reason not in ("below-minimum", "continue"):
            return Analysis(sample, plan, tuple(history), history[-1].reason)
