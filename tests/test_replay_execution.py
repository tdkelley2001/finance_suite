"""Synthetic histories, independent financial references and parity at every boundary."""

from dataclasses import replace
from datetime import date
from decimal import Decimal as D, localcontext
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from examples.historical_replay import AGG, BALANCED, INT, PRIMARY, US, sample
from moneylab.domain.planning import ActivityKind, ScheduledAmountChange
from moneylab.economics import AnnualRate, constant_path
from moneylab.economics.rates import CALCULATION_CONTEXT
from moneylab.historical.research_catalog import FRENCH_RF
from moneylab.historical.series import CostBasis
from moneylab.investment.policy import ContributionKind, ContributionPolicy, RebalanceKind, RebalancePolicy
from moneylab.investment.resolve import resolve_opening
from moneylab.projection import PositionExposure, project_economic_path, project_portfolio
from moneylab.projection.results import EffectKind
from moneylab.replay.execution import Execution, Status, UnknownExpense, real_balance, replay
from moneylab.replay.paths import definition, histories
from moneylab.replay.requirements import ReplayPlan

import test_portfolio_projection as p
import test_stochastic_paths as st
from test_monthly_projection import FEB, JAN, account, activity, amounts, debt, payment, profile, snapshot, usd
from test_research_collections import HistoricalStore, save_cpi, save_rf, synthetic_releases


Q = D(".00000001")
FEB20 = date(2020, 2, 1)
MAR20 = date(2020, 3, 1)
OMIT = {"cash": UnknownExpense.OMIT}


def rate_history(store, value="0", version="1"):
    ref = save_rf(store, value=value, version=version)
    d = definition([store], ["cash"], {"cash": FRENCH_RF}, pins={"french-us": ref.content_id})
    return histories([store], [d])[0]


def cash_plan(value, months, **options):
    s = snapshot(profile(account("bank", value)), months=months, rates={}, **options)
    return ReplayPlan(s, exposures=(PositionExposure("bank", "cash"),))


class FinancialExecutionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        root = Path(temp.name)
        cls.zero, cls.loss, cls.half = [rate_history(HistoricalStore(root / str(i)), rate)
                                       for i, rate in enumerate(("0", "-1", "-.5"))]
        store = HistoricalStore(root / "mixed")
        pins = {ref.revision.id: ref.content_id for ref in synthetic_releases(store).values()}
        pins["bls-cpi"] = save_cpi(store).content_id
        def selected(*roles):
            return definition([store], (*roles, "inflation"), {k: PRIMARY[k] for k in roles}, pins=pins)
        cls.prices, cls.mixed, cls.balanced, cls.stocks = histories(
            [store], [selected(), selected(US, AGG), selected(*BALANCED), selected(US)])

    def run_case(self, h, plan, costs=OMIT, start=MAR20):
        w = h.window(start, plan.start_on, plan.horizon)
        return replay(plan, h, w, unknown_costs=costs)

    def test_indexed_spending_and_real_position(self):
        s = snapshot(profile(account("cash", 10000)), months=2, real=True,
                     activities=[p.expense(2000, source="cash")])
        real = self.run_case(self.prices, ReplayPlan(s, real_activities=("expense",)), {}, FEB20)
        nominal = self.run_case(self.prices, ReplayPlan(s), {}, FEB20)
        self.assertEqual(real.last.net_worth, 5980)
        self.assertEqual(nominal.last.net_worth, 6000)
        self.assertEqual(real.projection.months[0].closing.net_worth, 8000)
        self.assertEqual(real_balance(real.last, "cash"), (D(5980) / D("1.02")).quantize(Q))
        self.assertEqual(real.last.real_net_worth, real_balance(real.last, "cash"))
        self.assertNotEqual(real.result.execution_content_id, nominal.result.execution_content_id)

    def test_deflation_and_scheduled_real_change(self):
        s = snapshot(profile(account("cash", 0)), months=2, real=True,
                     activities=[p.income(100, destination="cash")],
                     changes=[ScheduledAmountChange("raise", "income", FEB, usd(200))])
        path = p.explicit_path((p.PRICES, ["-.1", "0"]))
        result = project_economic_path(s, path, (p.static("cash"),), real_activities=("income",))
        self.assertEqual(result.projection.months[-1].closing.net_worth, 280)
        self.assertEqual(result.projection.months[-1].closing.real_net_worth, D("311.11111111"))

    def test_fixed_debt_and_rollback(self):
        s = snapshot(profile(account("cash", 4110), liabilities=[debt(1000, ".12")]), months=2, real=True,
                     activities=[p.expense(2000, source="cash"), payment(100)])
        plan = ReplayPlan(s, real_activities=("expense",))
        r = self.run_case(self.prices, plan, {}, FEB20)
        self.assertEqual(r.status, Status.SHORTFALL)
        self.assertEqual(r.stopped_on, (FEB, MAR20))
        self.assertEqual(amounts(r.last), {"cash": 2010, "loan": 910})
        self.assertEqual(r.last.inflation_index, D("1.01"))
        self.assertEqual(r.projection.termination.shortfalls[0].unfunded, 110)
        self.assertEqual({a.activity_id: a.amount for a in r.projection.termination.planned},
                         {"pay": 100, "expense": 2020})
        self.assertIsNone(r.terminal)
        with self.assertRaisesRegex(ValueError, "income or expense"):
            replace(plan, real_activities=("pay",)).requirements()

    def test_servicing_issue_distinct(self):
        s = snapshot(profile(account("cash", 500), liabilities=[debt(100, ".12")]), real=True)
        r = self.run_case(self.prices, ReplayPlan(s), {})
        self.assertEqual(r.status, Status.STOPPED)
        self.assertIsNone(r.terminal)
        self.assertEqual(r.last, r.projection.opening)

    def test_nonzero_inflation_and_failed_month_three_sources(self):
        # Artificial doubling index makes the annual equivalent exactly representable.
        with TemporaryDirectory() as root:
            store = HistoricalStore(Path(root))
            pins = {"bls-cpi": save_cpi(store, values=[100 * 2**i for i in range(12)]).content_id}
            d = definition([store], ["inflation"], {}, pins=pins)
            prices, = histories([store], [d])
        s = snapshot(profile(account("cash", 40)), months=3, real=True,
                     activities=[p.expense(10, source="cash")])
        plan = ReplayPlan(s, real_activities=("expense",))
        r = self.run_case(prices, plan, {}, FEB20)
        series = st.EconomicSeries("inflation", st.SeriesKind.INFLATION)
        fixed = constant_path(JAN, 3, [series], [AnnualRate("inflation", D(4095))])
        generated = st.realize(st.parameters([st.gaussian(series, "4095", "0")]))
        self.assertEqual(r.last.real_net_worth, D("2.5"))
        self.assertEqual(r.projection.termination.shortfalls[0].unfunded, 30)
        for path in (fixed, generated):
            result = project_economic_path(s, path, [p.static("cash")], real_activities=plan.real_activities)
            self.assertEqual(result.projection, r.projection)
            self.assertEqual(real_balance(result.projection.months[1].closing, "cash"), D("2.5"))

    def test_total_loss_and_later_inflows(self):
        plan = cash_plan(100, 2, activities=[p.income(20, destination="bank")])
        for history, expected in [(self.loss, 20), (self.half, 55), (self.zero, 140)]:
            r = self.run_case(history, plan)
            self.assertEqual(r.terminal.net_worth, expected)
            self.assertEqual(r, self.run_case(history, plan))

    def test_no_unauthorized_funding(self):
        s = snapshot(profile(account("rich", 2000), account("bank", 1)), rates={"rich": "0"},
                     activities=[p.expense(100, source="bank")])
        r = self.run_case(self.zero, ReplayPlan(s, exposures=(PositionExposure("bank", "cash"),)))
        self.assertEqual(r.status, Status.SHORTFALL)
        self.assertEqual(r.last.net_worth, 2001)
        self.assertEqual(r.projection.termination.shortfalls[0].unfunded, 99)

    def test_net_proxy_and_unknown_basis(self):
        plan = sample({US: ".6", AGG: ".4"}, 2, fee=".012", advisory=".003")
        original = plan.to_json()
        with self.assertRaisesRegex(ValueError, "unknown-cost"):
            self.run_case(self.mixed, plan, {})
        r = self.run_case(self.mixed, plan, {US: UnknownExpense.APPLY})
        other = self.run_case(self.mixed, plan, {US: UnknownExpense.OMIT})
        self.assertEqual(Execution.from_json(r.execution.to_json()), r.execution)
        self.assertEqual(original, plan.to_json())
        self.assertNotEqual(other.execution.content_id, r.execution.content_id)
        self.assertGreater(other.last.net_worth, r.last.net_worth)
        decisions = {c.investment_id: c for c in r.execution.costs}
        self.assertEqual(decisions[US].source_basis, CostBasis.UNKNOWN)
        self.assertEqual(decisions[AGG].configured_fund, D(".012"))
        self.assertIn("proxy", decisions[AGG].reason)
        self.assertIsNone(decisions[AGG].applied_fund)
        self.assertEqual(decisions[AGG].applied_advisory, D(".003"))
        sleeves = {s.sleeve_id: s.amounts for s in r.result.months[0].effects[0].sleeves}
        self.assertEqual(sleeves[AGG].fund_expense, 0)
        self.assertGreater(sleeves[AGG].advisory_fee, 0)
        with localcontext(CALCULATION_CONTEXT):
            fee = 1 - D(".988") ** (D(1) / 12)
            self.assertEqual(sleeves[US].fund_expense, (60000 * D("1.027") * fee).quantize(Q))

    def test_gross_and_unknown_rebalance(self):
        plan = sample(BALANCED, 2, fee=".01", income=200)
        r = self.run_case(self.balanced, plan, {US: UnknownExpense.OMIT})
        decisions = {c.investment_id: c for c in r.execution.costs}
        self.assertEqual(decisions[INT].source_basis, CostBasis.GROSS)
        self.assertEqual(decisions[INT].applied_fund, D(".01"))
        self.assertIsNone(decisions[US].applied_fund)
        self.assertEqual(r.result.months[0].effects[0].amounts.external_credits, 200)
        self.assertNotEqual(r.result.months[0].closing.accounts[0].current_weights()[US], D(".6"))
        self.assertFalse(r.result.months[0].rebalances)

    def test_unreachable_zero_weight_needs_no_price(self):
        r = self.run_case(self.stocks, sample({US: "1", AGG: "0"}, 2), {US: UnknownExpense.OMIT})
        self.assertEqual(p.sleeve_values(r.result)[AGG], 0)
        self.assertEqual(len(r.execution.costs), 1)

    def test_detailed_failed_month_commits_nothing(self):
        r = self.run_case(self.balanced, sample(BALANCED, 2, value=50, spending=200, fee=".01"),
                          {US: UnknownExpense.APPLY})
        self.assertEqual(r.status, Status.SHORTFALL)
        self.assertFalse(r.result.months)
        self.assertFalse(r.projection.months)
        self.assertEqual(r.last.net_worth, 50)

    def test_identical_detailed_execution_three_sources(self):
        flows = [payment(60), p.transfer(100), activity("save", ActivityKind.CONTRIBUTION, 25,
                 source="cash", destination="brokerage"), activity("out", ActivityKind.WITHDRAWAL, 5,
                 source="brokerage", destination="cash"), p.income(10)]
        s = snapshot(profile(p.brokerage(600, 400), account("cash", 1000), liabilities=[debt(500, ".06")]),
                     rates={"cash": "0"}, months=3, activities=flows,
                     changes=[ScheduledAmountChange("raise", "income", FEB, usd(70))])
        rule = p.policy(target=p.weights(equity=".5", bond=".5"),
                        contribution=ContributionPolicy(ContributionKind.TARGET),
                        withdrawal=p.WithdrawalPolicy(p.WithdrawalKind.PROPORTIONAL),
                        rebalance=RebalancePolicy(RebalanceKind.CALENDAR, (2,)))
        models = p.model(p.direct("cash", "rf"), p.constant(".06"), fund=D(".01"))
        inv = p.plan_for(p.modeled_account(policy=rule, fee=D(".002")), investments=models)
        opening = resolve_opening(s, inv)
        r = self.run_case(self.zero, ReplayPlan(s, opening), {"cash": UnknownExpense.APPLY})
        series = st.EconomicSeries("rf", st.SeriesKind.INVESTMENT_RETURN)
        explicit = constant_path(JAN, 3, [series], [AnnualRate("rf", D(0))])
        generated = st.realize(st.parameters([st.gaussian(series, "0", "0")]))
        for path in (explicit, generated):
            comparison = project_portfolio(s, opening.bind(s, path), path=path)
            self.assertEqual(comparison.projection, r.projection)
            self.assertEqual(comparison.months, r.result.months)
        self.assertTrue(r.result.months[1].rebalances)
        self.assertEqual(r.projection.months[0].reconciliation.net_worth_residual, 0)
        self.assertIn(EffectKind.INTEREST_ACCRUED, {e.kind for e in r.projection.months[0].effects})
