"""Historical distributions, changing sample sizes and reproducible individual outcomes."""

from dataclasses import replace
from datetime import date
from decimal import Decimal as D, localcontext
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from moneylab.historical._records import HistoricalDataError
from moneylab.historical.storage import HistoricalStore
from moneylab.projection import PositionExposure
from moneylab.replay.batch import Batch, batch
from moneylab.replay.execution import Status, replay
from moneylab.replay.outcomes import Failure, Measure, Rate, describe
from moneylab.replay.requirements import ReplayPlan

from test_monthly_projection import FEB, JAN, MAR, account, debt, profile, snapshot
from test_portfolio_projection import expense
from test_replay_execution import FEB20, MAR20, OMIT, cash_plan, rate_history


FIRST = date(2020, 1, 1)


class StatisticsTests(unittest.TestCase):
    def test_empty_and_singleton(self):
        self.assertEqual(describe([]).count, 0)
        self.assertIsNone(describe([]).median)
        self.assertIsNone(describe([D(25)]).sample_sd)
        self.assertEqual(describe([D(25)]).p95, D(25))
        self.assertIsNone(Rate(0, 0).fraction)

    def test_interpolation_and_financial_precision(self):
        with localcontext() as ctx:
            ctx.prec = 5
            s = describe([D(10), D(20), D(-10), D(0)])
            self.assertEqual((s.minimum, s.p05, s.p10, s.p25, s.median, s.p75, s.p90, s.p95, s.maximum),
                             (-10, D("-8.5"), -7, D("-2.5"), 5, D("12.5"), 17, D("18.5"), 20))
            self.assertEqual(s.mean, 5)
            self.assertEqual(describe([D(10), D(11), D(12)]).sample_sd, 1)
            big = describe([D("1000000000000000000.00000001"), D("1000000000000000000.00000002")])
            self.assertEqual(big.median, D("1000000000000000000.000000015"))
        with self.assertRaises(ValueError):
            describe([1.0])


class RollingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.history = rate_history(HistoricalStore(Path(temp.name)), ".1")

    def setUp(self):
        self.plan = cash_plan(100, 2, activities=[expense(55, source="bank")])
        self.selection = self.history.select(JAN, 2, starts=(MAR20, FIRST, FEB20, date(2021, 1, 1)))

    def run_set(self, *, plan=None, selection=None, measure=Measure.NOMINAL, costs=OMIT):
        return batch(plan or self.plan, self.history, selection or self.selection, measure=measure, unknown_costs=costs)

    def test_conditional_distribution_and_trajectory(self):
        result = self.run_set()
        c = result.counts
        self.assertEqual((c.requested, c.eligible, c.attempted), (4, 3, 3))
        self.assertEqual((c.completed, c.shortfalls, c.completion, c.provisional), (2, 1, Rate(2, 3), False))
        self.assertEqual(result.conditional_terminal.count, 2)
        self.assertEqual(result.conditional_terminal.minimum, D("5.5"))
        self.assertEqual([b.distribution.count for b in result.trajectory], [3, 3, 2])
        self.assertEqual([b.financial_date for b in result.trajectory], [JAN, FEB, MAR])
        self.assertEqual([b.shortfall_free for b in result.trajectory], [Rate(3, 3), Rate(3, 3), Rate(2, 3)])
        self.assertEqual(result.first_shortfall_month.mean, 2)
        self.assertEqual(result.first_shortfall_deficit.mean, D("5.5"))
        stop = result.outcomes[0]
        self.assertEqual(stop.stop_dates, (FEB, FEB20))
        self.assertEqual(stop.last.net_worth, 45)
        self.assertEqual(stop.termination.shortfalls[0].debits[0].activity_id, "expense")
        self.assertIsNone(stop.terminal)

    def test_representatives_are_actual_earliest_ties(self):
        report = self.run_set(plan=cash_plan(100, 2))
        r = report.representatives
        self.assertEqual(r.worst.historical_start, FIRST)
        self.assertEqual(r.best.historical_start, FEB20)
        self.assertEqual(r.nearest_median, r.best)
        two = self.history.select(JAN, 2, starts=(FEB20, FIRST))
        r = self.run_set(plan=cash_plan(100, 2), selection=two).representatives
        self.assertEqual(r.worst, r.nearest_median)

    def test_shortfall_only(self):
        plan = cash_plan(1, 2, activities=[expense(2, source="bank")])
        r = self.run_set(plan=plan)
        self.assertEqual(r.counts.completion.fraction, 0)
        self.assertIsNone(r.representatives)
        self.assertIsNone(r.conditional_terminal.mean)
        self.assertEqual([v.distribution.count for v in r.trajectory], [3, 0, 0])
        self.assertEqual(r.trajectory[1].shortfall_free.fraction, 0)

    def test_invalid_preflight(self):
        for result in (self.run_set(costs={}), self.run_set(measure=Measure.REAL),
                       self.run_set(plan=cash_plan(100, 1))):
            self.assertTrue(result.counts.provisional)
            self.assertEqual(result.counts.invalid, 3)
            self.assertEqual(result.counts.attempted, 0)
            self.assertEqual(result.counts.shortfalls, 0)
            self.assertIsNone(result.counts.completion.fraction)

    def test_unresolved_debt_stop_keeps_observed_opening(self):
        s = snapshot(profile(account("bank", 500), liabilities=[debt(100, ".12")]), rates={}, months=2)
        result = self.run_set(plan=ReplayPlan(s, exposures=[PositionExposure("bank", "cash")]))
        self.assertEqual(result.counts.stopped, 3)
        self.assertEqual(result.counts.shortfalls, 0)
        self.assertTrue(result.counts.provisional)
        self.assertIsNone(result.trajectory[0].shortfall_free.fraction)
        self.assertEqual(result.trajectory[0].distribution.count, 3)
        self.assertEqual(result.trajectory[1].distribution.count, 0)
        self.assertIsNone(result.conditional_terminal.mean)

    def test_inflation_cannot_shadow_an_investment_alias(self):
        from test_replay_paths import portfolio_plan
        plan = portfolio_plan()
        item, = (r for r in plan.opening.investments if r.id == "stocks")
        t = item.investment.treatment
        bad = replace(t, series=(replace(t.series[0], series_id="inflation"),))
        changed = replace(item, investment=replace(item.investment, treatment=bad))
        models = tuple(changed if r.id == item.id else r for r in plan.opening.investments)
        with self.assertRaisesRegex(ValueError, "cannot bind"):
            replace(plan, opening=replace(plan.opening, investments=models)).requirements()

    def test_unsupported_and_technical_errors(self):
        def run(plan, history, w, **kw):
            if w.historical_start == MAR20:
                raise RuntimeError("private diagnostic")
            if w.historical_start == FEB20:
                raise NotImplementedError("not modeled")
            return replay(plan, history, w, **kw)
        with patch("moneylab.replay.batch.replay", side_effect=run):
            result = self.run_set()
        self.assertEqual(result.counts.completion, Rate(0, 1))
        self.assertEqual([r.status for r in result.outcomes],
                         [Status.SHORTFALL, Failure.UNSUPPORTED, Failure.ERROR])
        self.assertTrue(result.counts.provisional)
        self.assertEqual((result.counts.errors, result.counts.unsupported), (1, 1))
        self.assertNotIn("private diagnostic", result.to_json())
        self.assertEqual(result.trajectory[0].shortfall_free, Rate(1, 1))

    def test_shared_windows_and_distinct_scenarios(self):
        a = self.run_set()
        b = self.run_set(plan=cash_plan(100, 2))
        self.assertNotEqual(a.content_id, b.content_id)
        self.assertEqual(a.selection.content_id, b.selection.content_id)
        for x, y in zip(a.outcomes, b.outcomes, strict=True):
            self.assertEqual(x.execution.economic_path_id, y.execution.economic_path_id)
            self.assertNotEqual(x.execution.content_id, y.execution.content_id)

    def test_regeneration_and_identity(self):
        original = self.run_set()
        restored = Batch.from_json(original.to_json())
        self.assertEqual(restored.content_id, self.run_set().content_id)
        for r in restored.outcomes:
            run = restored.regenerate(self.plan, self.history, r.window)
            self.assertEqual(run.execution.content_id, r.execution.content_id)
        with self.assertRaisesRegex(ValueError, "original plan"):
            restored.regenerate(cash_plan(100, 2), self.history, restored.outcomes[0].window)

    def test_no_forged_or_repeated_windows(self):
        for s in [replace(self.selection, windows=self.selection.windows * 2),
                  replace(self.selection, collection_id="a" * 64),
                  replace(self.selection, windows=tuple(reversed(self.selection.windows)))]:
            with self.assertRaises((HistoricalDataError, ValueError)):
                self.run_set(selection=s)

    def test_empty_rolling_and_explicit_denominators(self):
        r = self.run_set(selection=self.history.select(JAN, 32), plan=cash_plan(100, 32))
        self.assertEqual(r.counts.requested, 0)
        self.assertIsNone(r.counts.completion.fraction)
        r = self.run_set(selection=self.history.select(JAN, 2, starts=[date(2021, 2, 1)]))
        self.assertEqual((r.counts.requested, r.counts.eligible, r.counts.attempted), (1, 0, 0))

    def test_verified_dependencies_reused_across_rolling_execution(self):
        with patch.object(HistoricalStore, "load_release", side_effect=AssertionError("unexpected reload")):
            r = self.run_set(selection=self.history.select(JAN, 2, stride=4))
        self.assertGreater(r.counts.completed, 5)
        self.assertEqual(r.counts.errors, 0)
