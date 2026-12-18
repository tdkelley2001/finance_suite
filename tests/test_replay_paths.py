"""Calendar and requirement tests with local, independently constructed evidence."""

from dataclasses import replace
from datetime import date
from decimal import Decimal as D
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from moneylab.domain.planning import ScheduledAmountChange
from moneylab.economics import EconomicPath
from moneylab.historical.research_catalog import FRENCH_RF
from moneylab.historical.research_collections import bind
from moneylab.investment.policy import ContributionKind, ContributionPolicy, RebalanceKind, RebalancePolicy
from moneylab.investment.resolve import resolve_opening
from moneylab.projection import PositionExposure
from moneylab.replay.paths import HistoricalDataError, PathSource, Window, definition, for_plan, histories
from moneylab.replay.requirements import Binding, ReplayPlan

import test_portfolio_projection as portfolio
from test_monthly_projection import FEB, account, profile, snapshot, usd
from test_research_collections import BIL, CASH, DENY, RESEARCH, HistoricalStore, policy, save_fund, save_rf


FIRST = date(2020, 1, 1)
FIN = date(2040, 3, 1)
CASH_ROLE = {"cash": FRENCH_RF}


class Windows(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        directory = TemporaryDirectory()
        cls.addClassCleanup(directory.cleanup)
        cls.store = HistoricalStore(Path(directory.name))
        ref = save_rf(cls.store, value=".000123456789012345")
        cls.pins = {"french-us": ref.content_id}
        cls.d = definition([cls.store], ["cash"], CASH_ROLE, pins=cls.pins)
        cls.h, = histories([cls.store], [cls.d])

    def test_all_starts_and_strides(self):
        # 13, 15 and 30 complete months. Anchoring restarts after each gap.
        for horizon in (1, 7, 13, 15, 24, 30, 31, 1200):
            for stride in (1, 3, 12):
                s = self.h.select(FIN, horizon, stride=stride)
                self.assertEqual(len(s.windows), sum(max(0, (n - horizon) // stride + 1) for n in (13, 15, 30)))
                self.assertEqual(len(set(s.windows)), s.requested)

    def test_matching_after_stride(self):
        self.assertIn("cash", self.h.select(FIN, 31).coverage_note)
        selection = self.h.select(FIN, 1, match_month=True, stride=2)
        self.assertEqual([w.historical_start.year for w in selection.windows], list(range(2020, 2025)))
        self.assertEqual(self.h.select(FIN, 1, starts=(FIRST,), match_month=True).requested, 1)
        self.assertFalse(self.h.select(FIN, 1, starts=(FIRST,), match_month=True).windows)

    def test_explicit_sort_and_rejections(self):
        selected = self.h.select(FIN, 2, starts=(date(2021, 3, 1), date(2021, 1, 1), FIRST))
        self.assertEqual([w.historical_start for w in selected.windows], [FIRST, date(2021, 3, 1)])
        self.assertIn("cash", selected.rejected[0][1])
        self.assertIn("2021-02", selected.rejected[0][1])
        with self.assertRaises(ValueError):
            self.h.select(FIN, 1, starts=[FIRST, FIRST])

    def test_absent_explicit_missing_and_end(self):
        for start in (date(2021, 1, 1), date(2022, 5, 1), date(2024, 12, 1)):
            with self.assertRaisesRegex(HistoricalDataError, "longest complete horizon 30"):
                self.h.window(start, FIN, 2)
        self.assertEqual(self.h.window(date(2024, 12, 1), FIN, 1).historical_end, date(2025, 1, 1))

    def test_invalid_parameters(self):
        for value in (True, 0, -1, 1.1):
            with self.assertRaises(ValueError):
                self.h.select(FIN, value)
            with self.assertRaises(ValueError):
                self.h.select(FIN, 1, stride=value)
        with self.assertRaises(ValueError):
            self.h.select(FIN, 1201)
        with self.assertRaises(ValueError):
            self.h.window(date(2020, 1, 2), FIN, 1)

    def test_calendar_provenance_and_exact_values(self):
        w = self.h.window(FIRST, FIN, 13)
        self.assertEqual(w.correspondence(12), (date(2041, 3, 1), date(2021, 1, 1)))
        source = self.h.source(w)
        self.assertEqual(PathSource.from_json(source.to_json()), source)
        path = self.h.path(Window.from_json(w.to_json()))
        self.assertEqual(path.metadata.source.version, source.content_id)
        self.assertEqual(path.end_before, w.financial_end)
        self.assertIsNone(path.metadata.seed)
        self.assertEqual(path.months[1].observations[0].monthly_rate, D(".000123456789012345"))
        self.assertEqual(EconomicPath.from_json(path.to_json()), path)
        self.assertEqual(path.content_id, self.h.path(w).content_id)
        self.assertNotEqual(path.content_id, self.h.path(w, [Binding("rf", "cash")]).content_id)

    def test_wrong_mapping_or_vintage(self):
        w = self.h.window(FIRST, FIN, 1)
        with self.assertRaises(HistoricalDataError):
            self.h.path(replace(w, collection_id="f" * 64))
        with self.assertRaises(HistoricalDataError):
            self.h.path(w, (Binding("risk", portfolio.EQUITY_ID),))
        with self.assertRaisesRegex(HistoricalDataError, "incompatible"):
            definition([self.store], ["cash"], {"cash": "french-us-market-total-return"})
        with self.assertRaisesRegex(HistoricalDataError, "missing"):
            definition([], ["cash"], CASH_ROLE)
        with self.assertRaises(HistoricalDataError):
            histories([], [self.d])

    def test_comparison_requires_selection(self):
        pins = dict(self.pins)
        ref = save_fund(self.store)
        pins[ref.revision.id] = ref.content_id
        comparison = bind([self.store], "comparison", recipe=CASH, pins=pins)
        with self.assertRaisesRegex(HistoricalDataError, "explicit"):
            histories([self.store], [comparison])
        alternative = definition([self.store], ["cash"], {"cash": BIL.key}, pins=pins)
        self.assertNotEqual(self.h.manifest.content_id, histories([self.store], [alternative])[0].manifest.content_id)

    def test_permissions_are_rechecked(self):
        ref = save_rf(self.store, version="2", value=".000123456789012345",
                      release_policy=policy("blocked", (RESEARCH, DENY)))
        d = definition([self.store], ["cash"], CASH_ROLE, pins={"french-us": ref.content_id})
        with self.assertRaisesRegex(HistoricalDataError, "permission"):
            histories([self.store], [d])

    def test_position_subset(self):
        s = snapshot(profile(account("bank", 100)), rates={})
        plan = ReplayPlan(s, exposures=(PositionExposure("bank", "cash"),))
        self.assertEqual(for_plan([self.store], plan, CASH_ROLE, pins=self.pins), self.d)
        self.assertEqual(ReplayPlan.from_json(plan.to_json()), plan)


def portfolio_plan(*, bond=0, activities=(), changes=(), policy=None):
    s = snapshot(profile(portfolio.brokerage(100, bond)), rates={}, months=3,
                 activities=activities, changes=changes)
    plan = portfolio.plan_for(portfolio.modeled_account(policy=policy), investments=portfolio.path_models())
    return ReplayPlan(s, resolve_opening(s, plan))


class RequirementsTests(unittest.TestCase):
    def test_any_positive_exposure_counts(self):
        plan = portfolio_plan()
        self.assertEqual(plan.requirements().execution, (portfolio.EQUITY_ID,))
        self.assertEqual(plan.requirements().dormant_investments, ("bonds",))
        self.assertEqual(ReplayPlan.from_json(plan.to_json()), plan)
        self.assertIn(portfolio.BOND_ID, portfolio_plan(bond="0.00000001").requirements().execution)

    def test_scheduled_future_destination(self):
        rule = ContributionPolicy(ContributionKind.CUSTOM, portfolio.weights(equity=0, bond=1))
        plan = portfolio_plan(activities=[portfolio.income(0)],
                              changes=[ScheduledAmountChange("raise", "income", FEB, usd(25))],
                              policy=portfolio.policy(contribution=rule))
        self.assertIn(portfolio.BOND_ID, plan.requirements().execution)

    def test_rebalancing_and_zero_target(self):
        for b in (0, 1):
            policy = portfolio.policy(target=portfolio.weights(equity=1-b, bond=b),
                                      rebalance=RebalancePolicy(RebalanceKind.CALENDAR, (1,)))
            self.assertEqual(portfolio.BOND_ID in portfolio_plan(policy=policy).requirements().execution, bool(b))

    def test_inflation_reporting_vs_execution(self):
        records = profile(account("bank", 100))
        nominal = snapshot(records, activities=[portfolio.expense(1, source="bank")])
        plan = ReplayPlan(nominal, real_activities=("expense",))
        self.assertEqual(plan.requirements().execution, ("inflation",))
        self.assertEqual(plan.requirements().deterministic, ("bank",))
        req = ReplayPlan(snapshot(records, real=True)).requirements()
        self.assertEqual(req.reporting, ("inflation",))
        self.assertFalse(req.execution)

    def test_unresolved_dependencies(self):
        s = snapshot(profile(account("bank", 100)), rates={})
        with self.assertRaisesRegex(ValueError, "bank"):
            ReplayPlan(s).requirements()
        with self.assertRaisesRegex(ValueError, "unknown"):
            ReplayPlan(s, exposures=(PositionExposure("bank", "unknown"),)).requirements()
