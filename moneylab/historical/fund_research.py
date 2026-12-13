"""Compare filed fund returns with exact offline Treasury, bill and French RF evidence."""

import argparse
import json
from math import sqrt
from pathlib import Path
from statistics import correlation, mean, stdev
import sys
from time import perf_counter

from moneylab import _codec
from moneylab._calendar import month_boundary
from moneylab.domain.values import Revision
from moneylab.fixed_income.treasury_returns import DEFAULT_STRATEGIES as TREASURIES

from ._records import HistoricalDataError
from .bill_reconstruction import DEFAULT_STRATEGIES as BILLS, load_bill_reconstruction
from .bill_research import FRENCH_RF
from .coverage import common_coverage, inspect_coverage
from .funds import BY_TICKER, COLLECTION, FUNDS
from .provenance import DataUse
from .series import CostBasis, Distributions, Frequency, Measurement, Normalization, PriceBasis, Seasonality, Timing, Unit
from .storage import HistoricalStore
from .treasury_reconstruction import load_reconstruction, resolve_release
from .treasury_research import geometric_return, maximum_drawdown, wealth_segments


PORTFOLIOS = (("VGSH", "short"), ("VGIT", "intermediate"), ("VGIT", "extended-intermediate"), ("VGLT", "long"))
ENVIRONMENTS = ("2020-03", "2022-09", "2023-11", "2024-12", "2025-09", "2026-03")


def monthly_statistics(months, values):
    """Complete-case moments. Restart wealth after every gap when computing drawdown."""
    return {
        "mean_monthly": mean(values),
        "geometric_annualized": geometric_return(values, 12),
        "annualized_volatility": stdev(values) * sqrt(12) if len(values) > 1 else None,
        "maximum_drawdown": maximum_drawdown(wealth_segments(zip(months, values, strict=True))),
    }


def _usable(series, measurement, cost):
    d = series.definition
    if (d.frequency is not Frequency.MONTHLY or d.timing is not Timing.CALENDAR_PERIOD
            or d.measurement is not measurement or d.unit is not Unit.FRACTION or d.currency != "USD"
            or d.adjustments.price_basis is not PriceBasis.NOMINAL or d.adjustments.cost_basis is not cost
            or d.adjustments.seasonality is Seasonality.ADJUSTED
            or measurement is Measurement.TOTAL_RETURN and d.adjustments.distributions is not Distributions.INCLUDED):
        raise HistoricalDataError("comparison requires compatible monthly nominal USD return and cost conventions")
    return {row.period.start_on: float(row.value) for row in series.observations if row.value is not None}


def compare_monthly(observed, comparator, *, risk_free=False):
    """Align on usable reference months. All differences are fund minus comparator, in fractions."""
    fund = _usable(observed, Measurement.TOTAL_RETURN, CostBasis.NET)
    other = (_usable(comparator, Measurement.RISK_FREE_RETURN, CostBasis.UNKNOWN) if risk_free else
             _usable(comparator, Measurement.TOTAL_RETURN, CostBasis.GROSS))
    months = sorted(fund.keys() & other.keys())
    coverage = common_coverage((observed, comparator))
    result = {
        "observed": observed.reference.content_id, "comparator": comparator.reference.content_id,
        "comparator_id": comparator.definition.revision.id, "count": len(months),
        "segments": json.loads(_codec.dumps(coverage.complete_segments)),
    }
    if not months:
        return result
    left = [fund[d] for d in months]
    right = [other[d] for d in months]
    active = [a - b for a, b in zip(left, right)]
    a, b = monthly_statistics(months, left), monthly_statistics(months, right)

    def detail(day):
        return {"month": day.isoformat()[:7], "fund": fund[day], "reference": other[day],
                "difference": fund[day] - other[day]}

    result.update(
        fund=a, reference=b,
        correlation=correlation(left, right) if len(set(left)) > 1 and len(set(right)) > 1 else None,
        mean_signed_difference=mean(active), mean_absolute_difference=mean(map(abs, active)),
        root_mean_squared_difference=sqrt(mean(x * x for x in active)),
        tracking_difference=a["geometric_annualized"] - b["geometric_annualized"],
        tracking_error=stdev(active) * sqrt(12) if len(months) > 1 else None,
        largest=[detail(day) for day in sorted(months, key=lambda d: (-abs(fund[d] - other[d]), d))[:5]],
        environments=[detail(day) for day in months if day.isoformat()[:7] in ENVIRONMENTS],
    )
    return result


def _profile(fund, series):
    fund.require_series(series)
    coverage = inspect_coverage(series)
    filings = {f.accession: f for row in series.observations for f in row.filings}
    lags = [(row.vintage_on - row.source_on).days for row in series.observations if row.value is not None]
    return {
        "identity": json.loads(_codec.dumps(fund)), "series": json.loads(_codec.dumps(series.reference)),
        "coverage": json.loads(_codec.dumps(coverage)),
        "usable": coverage.observation_count - coverage.explicit_missing_count,
        "filing_lag_days": [min(lags), max(lags)] if lags else [],
        "filings": len(filings), "amendments": sum(row.form == "NPORT-P/A" for row in filings.values()),
        "overlapping_months": [row.period.start_on.isoformat() for row in series.observations if len(row.filings) > 1],
        "artifacts": {a.name: a.content_id for a in series.artifacts},
    }


def _portfolio_details(item, catalog, fund, calendar):
    available = {row.period.start_on for row in fund.observations if row.value is not None}
    months = {row.month for row in item.observations if row.value is not None} & available
    durations = [row.bond.opening_duration for ref in item.components for row in catalog[ref.revision.id].observations
                 if row.month in months and row.bond is not None]
    if len(durations) != len(months) * len(item.components):
        raise HistoricalDataError("incomplete Treasury constituent duration evidence")
    boundaries = set()
    for row, opening, closing in zip(item.observations, calendar.boundaries[:-1], calendar.boundaries[1:], strict=True):
        if row.month not in months:
            continue
        for boundary, month in ((opening, month_boundary(row.month, -1)), (closing, row.month)):
            if (not boundary.observed_on or month_boundary(boundary.observed_on, 0) != month
                    or (month_boundary(month, 1) - boundary.cutoff).days != 1
                    or (boundary.cutoff - boundary.observed_on).days != boundary.lag_days
                    or not 0 <= boundary.lag_days <= calendar.max_lag_days):
                raise HistoricalDataError("unaligned portfolio valuation date")
            boundaries.add((boundary.cutoff, boundary.lag_days))
    return {"target_maturities": item.strategy.maturities,
            "boundaries": len(boundaries), "early_boundaries": sum(lag > 0 for _, lag in boundaries),
            "max_lag_days": max((lag for _, lag in boundaries), default=None),
            "mean_opening_duration": mean(durations) if durations else None}


def _catalog(dataset):
    if not dataset.assess_usage(DataUse.INTERNAL_RESEARCH).explicitly_permitted:
        raise HistoricalDataError("comparative research requires eligible inputs")
    return {series.definition.revision.id: series for series in dataset.series}


def research_report(funds, bonds, bills, french):
    """Each argument is a (local HistoricalStore, exact ReleaseReference) pair."""
    store, ref = funds
    benchmark_store, rf_ref = french
    if ref.revision.id != COLLECTION or rf_ref.revision.id != "french-us":
        raise HistoricalDataError("select the exact fund and French US releases")
    filed = _catalog(store.load_release(ref.revision, expected_content_id=ref.content_id))
    rf = _catalog(benchmark_store.load_release(rf_ref.revision, expected_content_id=rf_ref.content_id,
                                               series_ids=(FRENCH_RF,)))[FRENCH_RF]
    if (rf.definition.revision != Revision(FRENCH_RF, "1")
            or rf.definition.construction != Revision("french-us-published-construction", "1")
            or rf.normalization != Normalization(Revision("french-published-monthly-percent-to-fraction", "1"))
            or tuple((s.source, s.source_series_id) for s in rf.definition.sources)
            != ((Revision("french-us", "1"), "monthly-factors/RF"),)):
        raise HistoricalDataError("expected the reviewed French US monthly RF field")
    if set(filed) != {fund.key for fund in FUNDS}:
        raise HistoricalDataError("incomplete reviewed fund universe")
    profiles = {fund.ticker: _profile(fund, filed[fund.key]) for fund in FUNDS}
    bond_data, bond_evidence = load_reconstruction(*bonds)
    bill_data, bill_evidence = load_bill_reconstruction(*bills)
    treasury, cash = _catalog(bond_data), _catalog(bill_data)
    strategies = {item.reference.revision.id: item for item in bond_evidence.strategies}
    bond_plans = {s.revision.id: s for s in TREASURIES}
    if ({key: item.strategy for key, item in strategies.items()} != bond_plans
            or {item.strategy for item in bill_evidence.strategies} != set(BILLS)):
        raise HistoricalDataError("select the reviewed Treasury and bill strategy definitions")
    comparisons = {}
    for ticker, label in PORTFOLIOS:
        fund = filed[BY_TICKER[ticker].key]
        key = "treasury-portfolio-" + label
        if key not in treasury:
            raise HistoricalDataError(f"missing Treasury comparison portfolio {label}")
        comparisons[f"{ticker}/{label}"] = {
            **compare_monthly(fund, treasury[key]),
            **_portfolio_details(strategies[key], strategies, fund, bond_evidence.calendar),
        }
    for ticker in ("BIL", "SGOV"):
        fund = filed[BY_TICKER[ticker].key]
        for key, series in cash.items():
            comparisons[f"{ticker}/{key}"] = compare_monthly(fund, series)
        comparisons[f"{ticker}/RF"] = compare_monthly(fund, rf, risk_free=True)
    return {
        "releases": {name: json.loads(_codec.dumps(pair[1])) for name, pair in
                     (("funds", funds), ("bonds", bonds), ("bills", bills), ("french", french))},
        "treasury_source": bond_evidence.source_release.content_id, "bill_source": bill_evidence.source.content_id,
        "sign": "observed fund minus reference", "units": "fraction", "funds": profiles,
        "comparisons": comparisons,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    labels = ("funds", "bonds", "bills", "french")
    for label in labels:
        parser.add_argument(f"--{label}", nargs=2, metavar=("STORE", "RELEASE_ID"), required=True)
    parser.add_argument("--report", required=True, type=Path)
    args = parser.parse_args(argv)
    started = perf_counter()
    try:
        inputs = []
        for key in labels:
            path, content_id = getattr(args, key)
            store = HistoricalStore(path)
            inputs.append((store, resolve_release(store, content_id)))
        report = research_report(*inputs)
        args.report.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8")
        for key, pair in report["comparisons"].items():
            print(key, pair["count"], "months, correlation", pair.get("correlation"))
        print(f"Verified and compared in {perf_counter() - started:.2f} s")
        return 0
    except (OSError, ValueError) as exc:
        print(f"Fund comparison failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
