"""Reference scheduler. A trial owns all strategies at one path index."""

from dataclasses import dataclass
from decimal import Decimal
from enum import Enum
from time import perf_counter

from moneylab.domain.values import decimal_sum
from moneylab.economics.paths import _check_generation_index
from moneylab.historical._records import CanonicalRecord
from moneylab.projection.path_execution import project_economic_path
from moneylab.projection.portfolio_execution import project_portfolio

from .specification import Environment, Specification, count


class Status(str, Enum):
    COMPLETED = "completed"
    SHORTFALL = "funding_shortfall"
    STOPPED = "policy_or_servicing_stop"
    ERROR = "execution_error"


@dataclass(frozen=True, slots=True)
class Point:
    month: int
    nominal: Decimal
    real: Decimal | None


@dataclass(frozen=True, slots=True)
class Outcome:
    name: str
    status: Status
    completed: int
    terminal: Point | None = None
    shortfall: Decimal | None = None
    trajectory: tuple[Point, ...] = ()
    reason: str | None = None


@dataclass(frozen=True, slots=True)
class Detail:
    name: str
    path_json: str
    financial_json: str
    execution_id: str


@dataclass(frozen=True, slots=True)
class Trial(CanonicalRecord):
    index: int
    outcomes: tuple[Outcome, ...]
    details: tuple[Detail, ...] = ()


@dataclass(frozen=True, slots=True)
class Sample(CanonicalRecord):
    specification: Specification
    environment: Environment
    requested: int
    trials: tuple[Trial, ...]

    def __post_init__(self):
        count(self.requested)
        trials = tuple(sorted(self.trials, key=lambda t: t.index))
        names = tuple(c.name for c in self.specification.cases)
        if len({t.index for t in trials}) != len(trials):
            raise ValueError("duplicate simulation index")
        for t in trials:
            _check_generation_index(0, t.index)
            if t.index >= self.requested or tuple(o.name for o in t.outcomes) != names:
                raise ValueError("trial does not belong to this schedule")
        object.__setattr__(self, "trials", trials)

    @property
    def complete(self):
        return len(self.trials) == self.requested

    @property
    def errors(self):
        return sum(o.status is Status.ERROR for t in self.trials for o in t.outcomes)


@dataclass(slots=True)
class Timing:
    generation: float = 0
    preparation: float = 0
    execution: float = 0
    aggregation: float = 0


def summarize(name, projection, output):
    def point(k):
        o = projection.months[k-1].closing if k else projection.opening
        return Point(k, o.net_worth, o.real_net_worth)

    n, stop = projection.completed_months, projection.termination
    series = tuple(point(k) for k in output.months if k <= n)
    if stop is None:
        return Outcome(name, Status.COMPLETED, n, point(n), trajectory=series)
    issues = tuple(i.code for i in stop.issues)
    funding = bool(stop.shortfalls or (issues and set(issues) == {"insufficient_sleeve_funding"}))
    severity = decimal_sum(x.unfunded for x in stop.shortfalls) if stop.shortfalls else None
    return Outcome(name, Status.SHORTFALL if funding else Status.STOPPED, n, shortfall=severity,
                   trajectory=series, reason=",".join(issues) or "insufficient_funding")


def execute(strategy, path, timing):
    start = perf_counter()
    s = strategy
    bound = s.opening.bind(s.snapshot, path) if s.opening else None
    timing.preparation += perf_counter()-start
    start = perf_counter()
    if bound is None:
        result = project_economic_path(s.snapshot, path, s.exposures, real_activities=s.real_activities)
    else:
        result = project_portfolio(s.snapshot, bound, path=path, exposures=s.exposures,
                                   real_activities=s.real_activities)
    timing.execution += perf_counter()-start
    return result


def trial(spec: Specification, index: int, *, detail=False, timing=None) -> Trial:
    _check_generation_index(0, index)
    timing = timing or Timing()
    paths, outcomes, records = {}, [], []
    for case in spec.cases:
        s = case.strategy
        key = case.source.content_id, s.start, s.months
        try:
            if key not in paths:
                start = perf_counter()
                paths[key] = case.source.path(s.start, s.months, index)
                timing.generation += perf_counter()-start
            path = paths[key]
            result = execute(s, path, timing)
        except (ArithmeticError, ValueError) as exc:
            outcomes.append(Outcome(case.name, Status.ERROR, 0, reason=f"{type(exc).__name__}: {exc}"))
            continue
        start = perf_counter()
        outcomes.append(summarize(case.name, result.projection, spec.output))
        if detail:
            records.append(Detail(case.name, path.to_json(), result.to_json(), result.execution_content_id))
        timing.aggregation += perf_counter()-start
    return Trial(index, tuple(outcomes), tuple(records))


def batches(spec, requested, *, size=32, first=0, reverse=False, detail=False, timing=None):
    """Yield complete slices of [first, requested). Only scheduling depends on size."""
    count(requested)
    count(size)
    if type(first) is not int or not 0 <= first <= requested:
        raise ValueError("invalid first index")
    starts = range(first, requested, size)
    for i in reversed(starts) if reverse else starts:
        yield tuple(trial(spec, j, detail=detail, timing=timing)
                    for j in range(i, min(i+size, requested)))


def fixed(spec: Specification, requested: int, **options) -> Sample:
    env = Environment.current()
    result = Sample(spec, env, requested, tuple(t for group in batches(spec, requested, **options) for t in group))
    if not result.complete:
        raise ValueError("fixed runs must include every requested index")
    return result
