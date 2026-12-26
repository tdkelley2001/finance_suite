"""Prespecified comparisons. Do not manufacture pairs from independent streams."""

from dataclasses import dataclass
from decimal import Decimal, localcontext
from enum import Enum

from moneylab.calibration.research import innovation_roles
from moneylab.domain.values import Revision, decimal_value
from moneylab.historical._records import CanonicalRecord

from .execution import Sample, Status
from .outcomes import Basis, Distribution, Frequency, PRECISION, Reporting, distribution, wealth
from .specification import Environment, Gaussian


class Mode(str, Enum):
    IDENTICAL = "same_path"
    SHARED = "shared_innovations"
    INDEPENDENT = "independent"


class Calendar(str, Enum):
    ABSOLUTE = "absolute"
    RELATIVE = "elapsed_months"


@dataclass(frozen=True, slots=True)
class Link(CanonicalRecord):
    mode: Mode
    calendar: Calendar
    baseline: str
    alternative: str
    active: tuple[str, ...]
    innovations: tuple[str, ...]
    environment: Environment


def compatibility(spec, j, *, mode=None, calendar=Calendar.ABSOLUTE):
    """Evaluate invariant address fields once. The scheduler supplies the same index."""
    if (type(j) is not int or not 0 < j < len(spec.cases) or not isinstance(calendar, Calendar)
            or (mode is not None and not isinstance(mode, Mode))):
        raise ValueError("expected a comparison against a named alternative")
    a, b = spec.cases[0], spec.cases[j]
    x, y = a.strategy, b.strategy
    if x.months != y.months or x.snapshot.profile.currency != y.snapshot.profile.currency:
        raise ValueError("comparison requires matching currency and elapsed horizon")
    left, right = a.source, b.source
    active = pivots = ()
    if x.start == y.start and left == right:
        actual = Mode.IDENTICAL
    elif isinstance(left, Gaussian) and isinstance(right, Gaussian) and left.seed != right.seed:
        if x.start != y.start and calendar is Calendar.ABSOLUTE:
            raise ValueError("absolute calendars differ")
        actual = Mode.INDEPENDENT
    elif isinstance(left, Gaussian) and isinstance(right, Gaussian) and x.start == y.start:
        p, q = left.parameters, right.parameters
        active, pivots = p.correlation.series_ids, innovation_roles(p)
        if (not pivots or active != q.correlation.series_ids or pivots != innovation_roles(q)
                or p.methodology != q.methodology
                or tuple(s.series for s in p.series) != tuple(s.series for s in q.series)):
            raise ValueError("incompatible innovations, use explicitly distinct seeds")
        actual = Mode.SHARED
    else:
        raise ValueError("pairing requires compatible paths and absolute dates")
    if mode is not None and mode is not actual:
        raise ValueError("requested comparison does not match verified source relationship")
    return Link(actual, calendar, a.content_id, b.content_id, active, pivots, Environment.current())


@dataclass(frozen=True, slots=True)
class Joint:
    both_complete: int
    baseline_only: int
    alternative_only: int
    neither_complete: int


@dataclass(frozen=True, slots=True)
class Contrast(CanonicalRecord):
    sample_id: str
    relationship: Link
    basis: Basis
    threshold: Decimal
    reporting: Reporting
    eligible_funding: int
    excluded_funding: int
    excluded_wealth: int
    joint: Joint | None
    terminal_change: Distribution | None
    improvement: Frequency | None
    deterioration: Frequency | None
    ties: Frequency | None
    first_stop_change: Distribution | None
    deficit_change: Distribution | None
    difference_of_completed_means: Decimal | None
    methodology: Revision = Revision("baseline-financial-contrasts", "1")


def funding_pair(a, b):
    return all(o.status in (Status.COMPLETED, Status.SHORTFALL) for o in (a, b))


def differences(sample, j, basis):
    """Aligned rows only. Exclude a missing endpoint rather than assigning zero."""
    with localcontext(PRECISION):
        return tuple(wealth(b.terminal, basis)-wealth(a.terminal, basis)
                     for t in sample.trials for a, b in [(t.outcomes[0], t.outcomes[j])]
                     if wealth(a.terminal, basis) is not None and wealth(b.terminal, basis) is not None)


def compare(sample: Sample, j: int, *, mode=None, calendar=Calendar.ABSOLUTE,
            threshold=Decimal(0), options=Reporting()) -> Contrast:
    decimal_value(threshold, minimum=0)
    link = compatibility(sample.specification, j, mode=mode, calendar=calendar)
    if sample.environment != link.environment:
        raise ValueError("comparison requires original environment")
    basis = options.basis
    n = len(sample.trials)
    def endpoints(k):
        return distribution((wealth(t.outcomes[k].terminal, basis) for t in sample.trials), options)
    left, right = endpoints(0), endpoints(j)
    with localcontext(PRECISION):
        change = right.mean-left.mean if left.n and right.n else None
    inputs = sample.content_id, link, basis, threshold, options
    if link.mode is Mode.INDEPENDENT:
        return Contrast(*inputs, 0, n, n, None, None, None, None, None, None, None, change)
    pairs = [(t.outcomes[0], t.outcomes[j]) for t in sample.trials
             if funding_pair(t.outcomes[0], t.outcomes[j])]
    counts = [0]*4
    times, deficits = [], []
    with localcontext(PRECISION):
        for a, b in pairs:
            k = 2*int(a.status is Status.SHORTFALL)+int(b.status is Status.SHORTFALL)
            counts[k] += 1
            if k == 3:
                times.append(b.completed-a.completed)
                if a.shortfall is not None and b.shortfall is not None:
                    deficits.append(b.shortfall-a.shortfall)
    changes = differences(sample, j, basis)
    m = len(changes)
    up = sum(v > threshold for v in changes)
    down = sum(v < threshold.copy_negate() for v in changes)
    return Contrast(*inputs, len(pairs), n-len(pairs), n-m, Joint(*counts), distribution(changes, options),
                    Frequency(up, m), Frequency(down, m), Frequency(m-up-down, m),
                    distribution(times, options), distribution(deficits, options), change)
