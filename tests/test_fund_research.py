"""Independent common-month arithmetic and an exact offline comparison from synthetic releases."""

from dataclasses import replace
from datetime import date
from decimal import Decimal
import json
from math import sqrt
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from moneylab.domain.values import Revision
from moneylab.historical._records import HistoricalDataError
from moneylab.historical.bill_reconstruction import publish_bill_reconstruction
from moneylab.historical.fund_research import compare_monthly, monthly_statistics
from moneylab.historical.funds import CONVENTIONS
from moneylab.historical.nport_publication import NPortAdapter
from moneylab.historical.provenance import SourceSeries
from moneylab.historical.refresh import Status, refresh
from moneylab.historical.series import (
    CostBasis, Distributions, Frequency, Measurement, MissingReason, Normalization, NormalizedSeries, Observation,
    PriceBasis, Seasonality, SeriesDefinition, Timing, Unit, period_containing,
)
from moneylab.historical.storage import HistoricalStore
from moneylab.historical.treasury_bills import TreasuryBillAdapter
from moneylab.historical.treasury_reconstruction import publish_reconstruction

from test_french_acquisition import _Transport, _US, _render, _zip
from test_nport import Publication, STAMP, TODAY
from test_treasury_bill_reconstruction import ArchiveTransport, END, STAMP as BILL_STAMP
from test_treasury_reconstruction import fixture, fixture_store


def series(key, values, *, cost=CostBasis.NET, measurement=Measurement.TOTAL_RETURN, frequency=Frequency.MONTHLY):
    source = Revision("example", "1")
    definition = SeriesDefinition(
        Revision(key, "1"), key, "Synthetic monthly return", measurement, Unit.FRACTION, frequency,
        Timing.CALENDAR_PERIOD, (SourceSeries(source, key),), "USD", replace(CONVENTIONS, cost_basis=cost),
    )
    observations = tuple(Observation(
        key, period_containing(date(2020, month, 1), frequency), Decimal(str(value)) if value is not None else None,
        MissingReason.UNREPORTED if value is None else None,
    ) for month, value in values.items())
    return NormalizedSeries(definition, observations, Normalization(source))


def synthetic_releases(store):
    funds, = refresh(store, (NPortAdapter(),), Publication(), acquired_at=STAMP, as_of=TODAY)
    # The original curve fixture deliberately truncates tenors above three years.
    tenors = {f"SVENY{year:02d}": "4.02" for year in range(4, 31)}
    changes = [(date(2020, i, d), tenors) for i, d in enumerate((31, 28, 31, 30), 1)]
    board = fixture_store(store, *fixture(changes=changes))
    bonds, _ = publish_reconstruction(store, board)
    quotes, = refresh(store, (TreasuryBillAdapter(END),), ArchiveTransport(),
                      acquired_at=BILL_STAMP, as_of=date(2002, 4, 1))
    bills, _ = publish_bill_reconstruction(store, quotes.current)
    monthly, annual = _US.tables
    french = replace(_US, tables=(replace(monthly, start_on=date(2019, 7, 1)),
                                  replace(annual, start_on=date(2020, 1, 1))))
    sample = _Transport(_zip(french.member, _render(french, vintage=date(2020, 12, 1))))
    rf, = refresh(store, (french,), sample, acquired_at="2021-02-02T15:00:00Z", as_of=date(2021, 2, 2))
    for outcome in (funds, quotes, rf):
        if outcome.status is not Status.UPDATED:
            raise AssertionError(outcome.message)
    return dict(funds=funds.current, bonds=bonds, bills=bills, french=rf.current)


class ComparisonTests(unittest.TestCase):
    def test_complete_cases_tracking_sign_annualization_and_drawdown(self):
        left = series("fund", {1: .04, 2: -.02, 3: .75, 4: None})
        right = series("index", {1: .01, 2: -.01, 3: None, 4: -.8, 5: .25}, cost=CostBasis.GROSS)
        result = compare_monthly(left, right)
        self.assertEqual(result["count"], 2)
        self.assertEqual(result["segments"], [{"start_on": "2020-01-01", "end_before": "2020-03-01"}])
        self.assertAlmostEqual(result["fund"]["mean_monthly"], .01)
        self.assertAlmostEqual(result["fund"]["geometric_annualized"], (1.04 * .98)**6 - 1)
        self.assertAlmostEqual(result["fund"]["annualized_volatility"], .06 * sqrt(6))
        self.assertAlmostEqual(result["fund"]["maximum_drawdown"], -.02)
        self.assertAlmostEqual(result["correlation"], 1)
        self.assertAlmostEqual(result["mean_signed_difference"], .01)
        self.assertAlmostEqual(result["mean_absolute_difference"], .02)
        self.assertAlmostEqual(result["root_mean_squared_difference"], sqrt(.0005))
        self.assertAlmostEqual(result["tracking_difference"], (1.04 * .98)**6 - (1.01 * .99)**6)
        self.assertAlmostEqual(result["tracking_error"], .04 * sqrt(6))
        self.assertEqual(result["largest"][0]["month"], "2020-01")
        self.assertAlmostEqual(result["largest"][0]["difference"], .03)

    def test_disjoint_samples_no_matching_month_and_constant_benchmark(self):
        months = [date(2020, 1, 1), date(2020, 3, 1)]
        self.assertAlmostEqual(monthly_statistics(months, [-.1, -.15])["maximum_drawdown"], -.15)
        fund = series("fund", {1: .15, 3: -.1})
        rf = series("rf", {1: .01, 2: .01, 3: .01}, cost=CostBasis.UNKNOWN, measurement=Measurement.RISK_FREE_RETURN)
        result = compare_monthly(fund, rf, risk_free=True)
        self.assertEqual(len(result["segments"]), 2)
        self.assertIsNone(result["correlation"])
        single = compare_monthly(series("other", {1: -1}), rf, risk_free=True)
        self.assertIsNone(single["tracking_error"])
        self.assertEqual(single["fund"]["geometric_annualized"], -1)
        empty = compare_monthly(series("other", {4: 0}), rf, risk_free=True)
        self.assertEqual(empty["count"], 0)
        self.assertNotIn("fund", empty)

    def test_incompatible_measurements_and_costs_are_rejected(self):
        observed = series("fund", {1: .01})
        index = series("benchmark", {1: .01}, cost=CostBasis.GROSS)
        d = index.definition
        for bad in (dict(cost_basis=CostBasis.NET), dict(price_basis=PriceBasis.REAL),
                    dict(distributions=Distributions.UNKNOWN), dict(seasonality=Seasonality.ADJUSTED)):
            with self.assertRaises(HistoricalDataError):
                compare_monthly(observed, replace(index, definition=replace(d, adjustments=replace(d.adjustments, **bad))))
        for bad in (replace(index, definition=replace(d, unit=Unit.PERCENT)),
                    replace(index, definition=replace(d, currency="EUR")),
                    series("x", {1: .1}, frequency=Frequency.ANNUAL, cost=CostBasis.GROSS),
                    series("x", {1: .1}, measurement=Measurement.FACTOR_PREMIUM, cost=CostBasis.GROSS)):
            with self.assertRaises(HistoricalDataError):
                compare_monthly(observed, bad)
        with self.assertRaises(HistoricalDataError):
            compare_monthly(observed, index, risk_free=True)

    def test_offline_report_loads_exact_evidence_without_provider_or_application_modules(self):
        with TemporaryDirectory() as directory:
            references = synthetic_releases(HistoricalStore(directory))
            report = Path(directory) / "fund-diagnostics.json"
            code = """
import sys
def deny(name, args):
    if name.startswith('socket.'):
        raise AssertionError('network access prohibited')
sys.addaudithook(deny)
from moneylab.historical.fund_research import main
result = main()
assert not {'streamlit', 'supabase', 'pyarrow', 'moneylab.historical.nport_publication',
            'moneylab.historical.transport', 'moneylab.historical.acquisition'} & set(sys.modules)
raise SystemExit(result)
"""
            args = [part for key, ref in references.items() for part in (f"--{key}", directory, ref.content_id)]
            run = subprocess.run([sys.executable, "-c", code, *args, "--report", str(report)],
                                 text=True, capture_output=True, timeout=90)
            self.assertEqual(run.returncode, 0, run.stderr)
            result = json.loads(report.read_text(encoding="utf-8"))
            self.assertEqual(result["releases"]["funds"]["content_id"], references["funds"].content_id)
            self.assertEqual(len(result["funds"]), 10)
            pairs = result["comparisons"]
            self.assertEqual(len(pairs), 18)
            self.assertEqual(pairs["VGIT/intermediate"]["count"], 2)
            self.assertEqual(pairs["VGIT/intermediate"]["target_maturities"], list(range(3, 11)))
            self.assertGreater(pairs["VGIT/intermediate"]["mean_opening_duration"], 0)
            self.assertEqual(pairs["BIL/treasury-bill-accrual-4w"]["count"], 0)
            self.assertEqual(pairs["BIL/RF"]["count"], 12)
