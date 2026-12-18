"""Calendar-aware diagnostics. Reset wealth peaks and lag addresses at every gap."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from moneylab._calendar import month_boundary
from moneylab.historical.research_collections import months
from moneylab.historical.series import Period

from .estimates import deviation, pearson
from .samples import calendar


@dataclass(frozen=True, slots=True)
class Point:
    end_before: date
    value: Decimal | None


@dataclass(frozen=True, slots=True)
class Rolling:
    width: int
    points: tuple[Point, ...]


@dataclass(frozen=True, slots=True)
class Lag:
    months: int
    pairs: int
    log: Decimal | None
    squared_log: Decimal | None
    squared_simple: Decimal | None


@dataclass(frozen=True, slots=True)
class Drawdown:
    period: Period
    depth: Decimal
    longest_underwater: int
    still_underwater: int


@dataclass(frozen=True, slots=True)
class Temporal:
    annualized_volatility: tuple[Rolling, ...]
    persistence: tuple[Lag, ...]
    drawdowns: tuple[Drawdown, ...]


def _drawdown(period, values):
    high = wealth = Decimal(1)
    depth = Decimal(0)
    longest = current = 0
    for x in values:
        wealth *= 1+x
        high = max(high, wealth)
        depth = min(depth, wealth/high-1)
        current = current+1 if wealth < high else 0
        longest = max(longest, current)
    return Drawdown(period, depth, longest, current)


def _rolling(segments, widths, blocks, statistic):
    result = []
    for width in widths:
        points = []
        for span, columns in zip(segments, blocks, strict=True):
            for end in range(width, months(span)+1):
                value = statistic(*(column[end-width:end] for column in columns))
                points.append(Point(month_boundary(span.start_on, end), value))
        result.append(Rolling(width, tuple(points)))
    return tuple(result)


def rolling_dependence(segments, a, b):
    blocks = tuple(tuple(tuple(col[d] for d in calendar(span)) for col in (a, b)) for span in segments)
    return _rolling(segments, (36, 60), blocks, pearson)


def temporal(segments, returns, logs):
    blocks = tuple(tuple(logs[d] for d in calendar(span)) for span in segments)
    simple = tuple(tuple(returns[d] for d in calendar(span)) for span in segments)
    vol = _rolling(segments, (12, 36, 60), tuple((x,) for x in blocks),
                   lambda x: Decimal(12).sqrt()*deviation(x))
    lags = []
    for lag in (1, 3, 6, 12):
        x = tuple(v for block in blocks for v in block[:-lag])
        y = tuple(v for block in blocks for v in block[lag:])
        a = tuple(v*v for block in simple for v in block[:-lag])
        b = tuple(v*v for block in simple for v in block[lag:])
        lags.append(Lag(lag, len(x), pearson(x, y),
                        pearson(tuple(v*v for v in x), tuple(v*v for v in y)), pearson(a, b)))
    return Temporal(vol, tuple(lags), tuple(_drawdown(p, v) for p, v in zip(segments, simple)))
