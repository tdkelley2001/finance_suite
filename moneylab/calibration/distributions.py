"""Conditional Gaussian research comparisons. All thresholds are fixed ex ante."""

from dataclasses import dataclass
from decimal import Decimal, localcontext
from math import erfc, sqrt

from moneylab.economics.statistics import MonthlyLogParameters

from .estimates import PRECISION, Summary, Vector, centered, mean, summarize


# Standard normal quantiles fixed at 15 places for portable comparisons.
POINTS = tuple((Decimal(p), Decimal(q)) for p, q in (
    (".01", "-2.326347874040841"), (".05", "-1.644853626951472"),
    (".25", "-0.674489750196082"), (".50", "0"),
    (".75", "0.674489750196082"), (".95", "1.644853626951472"),
    (".99", "2.326347874040841"),
))


@dataclass(frozen=True, slots=True)
class Quantile:
    probability: Decimal
    observed: Decimal | None
    implied: Decimal


@dataclass(frozen=True, slots=True)
class Extreme:
    threshold: Decimal
    below: bool
    count: int
    frequency: Decimal | None
    implied_frequency: Decimal


@dataclass(frozen=True, slots=True)
class Distribution:
    simple: Summary
    log: Summary | None
    model_mean: Decimal
    model_sd: Decimal
    model_log_mean: Decimal
    model_log_sd: Decimal
    log_skew: Decimal | None
    log_excess: Decimal | None
    jarque_bera: Decimal | None
    qq: tuple[Quantile, ...]
    extremes: tuple[Extreme, ...]
    downside_rms: Decimal | None
    lower_five_percent_mean: Decimal | None
    model_lower_five_percent_mean: Decimal | None


def _percentile(ordered, p):
    if not ordered:
        return None
    position = (len(ordered)-1)*p
    left = int(position)
    if position == left:
        return ordered[left]
    return ordered[left] + (position-left)*(ordered[left+1]-ordered[left])


def _shape(logs):
    n = len(logs)
    z = centered(logs)
    variance = mean(tuple(v*v for v in z))
    if not variance or n < 3:
        return None, None, None
    skew = mean(tuple(v**3 for v in z)) / variance.sqrt()**3
    if n < 4:
        return skew, None, None
    excess = mean(tuple(v**4 for v in z)) / variance**2 - 3
    jb = n * (skew**2 + excess**2/4) / 6
    return skew, excess, jb


def compare(values: Vector, monthly: MonthlyLogParameters, months: int = 1) -> Distribution:
    """Simple-return percentiles and tail means, log-scale normality diagnostics."""
    ref = monthly.cumulative(months)
    with localcontext(PRECISION):
        if any(not x.is_finite() or x < -1 for x in values):
            raise ValueError("expected finite simple returns of at least -1")
        # A total loss has no finite log. Never fit the remaining observations
        # as if they described the whole month or calendar-year sample.
        if -1 in values:
            log = None
            shape = (None, None, None)
        else:
            logs = tuple((1+x).ln() for x in values)
            log, shape = summarize(logs), _shape(logs)
        ordered = sorted(values)
        qq = tuple(Quantile(p, _percentile(ordered, p), ref.quantile(z)) for p, z in POINTS)
        events = []
        for i in (0, 1, 5, 6):
            q = qq[i]
            low = i < 2
            count = sum(x < q.implied if low else x > q.implied for x in values)
            frequency = Decimal(count)/len(values) if values else None
            chance = (q.probability if low else 1-q.probability) if ref.log_standard_deviation else Decimal(0)
            events.append(Extreme(q.implied, low, count, frequency, chance))
        downside = mean(tuple(min(x, 0)**2 for x in values)).sqrt() if values else None
        tail = mean(tuple(x for x in values if x <= qq[1].observed))
        # Conditional lognormal mean below the model fifth percentile.
        if ref.log_standard_deviation:
            cdf = erfc(float(ref.log_standard_deviation - POINTS[1][1]) / sqrt(2)) / 2
            model_tail = ((1 + ref.expected_simple_return) * Decimal(format(cdf, ".14g")) / POINTS[1][0] - 1
                          if cdf > 0 else None)
        else:
            model_tail = ref.median_simple_return
        return Distribution(summarize(values), log, ref.expected_simple_return,
                            ref.simple_return_standard_deviation, ref.log_mean, ref.log_standard_deviation,
                            *shape, qq, tuple(events), downside, tail, model_tail)
