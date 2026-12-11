"""Offline comparisons with the retained French U.S. monthly RF benchmark."""

from datetime import date
from math import sqrt
from statistics import correlation, mean, stdev

from ._records import HistoricalDataError
from .bill_reconstruction import load_bill_reconstruction
from .provenance import DataUse
from .series import Frequency, Measurement, PriceBasis, Timing, Unit
from .treasury_research import geometric_return


FRENCH_RF = "french-us-risk-free-return"
FRENCH_BREAK = date(2024, 6, 1)


def monthly_comparison(reconstructed, reference, months):
    sample = sorted(set(months) & reconstructed.keys() & reference.keys())
    if not sample:
        return {"months": [], "count": 0}
    left = [reconstructed[month] for month in sample]
    right = [reference[month] for month in sample]
    delta = [a - b for a, b in zip(left, right)]
    largest = sorted(zip(sample, delta), key=lambda item: (-abs(item[1]), item[0]))[:5]

    def profile(values):
        return {
            "mean_monthly": mean(values), "geometric_annualized": geometric_return(values, 12),
            "annualized_monthly_sample_volatility": stdev(values) * sqrt(12) if len(values) > 1 else None,
        }

    return {
        "months": [month.isoformat() for month in sample],
        "count": len(sample),
        "strategy": profile(left),
        "french_rf": profile(right),
        "correlation": correlation(left, right) if len(set(left)) > 1 and len(set(right)) > 1 else None,
        "mean_signed_difference": mean(delta),
        "mean_absolute_difference": mean(map(abs, delta)),
        "root_mean_squared_difference": sqrt(mean(value * value for value in delta)),
        "largest": [{"month": month.isoformat(), "difference": difference} for month, difference in largest],
    }


def compare_bill_returns(store, release, benchmark_store, benchmark_release):
    dataset, evidence = load_bill_reconstruction(store, release)
    benchmark = benchmark_store.load_release(benchmark_release.revision, expected_content_id=benchmark_release.content_id,
                                             series_ids=(FRENCH_RF,))
    french, = benchmark.series
    definition = french.definition
    if (definition.measurement is not Measurement.RISK_FREE_RETURN or definition.unit is not Unit.FRACTION
            or definition.frequency is not Frequency.MONTHLY or definition.timing is not Timing.CALENDAR_PERIOD
            or definition.currency != "USD" or definition.adjustments.price_basis is not PriceBasis.NOMINAL
            or not all(item.assess_usage(DataUse.INTERNAL_RESEARCH).explicitly_permitted for item in (dataset, benchmark))):
        raise HistoricalDataError("comparison requires eligible nominal USD monthly French RF holding-period returns")
    bench = {item.period.start_on: float(item.value) for item in french.observations if item.value is not None}
    strategies = {item.strategy.revision.id: {row.month: float(row.value) for row in item.months if row.value is not None}
                  for item in evidence.strategies}
    common = set(bench).intersection(*(set(values) for values in strategies.values()))
    ibbotson = {month for month in common if month < FRENCH_BREAK}
    index = common - ibbotson
    environments = (date(2006, 7, 1), date(2008, 10, 1), date(2015, 1, 1),
                    date(2020, 4, 1), date(2022, 9, 1), date(2023, 7, 1), date(2024, 9, 1))
    return {
        "reconstructed_release": release.content_id,
        "benchmark_release": benchmark_release.content_id,
        "benchmark_series": french.reference.content_id,
        "common_months": [month.isoformat() for month in sorted(common)],
        "benchmark_construction_change": FRENCH_BREAK.isoformat(),
        "strategies": {
            key: {
                "common": monthly_comparison(values, bench, common),
                "pairwise_available": monthly_comparison(values, bench, values),
                "common_ibbotson": monthly_comparison(values, bench, ibbotson),
                "common_ice_bofa": monthly_comparison(values, bench, index),
            } for key, values in strategies.items()
        },
        "environments": {month.isoformat(): {key: values.get(month) for key, values in strategies.items()}
                         for month in environments},
    }
