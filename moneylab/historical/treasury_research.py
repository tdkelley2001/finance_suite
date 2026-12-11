"""Offline comparisons of reconstructed Treasury returns and published annual evidence."""

from collections import defaultdict
import argparse
from datetime import date
from itertools import combinations
import json
from math import expm1, fsum, log1p, sqrt
from statistics import correlation, mean, stdev
from pathlib import Path
import sys

from moneylab._calendar import month_boundary
from moneylab.fixed_income.treasury_returns import StrategyKind

from ._records import HistoricalDataError
from .provenance import DataUse
from .series import Frequency, Measurement, PriceBasis, Unit
from .storage import HistoricalStore
from .treasury_reconstruction import load_reconstruction, resolve_release


DAMODARAN_SERIES = "damodaran-treasury-10y-total-return"


def geometric_return(values, periods_per_year):
    if not values:
        return None
    if -1. in values:
        return -1.
    return expm1(fsum(log1p(value) for value in values) * periods_per_year / len(values))


def annual_returns(strategy, calendar):
    """Compound complete synchronized calendar years of monthly returns."""
    years = defaultdict(list)
    for row, opening, closing in zip(strategy.observations, calendar.boundaries[:-1], calendar.boundaries[1:], strict=True):
        if month_boundary(closing.cutoff, 0) != row.month or month_boundary(opening.cutoff, 1) != row.month:
            raise HistoricalDataError("monthly evidence has incompatible calendar boundaries")
        years[row.month.year].append((row, opening.observed_on, closing.observed_on))
    results = {}
    for year, rows in years.items():
        if (tuple(row.month.month for row, _, _ in rows) != tuple(range(1, 13))
                or any(row.value is None or start is None or end is None or start >= end for row, start, end in rows)
                or any(left[2] != right[1] for left, right in zip(rows, rows[1:]))):
            continue
        values = [float(row.value) for row, _, _ in rows]
        results[year] = geometric_return(values, 12)
    return results


def _correlation(left, right):
    return correlation(left, right) if len(left) > 1 and len(set(left)) > 1 and len(set(right)) > 1 else None


def compare_annual(reconstructed, published):
    years = sorted(reconstructed.keys() & published.keys())
    if not years:
        return {"years": []}
    left = [reconstructed[year] for year in years]
    right = [published[year] for year in years]
    delta = [a - b for a, b in zip(left, right)]
    largest = sorted(zip(years, delta), key=lambda row: (-abs(row[1]), row[0]))[:5]
    return {
        "years": years,
        "reconstructed": {"mean": mean(left), "geometric": geometric_return(left, 1),
                          "sample_volatility": stdev(left) if len(years) > 1 else None},
        "published": {"mean": mean(right), "geometric": geometric_return(right, 1),
                      "sample_volatility": stdev(right) if len(years) > 1 else None},
        "correlation": _correlation(left, right),
        "mean_difference": mean(delta),
        "mean_absolute_difference": mean(map(abs, delta)),
        "root_mean_squared_difference": sqrt(mean(value * value for value in delta)),
        "largest": [{"year": year, "difference": difference} for year, difference in largest],
    }


def wealth_segments(rows):
    """Return separate wealth sequences for contiguous usable monthly segments."""
    result, current = [], []
    wealth, previous = 1., None
    for month, value in rows:
        if value is None or (previous and month != month_boundary(previous, 1)):
            if current:
                result.append(tuple(current))
            current, wealth = [], 1.
        if value is not None:
            wealth *= 1 + value
            current.append((month, wealth))
        previous = month
    if current:
        result.append(tuple(current))
    return tuple(result)


def maximum_drawdown(segments):
    drawdown = 0.
    for segment in segments:
        peak = 1.
        for _, wealth in segment:
            peak = max(peak, wealth)
            drawdown = min(drawdown, wealth / peak - 1)
    return drawdown


def portfolio_statistics(evidence):
    strategies = {item.reference.revision.id: item for item in evidence.strategies}
    portfolios = [item for item in evidence.strategies if item.strategy.kind is StrategyKind.PORTFOLIO]
    if not portfolios:
        return {"months": []}
    values = {item.reference.revision.id: {row.month: float(row.value) for row in item.observations if row.value is not None}
              for item in portfolios}
    months = sorted(set.intersection(*(set(rows) for rows in values.values())))
    if not months:
        return {"months": []}
    common = {key: [rows[month] for month in months] for key, rows in values.items()}
    reports = {}
    for item in portfolios:
        key = item.reference.revision.id
        returns = common[key]
        durations = [{row.month: row.bond.opening_duration for row in strategies[ref.revision.id].observations
                      if row.bond is not None} for ref in item.components]
        reports[key] = {
            "geometric_annualized_return": geometric_return(returns, 12),
            "annualized_sample_volatility": stdev(returns) * sqrt(12) if len(returns) > 1 else None,
            "worst_month": min(returns), "best_month": max(returns),
            "maximum_drawdown": maximum_drawdown(wealth_segments(zip(months, returns))),
            "average_opening_duration": mean(group[month] for group in durations for month in months),
            "average_target_maturity": mean(item.strategy.maturities),
            "market_weight_numerator": 1, "market_weight_denominator": len(item.components),
        }
    return {
        "months": [month.isoformat() for month in months],
        "portfolios": reports,
        "correlations": [{"left": a, "right": b, "correlation": _correlation(common[a], common[b])}
                         for a, b in combinations(common, 2)],
    }


def research_report(store, release, benchmark_store, benchmark_release):
    """Compare exact local releases without making the benchmark an input to the investment history."""
    reconstructed, evidence = load_reconstruction(store, release)
    if not reconstructed.assess_usage(DataUse.INTERNAL_RESEARCH).explicitly_permitted:
        raise HistoricalDataError("comparison requires permitted reconstructed returns")
    benchmark = benchmark_store.load_release(benchmark_release.revision, expected_content_id=benchmark_release.content_id,
                                             series_ids=(DAMODARAN_SERIES,))
    series, = benchmark.series
    definition = series.definition
    if (not benchmark.assess_usage(DataUse.INTERNAL_RESEARCH).explicitly_permitted
            or definition.measurement is not Measurement.TOTAL_RETURN or definition.frequency is not Frequency.ANNUAL
            or definition.unit is not Unit.FRACTION or definition.adjustments.price_basis is not PriceBasis.NOMINAL
            or definition.currency != "USD"):
        raise HistoricalDataError("benchmark requires permitted nominal USD annual total returns")
    observed = {row.period.start_on.year: float(row.value) for row in series.observations if row.value is not None}
    ten_year = next((item for item in evidence.strategies
                     if item.strategy.kind is StrategyKind.PAR and item.strategy.maturities == (10,)), None)
    if ten_year is None:
        raise HistoricalDataError("comparison requires the reconstructed ten-year par strategy")
    sample_months = (date(1981, 9, 1), date(1981, 11, 1), date(2020, 3, 1),
                     date(2022, 9, 1), date(2023, 11, 1), date(2024, 12, 1))
    selected = {month.isoformat(): {} for month in sample_months}
    for item in evidence.strategies:
        if item.strategy.kind is not StrategyKind.PORTFOLIO and item.strategy.maturities not in ((1,), (5,), (30,)):
            continue
        for row in item.observations:
            if row.month in sample_months:
                selected[row.month.isoformat()][item.reference.revision.id] = float(row.value) if row.value is not None else None
    return {
        "return_release": release.content_id, "benchmark_release": benchmark_release.content_id,
        "benchmark_series": series.reference.content_id, "reconstructed_series": ten_year.reference.content_id,
        "annual_comparison": compare_annual(annual_returns(ten_year, evidence.calendar), observed),
        "portfolio_comparison": portfolio_statistics(evidence),
        "selected_months": selected,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--release", required=True)
    parser.add_argument("--benchmark-root", type=Path, required=True)
    parser.add_argument("--benchmark-release", required=True)
    parser.add_argument("--report", type=Path)
    args = parser.parse_args(argv)
    try:
        store, benchmark = HistoricalStore(args.root), HistoricalStore(args.benchmark_root)
        report = research_report(store, resolve_release(store, args.release), benchmark,
                                 resolve_release(benchmark, args.benchmark_release))
        payload = json.dumps(report, indent=2, allow_nan=False) + "\n"
        if args.report:
            args.report.write_text(payload, encoding="utf-8")
        else:
            print(payload, end="")
        return 0
    except (ValueError, OSError) as exc:
        print(f"Treasury comparison failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
