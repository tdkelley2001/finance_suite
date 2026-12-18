"""Descriptive statistics on recorded financial observations, in opening or nominal dollars."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal, localcontext
from enum import Enum

from moneylab.domain.values import Revision
from moneylab.economics.rates import CALCULATION_CONTEXT
from moneylab.historical._records import CanonicalRecord
from moneylab.projection.results import Observation, Termination

from .execution import Execution, Status
from .paths import Window


PERCENTILES = Revision("decimal-linear-percentiles-n-minus-one", "1")


class Measure(str, Enum):
    NOMINAL = "net_worth"
    REAL = "real_net_worth"

    def read(self, observation):
        value = getattr(observation, self.value)
        if value is None:
            raise ValueError("real summaries require real reporting on the financial plan")
        return value


@dataclass(frozen=True, slots=True)
class Distribution:
    count: int
    minimum: Decimal | None = None
    p05: Decimal | None = None
    p10: Decimal | None = None
    p25: Decimal | None = None
    median: Decimal | None = None
    p75: Decimal | None = None
    p90: Decimal | None = None
    p95: Decimal | None = None
    maximum: Decimal | None = None
    mean: Decimal | None = None
    sample_sd: Decimal | None = None


def describe(values) -> Distribution:
    data = sorted(values)
    n = len(data)
    if not n:
        return Distribution(0)
    if any(not isinstance(x, Decimal) or not x.is_finite() for x in data):
        raise ValueError("descriptive statistics require finite Decimals")

    def quantile(percent):
        i, remainder = divmod((n - 1) * percent, 100)
        if not remainder:
            return data[i]
        return data[i] + (data[i + 1] - data[i]) * remainder / 100

    with localcontext(CALCULATION_CONTEXT):
        mean = sum(data, Decimal(0)) / n
        sd = None if n < 2 else (sum((v - mean) ** 2 for v in data) / (n - 1)).sqrt()
        return Distribution(n, data[0], *(quantile(p) for p in (5, 10, 25, 50, 75, 90, 95)), data[-1], mean, sd)


class Failure(str, Enum):
    INVALID = "invalid_configuration"
    UNSUPPORTED = "unsupported"
    ERROR = "execution_error"


@dataclass(frozen=True, slots=True)
class Outcome(CanonicalRecord):
    window: Window
    status: Status | Failure
    execution: Execution | None = None
    completed_months: int | None = None
    opening: Observation | None = None
    last: Observation | None = None
    termination: Termination | None = None
    diagnostic: str | None = None

    @property
    def terminal(self):
        return self.last if self.status is Status.COMPLETED else None

    @property
    def stop_dates(self):
        if self.termination:
            return self.window.correspondence(self.completed_months)
        return None

    @property
    def deficit(self):
        if self.status is not Status.SHORTFALL:
            return None
        with localcontext(CALCULATION_CONTEXT):
            if self.termination.shortfalls:
                return sum(s.unfunded for s in self.termination.shortfalls)
            return sum(i.amount for i in self.termination.issues)


def summarize(run):
    p = run.projection
    return Outcome(run.execution.source.window, run.status, run.execution, p.completed_months,
                   p.opening, run.last, p.termination)


@dataclass(frozen=True, slots=True)
class Rate:
    numerator: int
    denominator: int

    @property
    def fraction(self):
        with localcontext(CALCULATION_CONTEXT):
            return Decimal(self.numerator) / self.denominator if self.denominator else None


@dataclass(frozen=True, slots=True)
class Boundary:
    elapsed_months: int
    financial_date: date
    distribution: Distribution
    shortfall_free: Rate


@dataclass(frozen=True, slots=True)
class Representatives:
    worst: Window
    best: Window
    nearest_median: Window


def representatives(completed, measure, median):
    if not completed:
        return None

    def value(outcome):
        return measure.read(outcome.terminal)

    # The batch is strictly chronological, so all ties retain the earliest actual start.
    with localcontext(CALCULATION_CONTEXT):
        return Representatives(min(completed, key=value).window, max(completed, key=value).window,
                               min(completed, key=lambda o: abs(value(o) - median)).window)
