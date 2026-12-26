"""Exact empirical populations with explicit denominators and unavailable values."""

from dataclasses import dataclass
from decimal import Context, Decimal, localcontext
from enum import Enum

from moneylab.domain.values import Revision, decimal_value
from moneylab.historical._records import CanonicalRecord

from .execution import Sample, Status


PRECISION = Context(prec=96)
STANDARD = tuple(Decimal(x)/100 for x in (5, 10, 25, 50, 75, 90, 95))


class Basis(str, Enum):
    NOMINAL = "nominal"
    REAL = "real"


@dataclass(frozen=True, slots=True)
class Reporting:
    percentiles: tuple[Decimal, ...] = STANDARD
    tail: Decimal | None = Decimal(".05")
    goal: Decimal | None = None
    basis: Basis = Basis.NOMINAL
    trajectories: bool = True

    def __post_init__(self):
        levels = tuple(self.percentiles)
        for level in levels:
            decimal_value(level, minimum=0)
            if level > 1:
                raise ValueError("percentiles are probabilities")
        if self.tail is not None:
            decimal_value(self.tail)
            if not 0 < self.tail <= 1:
                raise ValueError("invalid tail mass")
        if self.goal is not None:
            decimal_value(self.goal)
        if not isinstance(self.basis, Basis) or type(self.trajectories) is not bool:
            raise ValueError("invalid report options")
        object.__setattr__(self, "percentiles", tuple(sorted(set(levels))))


@dataclass(frozen=True, slots=True)
class Frequency:
    events: int
    eligible: int

    @property
    def rate(self):
        with localcontext(PRECISION):
            return Decimal(self.events)/self.eligible if self.eligible else None


@dataclass(frozen=True, slots=True)
class Distribution:
    n: int
    mean: Decimal | None = None
    median: Decimal | None = None
    sd: Decimal | None = None
    iqr: Decimal | None = None
    minimum: Decimal | None = None
    maximum: Decimal | None = None
    percentiles: tuple[tuple[Decimal, Decimal], ...] = ()
    lower_tail_mean: Decimal | None = None


def quantile(ordered, p):
    """Linear interpolation between adjacent order statistics at (n-1)p."""
    h = (len(ordered)-1)*p
    k = int(h)
    return ordered[k] if k == h else ordered[k]+(h-k)*(ordered[k+1]-ordered[k])


def tail_mean(ordered, p):
    """Integrate the empirical inverse CDF over the lowest p probability mass."""
    mass = p*len(ordered)
    k = int(mass)
    partial = (mass-k)*ordered[k] if k < len(ordered) else 0
    return (sum(ordered[:k])+partial)/mass


def distribution(values, options=Reporting()):
    x = sorted(Decimal(v) for v in values if v is not None)
    n = len(x)
    if not n:
        return Distribution(0)
    with localcontext(PRECISION):
        mean = sum(x)/n
        sd = (sum((v-mean)**2 for v in x)/(n-1)).sqrt() if n > 1 else None
        return Distribution(n, mean, quantile(x, Decimal(".5")), sd,
                            quantile(x, Decimal(".75"))-quantile(x, Decimal(".25")), x[0], x[-1],
                            tuple((p, quantile(x, p)) for p in options.percentiles),
                            tail_mean(x, options.tail) if options.tail else None)


@dataclass(frozen=True, slots=True)
class CrossSection:
    month: int
    nominal: Distribution
    real: Distribution


@dataclass(frozen=True, slots=True)
class Goal:
    reached: Frequency
    first_observed_month: Distribution
    excess_at_first_hit: Distribution


@dataclass(frozen=True, slots=True)
class StrategyReport:
    name: str
    completed: Frequency
    funding_shortfall: Frequency
    other_stops: int
    errors: int
    terminal_nominal_completed: Distribution
    terminal_real_completed: Distribution
    first_shortfall_month: Distribution
    first_deficit: Distribution
    shortfall_duration: None
    by_month: tuple[CrossSection, ...]
    goal: Goal | None


@dataclass(frozen=True, slots=True)
class Report(CanonicalRecord):
    sample_id: str
    requested: int
    executed: int
    options: Reporting
    strategies: tuple[StrategyReport, ...]
    methodology: Revision = Revision("observed-wealth-distributions", "1")


def wealth(point, basis):
    if point is not None:
        return point.nominal if basis is Basis.NOMINAL else point.real


def _strategy(sample, j, options):
    outcomes = [t.outcomes[j] for t in sample.trials]
    valid = [o for o in outcomes if o.status is not Status.ERROR]
    done = [o for o in valid if o.status is Status.COMPLETED]
    stops = [o for o in valid if o.status is Status.SHORTFALL]
    def stats(values):
        return distribution(values, options)

    rows = []
    if options.trajectories:
        for i, k in enumerate(sample.specification.output.months):
            points = [o.trajectory[i] for o in valid if len(o.trajectory) > i]
            rows.append(CrossSection(k, stats(p.nominal for p in points), stats(p.real for p in points)))
    goal = None
    if options.goal is not None:
        hits, eligible = [], 0
        with localcontext(PRECISION):
            for o in valid:
                observations = list(o.trajectory)
                if o.terminal and (not observations or observations[-1] != o.terminal):
                    observations.append(o.terminal)
                observed = [(p.month, wealth(p, options.basis)) for p in observations
                            if wealth(p, options.basis) is not None]
                if observed:
                    eligible += 1
                    hit = next(((k, v-options.goal) for k, v in observed if v >= options.goal), None)
                    if hit:
                        hits.append(hit)
        goal = Goal(Frequency(len(hits), eligible), stats(k for k, _ in hits), stats(v for _, v in hits))
    return StrategyReport(sample.specification.cases[j].name, Frequency(len(done), len(valid)),
                          Frequency(len(stops), len(valid)), len(valid)-len(done)-len(stops),
                          len(outcomes)-len(valid), stats(o.terminal.nominal for o in done),
                          stats(o.terminal.real for o in done), stats(o.completed+1 for o in stops),
                          stats(o.shortfall for o in stops), None, tuple(rows), goal)


def report(sample: Sample, options=Reporting()) -> Report:
    return Report(sample.content_id, sample.requested, len(sample.trials), options,
                  tuple(_strategy(sample, i, options) for i in range(len(sample.specification.cases))))
