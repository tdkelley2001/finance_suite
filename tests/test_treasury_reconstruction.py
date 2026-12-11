"""Independent checks for hypothetical Treasury rolls and exact historical releases."""

from dataclasses import FrozenInstanceError, replace
from datetime import date, timedelta
from decimal import Decimal, localcontext
from math import exp, expm1
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from moneylab.domain.values import Revision
from moneylab.fixed_income.bonds import anchored_payment_date, holding_period_return
from moneylab.fixed_income.curves import CurveModel, DatedCurve, FittedParameters, FixedIncomeError
from moneylab.fixed_income.treasury_returns import (
    DEFAULT_STRATEGIES, StrategyKind, TreasuryStrategy, canonical_return, equal_weight_return, open_bond,
)
from moneylab.historical._records import HistoricalDataError
from moneylab.historical.curve_history import CURVE_SERIES_IDS, CurveAbsence
from moneylab.historical.fed_nominal import FedNominalAdapter
from moneylab.historical.provenance import DataUse, PermissionPolicy, PermissionStatus, UsagePermission
from moneylab.historical.series import MissingReason, Quality
from moneylab.historical.storage import HistoricalStore
from moneylab.historical.treasury_reconstruction import (
    ReconstructionPlan, ReturnIssue, _bond_return, load_reconstruction, publish_reconstruction, reconstruct,
)
from moneylab.historical.treasury_research import annual_returns, compare_annual, maximum_drawdown, wealth_segments

from test_fed_nominal_curve import Transport, _dataset, _wire


def day(month, number=1, year=2020):
    return date(year, month, number)


def strategy(kind, *years, label="sample"):
    return TreasuryStrategy(Revision(label, "1"), kind, years)


def fixture(*, start=day(1, 20), last=day(4, 30), changes=()):
    adapter = FedNominalAdapter(first_on=start)
    stamp = (last + timedelta(days=1)).isoformat()
    candidate = adapter.acquire(Transport(_wire(first=start, last=last, changes=changes)),
                                acquired_at=f"{stamp}T15:00:00Z", as_of=last + timedelta(days=1))
    series = tuple(s for s in candidate.series if s.definition.revision.id in CURVE_SERIES_IDS)
    dataset = _dataset(candidate, histories=series)
    return replace(dataset, release=replace(dataset.release, created_at=f"{stamp}T15:00:00Z")), candidate.artifacts[0]


def fixture_store(store, dataset, payload):
    store.save_artifact(payload.artifact, dataset.release.sources[0], data=payload.data)
    return store.save_release(dataset.release, series=dataset.series)


class RollMathTests(unittest.TestCase):
    def test_fixed_portfolio_grids_and_contract_validation(self):
        self.assertEqual(len(DEFAULT_STRATEGIES), 32)
        self.assertEqual(
            [s.maturities for s in DEFAULT_STRATEGIES if s.kind is StrategyKind.PORTFOLIO],
            [(1, 2, 3), (3, 4, 5, 6, 7, 8, 9, 10), (3, 4, 5, 6, 7), (10, 15, 20, 25, 30)],
        )
        with self.assertRaises(FrozenInstanceError):
            DEFAULT_STRATEGIES[0].maturities = (5,)
        for years in (0, 31, True):
            with self.assertRaises(FixedIncomeError):
                strategy(StrategyKind.ZERO, years)
        with self.assertRaises(HistoricalDataError):
            ReconstructionPlan((strategy(StrategyKind.PORTFOLIO, 1, 2),))

    def test_flat_zero_uses_actual_elapsed_time_and_seasoned_short_end(self):
        zero = strategy(StrategyKind.ZERO, 1)
        first = DatedCurve.flat(day(1, 31), .05)
        last = DatedCurve.flat(day(2, 29), .05)
        last = replace(last, supported_tenors=(1,))
        row = _bond_return(zero, day(2), first, last)
        self.assertIsNone(row.issue)
        self.assertTrue(row.bond.short_end_closing)
        self.assertEqual(row.bond.maturity, day(1, 31, 2021))
        elapsed = .5 * 29 / 182
        self.assertAlmostEqual(float(row.value), expm1(.05 * elapsed), delta=1e-14)
        self.assertAlmostEqual(row.bond.remaining_years, 1 - elapsed)
        self.assertEqual(anchored_payment_date(day(2, 29), 12), day(2, 28, 2021))
        self.assertEqual(anchored_payment_date(day(1, 30), 1), day(2, 29))

    def test_zero_rate_changes_reprice_the_original_principal(self):
        zero = strategy(StrategyKind.ZERO, 3)
        opening = DatedCurve.flat(day(1, 31), .04)
        time_left = 3 - .5 * 29 / 182
        for close_yield in (.025, .06):
            closing = DatedCurve.flat(day(2, 29), close_yield)
            row = _bond_return(zero, day(2), opening, closing)
            expected = exp(-close_yield * time_left) / exp(-.04 * 3) - 1
            self.assertAlmostEqual(float(row.value), expected, delta=1e-14)
        restricted = replace(closing, supported_tenors=(1, 2))
        self.assertIs(_bond_return(zero, day(2), opening, restricted).issue, ReturnIssue.CLOSING_CASH_FLOW)
        self.assertIs(_bond_return(zero, day(2), replace(opening, supported_tenors=(1, 2)), closing).issue,
                      ReturnIssue.OPENING_TENOR)

    def test_nonflat_par_coupon_is_preserved_and_cash_reconciles(self):
        par = strategy(StrategyKind.PAR, 2)
        opening = DatedCurve.flat(day(1, 31), .04)
        closing = DatedCurve(day(8, 31), FittedParameters(CurveModel.NELSON_SIEGEL, .051, -.031, .013, 1.7))
        period = _bond_return(par, day(8), opening, closing)
        evidence = period.bond
        coupon = 2 * expm1(.04 / 2)
        times = [(153/184 + offset) / 2 for offset in range(3)]

        def value(years):
            x = years / 1.7
            loading = (1 - exp(-x)) / x
            return exp(-years * (.051 - .031 * loading + .013 * (loading - exp(-x))))

        dirty = sum(100 * coupon / 2 * value(years) for years in times) + 100 * value(times[-1])
        self.assertAlmostEqual(evidence.opening_dirty, 100, delta=1e-12)
        self.assertAlmostEqual(evidence.coupon_rate, coupon, delta=1e-14)
        self.assertAlmostEqual(evidence.closing_dirty, dirty, delta=1e-12)
        self.assertAlmostEqual(evidence.coupon_cash, 50 * coupon, delta=1e-12)
        self.assertAlmostEqual(float(period.value), (dirty + 50 * coupon) / 100 - 1, delta=1e-14)
        final = holding_period_return(open_bond(par, opening), opening, replace(closing, as_of=day(1, 31, 2022)))
        self.assertEqual((final.closing.dirty, final.principal_cash), (0, 100))

    def test_negative_coupon_and_missing_interior_cash_flow(self):
        par = strategy(StrategyKind.PAR, 3)
        zero = strategy(StrategyKind.ZERO, 3)
        opening = DatedCurve.flat(day(1, 31), .03)
        closing = replace(DatedCurve.flat(day(7, 31), .04), supported_tenors=(1, 2, 3))
        self.assertIs(_bond_return(par, day(7), DatedCurve.flat(day(1, 31), -.01), closing).issue,
                      ReturnIssue.BOND_CONSTRUCTION)
        closing = replace(closing, as_of=day(1, 31, 2021), supported_tenors=(1, 2))
        sparse = replace(opening, supported_tenors=(1, 3))
        self.assertIs(_bond_return(par, day(1, year=2021), sparse, closing).issue, ReturnIssue.BOND_CONSTRUCTION)
        self.assertIsNone(_bond_return(zero, day(1, year=2021), sparse, closing).issue)
        sparse = replace(closing, supported_tenors=(1, 2), as_of=day(1, 31, 2021))
        longer = strategy(StrategyKind.PAR, 4)
        self.assertIs(_bond_return(longer, day(1, year=2021), opening, sparse).issue, ReturnIssue.CLOSING_CASH_FLOW)

    def test_rounding_and_equal_opening_market_wealth(self):
        results = tuple(map(Decimal, [".0025", "-.004", "-.011"]))
        expected = Decimal("-.004166666666666667")
        with localcontext() as context:
            context.prec = 2
            self.assertEqual(equal_weight_return(results), expected)
            self.assertEqual(canonical_return(.12345678901234567), Decimal(".123456789012345660"))
            self.assertEqual(canonical_return(5e-19), 0)
            self.assertEqual(canonical_return(1.5e-18), Decimal("2e-18"))
            self.assertEqual(canonical_return(-1.), -1)
            self.assertEqual(canonical_return(1e23), Decimal("1e23"))
        for value in (float("inf"), float("nan"), -1.01, 1e25):
            with self.assertRaises(FixedIncomeError):
                canonical_return(value)
        wealth = Decimal(300)
        product = wealth
        for _ in range(3):
            closing_value = sum(wealth / 3 * (1 + value) for value in results)
            product *= 1 + expected
            self.assertAlmostEqual(float(closing_value), float(product), delta=1e-12)
            wealth = closing_value


class HistoricalReconstructionTests(unittest.TestCase):
    def test_common_dates_and_missing_constituent_without_substitution(self):
        # A nearby April observation supports 3y, while the common April close has a shorter grid.
        source, _ = fixture(changes=((day(4, 30), {"SVENY03": "NA"}),))
        strategies = tuple(strategy(StrategyKind.PAR, n, label=f"par-{n}") for n in (1, 2, 3))
        portfolio = strategy(StrategyKind.PORTFOLIO, 1, 2, 3, label="portfolio")
        evidence, series = reconstruct(source, ReconstructionPlan((*strategies, portfolio)))
        calendar = evidence.calendar.boundaries
        self.assertEqual([row.observed_on for row in calendar], [day(1, 31), day(2, 28), day(3, 31), day(4, 30)])
        by_id = {s.reference.revision.id: s for s in evidence.strategies}
        self.assertEqual(by_id["par-3"].observations[-1].issue, ReturnIssue.CLOSING_CASH_FLOW)
        self.assertEqual(by_id["portfolio"].observations[-1].missing_components, ("par-3",))
        self.assertIsNone(by_id["portfolio"].observations[-1].value)
        self.assertEqual(by_id["portfolio"].components, tuple(by_id[f"par-{n}"].reference for n in (1, 2, 3)))
        self.assertEqual(series[-1].observations[-1].missing, MissingReason.UNAVAILABLE)
        self.assertIs(series[-1].observations[0].quality, Quality.RECONSTRUCTED)
        self.assertEqual(series[-1].observations[0].source_on, day(2, 28))
        self.assertEqual(set(series[-1].normalization.inputs), set(by_id["portfolio"].components))

    def test_unusable_boundary_breaks_both_periods_and_horizon_omits_partial_month(self):
        unusable = tuple((day(2, n), {"TAU2": "NA"}) for n in range(22, 30))
        source, _ = fixture(last=day(5, 5), changes=unusable)
        selected = (strategy(StrategyKind.ZERO, 1),)
        evidence, _ = reconstruct(source, ReconstructionPlan(selected))
        rows = evidence.strategies[0].observations
        self.assertEqual(evidence.calendar.boundaries[1].absence, CurveAbsence.UNUSABLE)
        self.assertEqual([(row.month, row.issue) for row in rows],
                         [(day(2), ReturnIssue.BOUNDARY), (day(3), ReturnIssue.BOUNDARY), (day(4), None)])
        self.assertEqual(evidence.strategies[0].coverage.first_usable, day(4))
        with self.assertRaisesRegex(HistoricalDataError, "closed source"):
            reconstruct(source, ReconstructionPlan(selected, last_month=day(5)))
        strict, _ = reconstruct(source, ReconstructionPlan(selected, max_lag_days=0))
        self.assertEqual(strict.calendar.boundaries[1].absence, CurveAbsence.STALE)

    def test_holiday_missing_source_and_earliest_closed_boundary(self):
        source, _ = fixture(start=day(1, 31), changes=((day(3, 31), {"TAU2": "NA"}),))
        selected = (strategy(StrategyKind.ZERO, 1),)
        evidence, _ = reconstruct(source, ReconstructionPlan(selected, first_month=day(1)))
        self.assertEqual(evidence.calendar.boundaries[0].absence, CurveAbsence.NO_OBSERVATION)
        self.assertEqual(evidence.calendar.boundaries[3].observed_on, day(3, 30))
        self.assertEqual(evidence.calendar.boundaries[3].lag_days, 1)
        self.assertEqual(evidence.strategies[0].observations[0].issue, ReturnIssue.BOUNDARY)

    def test_exact_release_round_trip_repeatability_and_permission_inheritance(self):
        dataset, payload = fixture(last=day(3, 31))
        restrictions = PermissionPolicy(Revision("test-restrictions", "1"), (
            UsagePermission(DataUse.PUBLIC_COMPUTATION, PermissionStatus.PROHIBITED),
        ))
        dataset = replace(dataset, release=replace(dataset.release, permissions=restrictions))
        sample = strategy(StrategyKind.ZERO, 1)
        unsupported = strategy(StrategyKind.ZERO, 10, label="unavailable")
        with TemporaryDirectory() as directory:
            store = HistoricalStore(directory)
            reference = fixture_store(store, dataset, payload)
            plan = ReconstructionPlan((sample, unsupported))
            first, manifest = publish_reconstruction(store, reference, plan)
            again, repeated = publish_reconstruction(store, reference, plan)
            self.assertEqual((again, repeated.content_id), (first, manifest.content_id))
            data, loaded = load_reconstruction(store, first)
            self.assertEqual(loaded, manifest)
            self.assertEqual(loaded.strategies[-1].coverage.missing_reasons, (("opening_tenor", 2),))
            self.assertEqual(data.release.permissions, restrictions)
            self.assertIs(data.assess_usage(DataUse.PUBLIC_COMPUTATION).status, PermissionStatus.PROHIBITED)
            self.assertIs(data.assess_usage(DataUse.DERIVED_OUTPUT_DISPLAY).status, PermissionStatus.UNKNOWN)
            self.assertEqual(set(loaded.source_series), set(dataset.release.series))
            self.assertEqual(loaded.artifact_ids, (payload.artifact.content_id,))
            self.assertNotEqual(loaded.calendar.boundaries[0].curve_id, loaded.calendar.boundaries[1].curve_id)
            revised = replace(sample, revision=Revision(sample.revision.id, "2"))
            updated, _ = publish_reconstruction(store, reference, ReconstructionPlan((revised,)))
            self.assertNotEqual(updated, first)
            with self.assertRaises(HistoricalDataError):
                publish_reconstruction(store, reference, ReconstructionPlan((sample,), last_month=day(4)))
            self.assertEqual(len(store.list_releases()), 3)
            self.assertEqual(load_reconstruction(store, first)[1], manifest)

    def test_source_and_portfolio_composition_change_exact_evidence(self):
        dataset, _ = fixture()
        strategies = tuple(strategy(StrategyKind.PAR, n, label=f"par-{n}") for n in (1, 2, 3))
        short = strategy(StrategyKind.PORTFOLIO, 1, 2, label="portfolio")
        source_plan = ReconstructionPlan((*strategies, short))
        original, _ = reconstruct(dataset, source_plan)
        changed_source, _ = fixture(changes=((day(3, 31), {"BETA0": "5"}),))
        different, _ = reconstruct(changed_source, source_plan)
        self.assertNotEqual(different.source_release, original.source_release)
        self.assertNotEqual(different.calendar.content_id, original.calendar.content_id)
        self.assertNotEqual(different.strategies[-1].reference, original.strategies[-1].reference)
        changed_grid = replace(short, maturities=(1, 2, 3))
        composition, _ = reconstruct(dataset, ReconstructionPlan((*strategies, changed_grid)))
        self.assertEqual(composition.calendar, original.calendar)
        self.assertNotEqual(composition.content_id, original.content_id)
        self.assertNotEqual(composition.strategies[-1].reference, original.strategies[-1].reference)

    def test_offline_entry_point_runs_with_network_disabled(self):
        code = """
import sys
import socket
def deny(*args, **kw):
    raise AssertionError("network access")
socket.socket = deny
from moneylab.historical import reconstruct_treasuries, treasury_research
assert reconstruct_treasuries.main(sys.argv[1:]) == 0
assert not {'streamlit', 'supabase', 'moneylab.historical.transport', 'moneylab.historical.fed_nominal'} & set(sys.modules)
"""
        dataset, payload = fixture(last=day(2, 28))
        with TemporaryDirectory() as directory:
            store = HistoricalStore(directory)
            reference = fixture_store(store, dataset, payload)
            check = subprocess.run([sys.executable, "-c", code, "--root", directory, "--source-release",
                                    reference.content_id, "--as-of", "2020-03-01", "--strategy", "treasury-zero-1y"],
                                   capture_output=True, text=True)
        self.assertEqual(check.returncode, 0, check.stderr)
        self.assertIn("treasury-zero-1y 1/1", check.stdout)


class ResearchTests(unittest.TestCase):
    def test_only_complete_years_and_overlap(self):
        source, _ = fixture(start=day(12, 20, 2019), last=day(12, 31, 2020))
        output, _ = reconstruct(source, ReconstructionPlan((strategy(StrategyKind.ZERO, 1),)))
        replay = output.strategies[0]
        annual = annual_returns(replay, output.calendar)
        self.assertEqual(set(annual), {2020})
        product = 1.
        for row in replay.observations:
            product *= 1 + float(row.value)
        self.assertAlmostEqual(annual[2020], product - 1, delta=1e-14)
        missing = replace(replay.observations[5], value=None)
        interrupted = replace(replay, observations=(*replay.observations[:5], missing, *replay.observations[6:]))
        self.assertEqual(annual_returns(interrupted, output.calendar), {})
        check = compare_annual({2019: .1, 2020: .2, 2021: .3}, {2018: 0., 2020: .15, 2021: .25})
        self.assertEqual(check["years"], [2020, 2021])
        self.assertAlmostEqual(check["mean_absolute_difference"], .05)
        self.assertAlmostEqual(check["correlation"], 1.)

    def test_wealth_and_drawdown_reset_at_a_gap(self):
        rows = [(day(1), .50), (day(2), -.20), (day(3), None), (day(4), -.10), (day(6), .05)]
        segments = wealth_segments(rows)
        self.assertEqual([len(segment) for segment in segments], [2, 1, 1])
        self.assertAlmostEqual(segments[1][0][1], .9)
        self.assertAlmostEqual(maximum_drawdown(segments), -.2)
