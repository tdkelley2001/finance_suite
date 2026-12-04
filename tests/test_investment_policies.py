"""Independent directed-allocation, trigger, and settlement references."""

from dataclasses import FrozenInstanceError, replace
from datetime import date
from decimal import Decimal as D, localcontext
from fractions import Fraction
from itertools import product
import json
from pathlib import Path
import subprocess
import sys
import unittest

from moneylab.domain.profile import Access, AssetClass, Holding
from moneylab.domain.values import Revision
from moneylab.investment.models import Investment, Sleeve
from moneylab.investment.policy import (
    ContributionKind, ContributionPolicy, DriftBasis, DriftThreshold, RebalanceKind, RebalancePolicy,
    WithdrawalKind, WithdrawalPolicy, ZeroTargetRule,
)
from moneylab.investment.resolve import resolve_investments
from moneylab.projection import PORTFOLIO_METHODOLOGY, ProjectionReadinessError, ReconciliationError, project_portfolio
from moneylab.projection.investment_allocation import _bounded_shares, directed_allocation
from moneylab.projection.investment_settlement import reconcile_investments
from moneylab.projection.portfolio_results import RebalanceReason
from moneylab.projection.results import EffectKind

from test_investment_domain import constant, holdings, modeled_account, plan_for, weights
from test_monthly_projection import FEB, account, amounts, profile, snapshot, usd, value
from test_portfolio_projection import (
    brokerage, expense, income, inputs, model, path_models, policy, sleeve_values, transfer, two_returns,
)


UNIT = D(".00000001")
TARGET = weights(equity=".6", bond=".4")
DIRECTED_CREDIT = ContributionPolicy(ContributionKind.REBALANCE_DIRECTED)
DIRECTED_DEBIT = WithdrawalPolicy(WithdrawalKind.REBALANCE_DIRECTED)
PROPORTIONAL = WithdrawalPolicy(WithdrawalKind.PROPORTIONAL)
CALENDAR = RebalancePolicy(RebalanceKind.CALENDAR, (1,))
CALENDAR_REASON = RebalanceReason.CALENDAR
THRESHOLD_REASON = RebalanceReason.THRESHOLD


def _threshold(basis, fraction, *, zero_rule=None, zero_fraction=None, kind=RebalanceKind.THRESHOLD, months=()):
    return RebalancePolicy(kind, months, DriftThreshold(
        basis, D(fraction), zero_rule, None if zero_fraction is None else D(zero_fraction),
    ))


def _one_month(equity, bond, rule, *, activities=()):
    financial = snapshot(profile(brokerage(equity, bond)), rates={}, activities=activities)
    return project_portfolio(financial, inputs(financial, investment_policy=rule))


def _cash_inputs(equity, bond, cash, rule, *, flows=(), access=Access.UNRESTRICTED, cash_exposure="cash"):
    record = replace(brokerage(equity, bond, total=equity + bond + cash, access=access), holdings=[
        *holdings(equity, bond), Holding("cash-holding", AssetClass.CASH, value=usd(cash)),
    ])
    financial = snapshot(profile(record), rates={}, activities=flows)
    base = modeled_account(policy=rule)
    detailed = replace(base, sleeves=(*base.sleeves, Sleeve("cash-sleeve", "cash-model", "cash-holding")))
    models = (*model(), Investment("cash-model", "Cash model", treatment=constant(exposure=cash_exposure)))
    return financial, resolve_investments(financial, plan_for(detailed, investments=models))


def _cash_rule(secondary, *, target=None, rebalance=RebalancePolicy()):
    return policy(target=target, rebalance=rebalance,
                  withdrawal=WithdrawalPolicy(WithdrawalKind.CASH_FIRST, cash_sleeve_id="cash-sleeve",
                                              secondary=secondary))


class DirectedAllocationTests(unittest.TestCase):
    def test_contribution_reduces_drift_and_can_restore_the_target(self):
        rule = policy(contribution=DIRECTED_CREDIT, target=TARGET)
        for credit, equity, bond in ((10000, 70000, 40000), (20000, 72000, 48000)):
            with self.subTest(credit=credit):
                result = _one_month(70000, 30000, rule, activities=[income(credit)])
                self.assertEqual(sleeve_values(result), {"equity": equity, "bond": bond})
                sleeves = result.months[0].effects[0].sleeves
                self.assertEqual([row.amounts.external_credits for row in sleeves], [bond - 30000, equity - 70000])
                self.assertTrue(all(row.amounts.debits == 0 for row in sleeves))
                self.assertEqual(result.months[0].rebalances, ())

    def test_three_way_contribution_matches_the_equal_marginal_solution(self):
        opening = {"a": D(70000), "b": D(20000), "c": D(10000)}
        target = {"a": D(".5"), "b": D(".3"), "c": D(".2")}
        allocation = directed_allocation(D(10000), opening, target, withdrawal=False)
        self.assertEqual(allocation, {"a": 0, "b": 5500, "c": 4500})
        self.assertEqual(33000 - 20000 - allocation["b"], 22000 - 10000 - allocation["c"])

    def test_continuous_solution_respects_both_bounds_and_common_marginal_level(self):
        centers = {"high": Fraction(8), "mid": Fraction(4), "low": Fraction(-1), "other": Fraction(2)}
        capacities = {"high": 3, "mid": 8, "low": 4, "other": 8}
        shares = _bounded_shares(6, centers, capacities)
        self.assertEqual(shares, {"high": 3, "mid": Fraction(5, 2), "low": 0, "other": Fraction(1, 2)})
        gaps = {key: centers[key] - shares[key] for key in shares}
        self.assertEqual(gaps["mid"], gaps["other"])
        self.assertGreater(gaps["high"], gaps["mid"])
        self.assertLess(gaps["low"], gaps["mid"])

    def test_both_allocators_match_exhaustive_small_grid_optima(self):
        ids = ("a", "b", "c")
        targets = ((".25", ".25", ".5"), ("0", ".2", ".8"), (".33333333", ".33333333", ".33333334"))
        for before, target in product(product(range(4), repeat=3), targets):
            opening = dict(zip(ids, (n * UNIT for n in before)))
            weights_by_id = dict(zip(ids, map(D, target)))
            for withdrawal, units in [(False, n) for n in (1, 2, 5)] + [
                (True, n) for n in range(1, sum(before) + 1)
            ]:
                direction = -1 if withdrawal else 1
                final_total = sum(before) + direction * units
                desired = tuple(Fraction(weight) * final_total for weight in target)
                def objective(share):
                    return sum((value + direction * change - ideal) ** 2
                               for value, change, ideal in zip(before, share, desired))

                candidates = (
                    (a, b, units - a - b)
                    for a in range(units + 1) for b in range(units - a + 1)
                    if not withdrawal or (a <= before[0] and b <= before[1] and units - a - b <= before[2])
                )
                result = directed_allocation(units * UNIT, opening, weights_by_id, withdrawal=withdrawal)
                self.assertTrue(all(result[key] % UNIT == 0 for key in ids))
                share = tuple(int(result[key] / UNIT) for key in ids)
                self.assertEqual(sum(share), units)
                self.assertTrue(all(change >= 0 for change in share))
                if withdrawal:
                    self.assertTrue(all(change <= value for change, value in zip(share, before)))
                self.assertEqual(objective(share), min(map(objective, candidates)), (before, target, units, withdrawal))

    def test_ties_reordering_zero_targets_and_future_destinations(self):
        for withdrawal in (False, True):
            opening = {"b": 2 * UNIT, "a": 2 * UNIT}
            unit = directed_allocation(UNIT, opening, {"a": D(".5"), "b": D(".5")}, withdrawal=withdrawal)
            reversed_unit = directed_allocation(UNIT, dict(reversed(tuple(opening.items()))),
                                                {"b": D(".5"), "a": D(".5")}, withdrawal=withdrawal)
            self.assertEqual(unit, {"a": UNIT, "b": 0})
            self.assertEqual(unit, reversed_unit)

        target = weights(equity=0, bond=1)
        plan = plan_for(modeled_account(has_reported=False, policy=policy(target=target, contribution=DIRECTED_CREDIT)))
        financial = snapshot(profile(replace(brokerage(0, 0), holdings=())), rates={}, activities=[income(100)])
        result = project_portfolio(financial, resolve_investments(financial, plan))
        self.assertEqual(sleeve_values(result), {"equity": 0, "bond": 100})

    def test_directed_credits_use_the_preexisting_composition_at_each_credit_stage(self):
        debit = WithdrawalPolicy(WithdrawalKind.CUSTOM, custom=weights(equity=1, bond=0))
        financial = snapshot(profile(brokerage(70, 30), account("cash", 20)), rates={"cash": "0"},
                             activities=[income(10), expense(10), transfer(20)])
        resolved = inputs(financial, investment_policy=policy(target=TARGET, contribution=DIRECTED_CREDIT,
                                                             withdrawal=debit))
        result = project_portfolio(financial, resolved)
        self.assertEqual(sleeve_values(result), {"equity": 72, "bond": 48})
        bond, equity = result.months[0].effects[0].sleeves
        self.assertEqual((bond.amounts.external_credits, equity.amounts.external_credits), (10, 0))
        self.assertEqual((bond.amounts.internal_credits, equity.amounts.internal_credits), (8, 12))

    def test_directed_withdrawal_reduces_drift_and_can_restore_the_target(self):
        rule = policy(withdrawal=DIRECTED_DEBIT, target=TARGET)
        for debit, equity, bond in ((10000, 60000, 30000), (25000, 45000, 30000)):
            with self.subTest(debit=debit):
                result = _one_month(70000, 30000, rule, activities=[expense(debit)])
                self.assertEqual(sleeve_values(result), {"equity": equity, "bond": bond})
                self.assertEqual([row.amounts.debits for row in result.months[0].effects[0].sleeves], [0, debit])
                self.assertEqual(result.projection.months[0].reconciliation.economic_change, -debit)

    def test_withdrawal_can_deplete_a_zero_target_and_completely_liquidate(self):
        rule = policy(withdrawal=DIRECTED_DEBIT, target=weights(equity=1, bond=0))
        result = _one_month(70, 30, rule, activities=[expense(30)])
        self.assertEqual(sleeve_values(result), {"equity": 70, "bond": 0})
        scheduled = replace(rule, rebalance=CALENDAR)
        result = _one_month(70, 30, scheduled, activities=[expense(100)])
        self.assertEqual(sleeve_values(result), {"equity": 0, "bond": 0})
        self.assertIsNone(result.months[0].closing.accounts[0].current_weights())
        self.assertEqual(result.months[0].rebalances[0].one_way_traded_value, 0)

    def test_large_projected_balances_and_decimal_context(self):
        financial = snapshot(profile(brokerage(100000000000000, 3)), rates={}, activities=[expense(5)])
        path = two_returns(["100000000000000"], ["0"])
        resolved = inputs(financial, path=path, holdings_model=path_models(),
                          investment_policy=policy(target=weights(equity=1, bond=0), withdrawal=DIRECTED_DEBIT))
        baseline = project_portfolio(financial, resolved, path=path)
        with localcontext(prec=4):
            result = project_portfolio(financial, resolved, path=path)
        self.assertEqual(baseline.to_json(), result.to_json())
        with localcontext(prec=60):
            self.assertEqual(sleeve_values(result),
                             {"equity": D("100000000000000") * D("100000000000001") - 2, "bond": 0})


class CashFirstTests(unittest.TestCase):
    def test_proportional_secondary_after_combined_debits(self):
        financial, resolved = _cash_inputs(600, 300, 100, _cash_rule(PROPORTIONAL),
                                           flows=[expense(150), expense(100, key="second")])
        result = project_portfolio(financial, resolved)
        self.assertEqual(sleeve_values(result), {"cash-sleeve": 0, "equity": 500, "bond": 250})
        self.assertEqual({item.sleeve_id: item.amounts.debits for item in result.months[0].effects[0].sleeves},
                         {"cash-sleeve": 100, "equity": 100, "bond": 50})

    def test_cash_covers_full_debit_and_zero_cash_uses_secondary(self):
        secondary = WithdrawalPolicy(WithdrawalKind.CUSTOM, custom=weights(equity=0, bond=1, **{"cash-sleeve": 0}))
        financial, resolved = _cash_inputs(900, 0, 100, _cash_rule(secondary), flows=[expense(80)])
        result = project_portfolio(financial, resolved)
        self.assertEqual(sleeve_values(result), {"cash-sleeve": 20, "equity": 900, "bond": 0})
        financial, resolved = _cash_inputs(600, 300, 0, _cash_rule(PROPORTIONAL), flows=[expense(150)])
        self.assertEqual(sleeve_values(project_portfolio(financial, resolved)),
                         {"cash-sleeve": 0, "equity": 500, "bond": 250})

    def test_custom_and_directed_cash_secondaries_and_post_liquidation_rebalance(self):
        secondary = WithdrawalPolicy(WithdrawalKind.CUSTOM, custom=weights(equity=1, bond=0, **{"cash-sleeve": 0}))
        financial, resolved = _cash_inputs(600, 300, 100, _cash_rule(secondary), flows=[expense(250)])
        self.assertEqual(sleeve_values(project_portfolio(financial, resolved)),
                         {"cash-sleeve": 0, "equity": 450, "bond": 300})
        target = weights(equity=".6", bond=".3", **{"cash-sleeve": ".1"})
        rule = _cash_rule(DIRECTED_DEBIT, target=target)
        financial, resolved = _cash_inputs(600, 300, 100, rule, flows=[expense(250)])
        result = project_portfolio(financial, resolved)
        self.assertEqual(sleeve_values(result), {"cash-sleeve": 0, "equity": D("487.5"), "bond": D("262.5")})
        financial, resolved = _cash_inputs(600, 300, 100, replace(rule, rebalance=CALENDAR), flows=[expense(250)])
        result = project_portfolio(financial, resolved)
        self.assertEqual(sleeve_values(result), {"cash-sleeve": 75, "equity": 450, "bond": 225})
        self.assertEqual(result.months[0].rebalances[0].purchases, 75)

    def test_secondary_shortfall_does_not_commit_cash_use_or_rebalance(self):
        secondary = WithdrawalPolicy(WithdrawalKind.CUSTOM, custom=weights(equity=0, bond=1, **{"cash-sleeve": 0}))
        target = weights(equity=".5", bond=".5", **{"cash-sleeve": 0})
        rule = _cash_rule(secondary, target=target, rebalance=CALENDAR)
        financial, resolved = _cash_inputs(600, 300, 100, rule, flows=[expense(450)])
        result = project_portfolio(financial, resolved)
        self.assertEqual(result.months, ())
        self.assertEqual(result.projection.months, ())
        self.assertEqual(sleeve_values(result), {"cash-sleeve": 100, "equity": 600, "bond": 300})
        issue = result.projection.termination.issues[0]
        self.assertEqual((issue.code, issue.amount), ("insufficient_sleeve_funding", 50))

    def test_complete_cash_first_liquidation_and_access_restrictions(self):
        financial, resolved = _cash_inputs(600, 300, 100, _cash_rule(PROPORTIONAL), flows=[expense(1000)])
        self.assertEqual(sleeve_values(project_portfolio(financial, resolved)), {"cash-sleeve": 0, "equity": 0, "bond": 0})
        financial, resolved = _cash_inputs(600, 300, 100, _cash_rule(PROPORTIONAL), flows=[expense(50)],
                                           access=Access.CONDITIONAL)
        with self.assertRaisesRegex(ProjectionReadinessError, "unrestricted access"):
            project_portfolio(financial, resolved)
        with self.assertRaisesRegex(ValueError, "explicitly cash-exposed"):
            _cash_inputs(600, 300, 100, _cash_rule(PROPORTIONAL), cash_exposure="us-bond-aggregate")
        with self.assertRaisesRegex(ValueError, "non-cash-first"):
            _cash_rule(_cash_rule(PROPORTIONAL).withdrawal)


class RebalanceTests(unittest.TestCase):
    def test_calendar_rebalance_reports_purchases_sales_and_preserves_account_value(self):
        financial = snapshot(profile(brokerage(60000, 40000)), rates={})
        path = two_returns([".2"], ["-.05"])
        rule = policy(target=TARGET, rebalance=CALENDAR)
        result = project_portfolio(financial, inputs(financial, path=path, holdings_model=path_models(),
                                                     investment_policy=rule), path=path)
        self.assertEqual(sleeve_values(result), {"equity": 66000, "bond": 44000})
        month = result.months[0]
        report, = month.rebalances
        self.assertEqual(report.policy_revision, rule.revision)
        self.assertEqual(report.reasons, (CALENDAR_REASON,))
        self.assertEqual((report.purchases, report.sales, report.one_way_traded_value), (6000, 6000, 6000))
        self.assertEqual({row.sleeve_id: (row.before, row.target, row.trade, row.after) for row in report.sleeves},
                         {"equity": (72000, 66000, -6000, 66000), "bond": (38000, 44000, 6000, 44000)})
        self.assertEqual(result.projection.months[0].closing.net_worth, 110000)
        self.assertEqual([item.kind for item in result.projection.months[0].effects], [EffectKind.ACCOUNT_RETURN])

    def test_actual_calendar_months_across_years_never_trade_at_opening(self):
        for start, schedule, expected in (
            (date(2030, 4, 1), (3, 6, 9, 12), [(2030, 6), (2030, 9), (2030, 12), (2031, 3), (2031, 6),
                                               (2031, 9), (2031, 12), (2032, 3)]),
            (date(2030, 12, 1), (12,), [(2030, 12), (2031, 12)]),
        ):
            with self.subTest(start=start):
                owned = replace(brokerage(70, 30), valuation=value(100, start))
                financial = snapshot(profile(owned), rates={}, start=start, months=24)
                rule = policy(target=TARGET, rebalance=RebalancePolicy(RebalanceKind.CALENDAR, schedule))
                result = project_portfolio(financial, inputs(financial, investment_policy=rule))
                self.assertEqual([item.value for item in result.opening.accounts[0].sleeves], [30, 70])
                evaluated = [month for month in result.months if month.rebalances]
                self.assertEqual([(month.period.start_on.year, month.period.start_on.month)
                                  for month in evaluated], expected)
                self.assertEqual([month.rebalances[0].one_way_traded_value for month in evaluated],
                                 [10] + [0] * (len(expected) - 1))

    def test_absolute_threshold_strictly_exceeds_at_the_monetary_grid(self):
        rule = policy(target=TARGET, rebalance=_threshold(DriftBasis.ABSOLUTE, ".05"))
        for equity, activated in ((D(65) - UNIT, False), (D(65), False), (D(65) + UNIT, True)):
            with self.subTest(equity=equity):
                result = _one_month(equity, 100 - equity, rule)
                self.assertEqual(bool(result.months[0].rebalances), activated)
                self.assertEqual(sleeve_values(result)["equity"], 60 if activated else equity)

    def test_relative_threshold_equality_and_small_positive_target(self):
        rule = policy(target=weights(equity=".2", bond=".8"), rebalance=_threshold(DriftBasis.RELATIVE, ".25"))
        for equity, activated in ((D(25) - UNIT, False), (D(25), False), (D(25) + UNIT, True)):
            self.assertEqual(bool(_one_month(equity, 100 - equity, rule).months[0].rebalances), activated)
        small = weights(equity=".01", bond=".99")
        result = _one_month("1.5", "98.5", policy(target=small, rebalance=_threshold(DriftBasis.RELATIVE, ".49")))
        self.assertEqual(sleeve_values(result), {"equity": 1, "bond": 99})
        result = _one_month("1.5", "98.5", policy(target=small, rebalance=_threshold(DriftBasis.ABSOLUTE, ".01")))
        self.assertEqual(result.months[0].rebalances, ())

    def test_relative_zero_targets_and_zero_account(self):
        target = weights(equity=1, bond=0)
        any_positive = _threshold(DriftBasis.RELATIVE, ".1", zero_rule=ZeroTargetRule.ANY_POSITIVE)
        with_tolerance = _threshold(DriftBasis.RELATIVE, ".1", zero_rule=ZeroTargetRule.ABSOLUTE, zero_fraction=".05")
        for rebalance, bond, activated in ((any_positive, 0, False), (any_positive, UNIT, True),
                                          (with_tolerance, D(5) - UNIT, False), (with_tolerance, 5, False),
                                          (with_tolerance, D(5) + UNIT, True)):
            result = _one_month(100 - bond, bond, policy(target=target, rebalance=rebalance))
            self.assertEqual(bool(result.months[0].rebalances), activated)
        result = _one_month(0, 0, policy(target=target, rebalance=any_positive))
        self.assertIsNone(result.months[0].closing.accounts[0].current_weights())
        self.assertEqual(result.months[0].rebalances, ())
        scheduled = _one_month(0, 0, policy(target=target, rebalance=CALENDAR))
        self.assertEqual(scheduled.months[0].rebalances[0].reasons, (CALENDAR_REASON,))
        self.assertEqual(scheduled.months[0].rebalances[0].one_way_traded_value, 0)

    def test_threshold_can_activate_without_a_distinct_grid_target(self):
        rule = policy(target=TARGET, rebalance=_threshold(DriftBasis.ABSOLUTE, ".1"))
        result = _one_month(UNIT, 0, rule)
        report, = result.months[0].rebalances
        self.assertEqual(report.reasons, (THRESHOLD_REASON,))
        self.assertEqual(report.one_way_traded_value, 0)
        self.assertTrue(all(row.trade == 0 for row in report.sleeves))
        self.assertEqual(result.projection.months[0].effects, ())

    def test_or_and_scheduled_threshold_remain_distinct(self):
        either, gated = RebalanceKind.CALENDAR_OR_THRESHOLD, RebalanceKind.THRESHOLD_ON_SCHEDULE
        cases = (
            (either, (2,), 70, (THRESHOLD_REASON,)),
            (either, (1,), 64, (CALENDAR_REASON,)),
            (either, (1,), 70, (CALENDAR_REASON, THRESHOLD_REASON)),
            (gated, (2,), 70, ()),
            (gated, (1,), 64, ()),
            (gated, (1,), 70, (CALENDAR_REASON, THRESHOLD_REASON)),
        )
        for kind, months, equity, reasons in cases:
            with self.subTest(kind=kind, months=months, equity=equity):
                rebalance = _threshold(DriftBasis.ABSOLUTE, ".05", kind=kind, months=months)
                result = _one_month(equity, 100 - equity, policy(target=TARGET, rebalance=rebalance))
                reports = result.months[0].rebalances
                self.assertEqual(tuple(item.reasons for item in reports), (reasons,) if reasons else ())

    def test_rebalance_uses_composition_after_returns_fees_and_all_financial_activity(self):
        records = profile(brokerage(600, 400), account("cash", 100))
        financial = snapshot(records, rates={"cash": "0"}, activities=[income(50), expense(70), transfer(20)])
        path = two_returns([".1"], ["0"])
        contribution = ContributionPolicy(ContributionKind.TARGET)
        debit = WithdrawalPolicy(WithdrawalKind.CUSTOM, custom=weights(equity=1, bond=0))
        rule = policy(target=TARGET, contribution=contribution, withdrawal=debit,
                      rebalance=_threshold(DriftBasis.RELATIVE, ".01"))
        holdings_model = model(path_models()[0].treatment, path_models()[1].treatment, fund=D(".12"))
        resolved = inputs(financial, path=path, holdings_model=holdings_model, investment_policy=rule, advisory=D(".24"))
        result = project_portfolio(financial, resolved, path=path)
        fund = (660 * (1 - D(".88") ** (D(1) / 12))).quantize(UNIT)
        advisory = ((1060 - fund) * (1 - D(".76") ** (D(1) / 12))).quantize(UNIT)
        equity_fee = (advisory * (660 - fund) / (1060 - fund)).quantize(UNIT)
        equity = 660 - fund - equity_fee + 30 - 70 + 12
        bond = 400 - (advisory - equity_fee) + 20 + 8
        report, = result.months[0].rebalances
        self.assertEqual({row.sleeve_id: row.before for row in report.sleeves}, {"equity": equity, "bond": bond})
        target_equity = ((equity + bond) * D(".6")).quantize(UNIT)
        self.assertEqual(sleeve_values(result), {"equity": target_equity, "bond": equity + bond - target_equity})
        self.assertEqual(amounts(result.projection.months[0].closing), {"brokerage": equity + bond, "cash": 80})
        self.assertEqual(result.projection.months[0].reconciliation.economic_change, 40 - fund - advisory)

    def test_stopped_month_cannot_be_repaired_by_a_later_rebalance_or_internal_receipt(self):
        records = profile(brokerage(60, 40), account("cash", 200))
        rule = policy(target=TARGET, rebalance=CALENDAR, withdrawal=DIRECTED_DEBIT,
                      contribution=ContributionPolicy(ContributionKind.TARGET))
        financial = snapshot(records, rates={"cash": "0"}, activities=[expense(110), transfer(30)])
        result = project_portfolio(financial, inputs(financial, investment_policy=rule))
        self.assertEqual(result.projection.termination.shortfalls[0].unfunded, 10)
        self.assertEqual(result.months, ())
        self.assertEqual(sleeve_values(result), {"equity": 60, "bond": 40})

    def test_unrelated_funding_stop_discards_scheduled_rebalance_and_fees(self):
        records = profile(brokerage(60, 40), account("cash", 11))
        financial = snapshot(records, rates={"cash": "0"}, months=2,
                             activities=[expense(12, source="cash", start=FEB)])
        path = two_returns([".2", ".3"], ["-.05", "0"])
        rule = policy(target=TARGET, rebalance=RebalancePolicy(RebalanceKind.CALENDAR, (1, 2)))
        resolved = inputs(financial, path=path, holdings_model=path_models(), investment_policy=rule, advisory=D(".12"))
        result = project_portfolio(financial, resolved, path=path)
        self.assertEqual(result.projection.termination.period.start_on, FEB)
        self.assertEqual((len(result.months), len(result.projection.months)), (1, 1))
        self.assertGreater(result.months[0].rebalances[0].one_way_traded_value, 0)
        self.assertGreater(result.months[0].effects[0].amounts.advisory_fee, 0)
        self.assertEqual(sum(sleeve_values(result).values()), amounts(result.projection.months[-1].closing)["brokerage"])

    def test_reconciliation_rejects_tampered_trades_and_activity_classification(self):
        result = _one_month(70, 30, policy(target=TARGET, rebalance=CALENDAR))
        month = result.months[0]
        record, = month.rebalances
        bond, equity = record.sleeves
        closing = amounts(result.projection.months[0].closing)
        cases = (
            (replace(record, sleeves=(replace(bond, trade=D(11), after=D(41), target=D(41)), equity)),
             "purchases and sales"),
            (replace(record, sleeves=(replace(bond, trade=D(11)), equity)), "invalid rebalancing trade"),
            (replace(record, purchases=11), "purchases and sales"),
            (replace(record, sleeves=(replace(bond, before=D(29), trade=D(11)),
                                      replace(equity, before=D(71), trade=D(-11))),
                     purchases=11, sales=11), "values disagree"),
        )
        for changed, message in cases:
            with self.assertRaisesRegex(ReconciliationError, message):
                reconcile_investments(result.opening, month.closing, month.effects, closing, (), rebalances=(changed,))
        with self.assertRaisesRegex(ReconciliationError, "financial account"):
            reconcile_investments(result.opening, month.closing, month.effects, {"brokerage": 101}, (),
                                  rebalances=(record,))
        flowed = _one_month(70, 30, policy(target=TARGET, contribution=DIRECTED_CREDIT), activities=[income(10)])
        wrong = replace(flowed.projection.months[0].effects[0], kind=EffectKind.ASSET_REVALUATION)
        with self.assertRaisesRegex(ReconciliationError, "unexpected financial effect kind"):
            month = flowed.months[0]
            reconcile_investments(flowed.opening, month.closing, month.effects, {"brokerage": 110}, (wrong,))


class PolicyComparisonTests(unittest.TestCase):
    def test_common_path_no_calendar_and_threshold_strategies(self):
        path = two_returns([".2", ".2", "-.1"], ["-.05", "0", ".05"])
        financial = snapshot(profile(brokerage(600, 400)), rates={}, months=3, methodology=PORTFOLIO_METHODOLOGY)
        original = financial.to_json(), path.to_json()
        policies = (RebalancePolicy(), CALENDAR, _threshold(DriftBasis.ABSOLUTE, ".08"))
        tests = ((D("777.6"), 399, 0), (D("712.8"), 462, 60), (D("671.76"), D("522.48"), D("117.6")))
        identities = set()
        for trigger, (equity, bond, traded) in zip(policies, tests):
            resolved = inputs(financial, path=path, holdings_model=path_models(),
                              investment_policy=policy(target=TARGET, rebalance=trigger))
            saved = resolved.to_json()
            result = project_portfolio(financial, resolved, path=path)
            self.assertEqual(sleeve_values(result), {"equity": equity, "bond": bond})
            self.assertEqual(sum(report.one_way_traded_value for month in result.months for report in month.rebalances),
                             traded)
            self.assertEqual(result.projection.opening.net_worth, 1000)
            self.assertEqual(result.execution.path_content_id, path.content_id)
            self.assertEqual(result.to_json(), project_portfolio(financial, resolved, path=path).to_json())
            self.assertEqual(resolved.to_json(), saved)
            identities.add(result.execution_content_id)
        self.assertEqual(len(identities), 3)
        self.assertEqual((financial.to_json(), path.to_json()), original)

    def test_common_path_directed_and_existing_credit_and_debit_policies(self):
        path = two_returns(["0", ".1"], ["0", "-.05"])
        cases = (
            ([replace(income(100), end_before=FEB)], policy(target=TARGET, contribution=ContributionPolicy(
                ContributionKind.TARGET,
            )), policy(target=TARGET, contribution=DIRECTED_CREDIT), (1159, 1150)),
            ([replace(expense(100), end_before=FEB)], policy(target=TARGET, withdrawal=PROPORTIONAL),
             policy(target=TARGET, withdrawal=DIRECTED_DEBIT), (D("949.5"), 945)),
        )
        for flows, fixed, directed, totals in cases:
            financial = snapshot(profile(brokerage(700, 300)), rates={}, months=2, activities=flows)
            results = []
            for rule in (fixed, directed):
                resolved = inputs(financial, path=path, holdings_model=path_models(), investment_policy=rule)
                results.append(project_portfolio(financial, resolved, path=path))
            self.assertEqual(tuple(item.projection.months[-1].closing.net_worth for item in results), totals)
            self.assertNotEqual(results[0].execution_content_id, results[1].execution_content_id)

    def test_result_version_and_framework_independence(self):
        rule = policy(target=TARGET, contribution=DIRECTED_CREDIT, rebalance=CALENDAR)
        result = _one_month(70, 30, rule, activities=[income(20)])
        wire = json.loads(result.to_json())
        self.assertEqual(wire["schema_version"], 2)
        self.assertEqual(wire["execution"]["execution_methodology"]["version"], "2.0.0")
        self.assertEqual(wire["months"][0]["rebalances"][0]["purchases"], "0")
        with self.assertRaises(FrozenInstanceError):
            result.months[0].rebalances[0].purchases = 10
        old = snapshot(profile(brokerage(70, 30)), rates={}, methodology=Revision("portfolio-monthly-projection", "1.0.0"))
        with self.assertRaisesRegex(ProjectionReadinessError, "requested methodology differs"):
            project_portfolio(old, inputs(old))
        code = """
import sys
sys.path.insert(0, "tests")
from test_investment_policies import _one_month, policy, TARGET, DIRECTED_CREDIT, CALENDAR, income, sleeve_values
result = _one_month(70, 30, policy(target=TARGET, contribution=DIRECTED_CREDIT, rebalance=CALENDAR), activities=[income(20)])
assert sleeve_values(result) == {"equity": 72, "bond": 48}
assert not any(name.split(".")[0] in {"streamlit", "supabase", "suite"} for name in sys.modules)
"""
        subprocess.run([sys.executable, "-S", "-c", code], cwd=Path(__file__).resolve().parents[1], check=True)
