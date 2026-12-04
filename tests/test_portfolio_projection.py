"""Independent financial references and settlement checks for M04B2."""

from dataclasses import FrozenInstanceError, replace
from decimal import Decimal as D, localcontext
import json
from pathlib import Path
import subprocess
import sys
import unittest

from moneylab.configuration.snapshot import ResolvedAnalysis
from moneylab.domain.planning import ActivityKind, ScheduledAmountChange
from moneylab.domain.profile import Access, AccountKind, Asset, AssetKind
from moneylab.domain.values import Revision
from moneylab.economics import EconomicPath, EconomicPathError
from moneylab.investment.exposures import CostKind, ReturnConvention, ReturnTreatment, SeriesExposure
from moneylab.investment.inputs import ResolvedInvestmentInputs
from moneylab.investment.models import (
    AccountInvestmentOverride, AccountInvestmentPlan, Investment, InvestmentMode, InvestmentOverrides,
)
from moneylab.investment.policy import (
    ContributionKind, ContributionPolicy, InvestmentPolicy, RebalanceKind, RebalancePolicy, WithdrawalKind,
    WithdrawalPolicy,
)
from moneylab.investment.portfolio import PortfolioGroup
from moneylab.investment.resolve import resolve_investments
from moneylab.projection import (
    PORTFOLIO_METHODOLOGY, PositionExposure, ProjectionRangeError, ProjectionReadinessError, ReconciliationError,
    project_economic_path, project_monthly, project_portfolio, summarize_projected_portfolio,
)
from moneylab.projection.accounting import reconcile
from moneylab.projection.investment_settlement import reconcile_investments
from moneylab.projection.results import EffectKind, PositionKind, ProjectionStatus

from test_economic_paths import MARKET, PRICES, PROPERTY, explicit_path, static
from test_investment_domain import BONDS, BOND_ID, EQUITY_ID, USD, constant, direct, holdings, modeled_account, plan_for, weights
from test_monthly_projection import FEB, JAN, SOLE, account, activity, amounts, debt, payment, profile, snapshot, usd, value


def brokerage(equity, bonds, *, total=None, access=Access.UNRESTRICTED):
    return replace(account("brokerage", D(equity) + D(bonds) if total is None else total, access=access),
                   kind=AccountKind.BROKERAGE, holdings=holdings(equity, bonds))


def model(equity=None, bonds=None, *, fund=None):
    return (
        Investment("stocks", "Stocks", treatment=equity or constant(exposure=EQUITY_ID), annual_fund_expense=fund),
        Investment("bonds", "Bonds", treatment=bonds or constant(exposure=BOND_ID)),
        Investment("custom", "Unclassified", treatment=constant()),
    )


def policy(*, contribution=None, withdrawal=None, target=None, rebalance=RebalancePolicy()):
    return InvestmentPolicy(Revision("policy", "1"), target=target, contribution=contribution,
                            withdrawal=withdrawal, rebalance=rebalance)


def transfer(amount, *, key="transfer", source="cash", destination="brokerage", start=JAN, end=None):
    return activity(key, ActivityKind.TRANSFER, amount, source=source, destination=destination, start=start, end=end)


def expense(amount, *, key="expense", source="brokerage", start=JAN):
    return activity(key, ActivityKind.EXTERNAL_EXPENSE, amount, source=source, start=start)


def income(amount, *, destination="brokerage", start=JAN):
    return activity("income", ActivityKind.EXTERNAL_INCOME, amount, destination=destination, start=start)


def inputs(financial, *, path=None, holdings_model=None, investment_policy=None, advisory=None, local=None, residual=False):
    plan = plan_for(modeled_account(policy=investment_policy, fee=advisory, residual=residual),
                    investments=holdings_model)
    return resolve_investments(financial, plan, path=path, local=local)


def two_returns(equity, bonds):
    return explicit_path((MARKET, equity), (BONDS, bonds))


def path_models():
    return model(direct(), direct(BOND_ID, BONDS.id))


def sleeve_values(result, index=-1):
    observation = result.opening if not result.months else result.months[index].closing
    return {item.sleeve_id: item.value for item in observation.accounts[0].sleeves}


class PortfolioReferenceTests(unittest.TestCase):
    def test_one_month_uses_actual_sleeve_values(self):
        financial = snapshot(profile(brokerage(60000, 40000)), rates={})
        path = two_returns([".10"], ["-.05"])
        result = project_portfolio(financial, inputs(financial, path=path, holdings_model=path_models()), path=path)
        self.assertEqual(sleeve_values(result), {"equity": 66000, "bond": 38000})
        self.assertEqual(amounts(result.projection.months[0].closing), {"brokerage": 104000})
        month = result.months[0]
        self.assertEqual(month.effects[0].amounts.investment_gain, 4000)
        self.assertEqual({item.sleeve_id: item.amounts.investment_gain for item in month.effects[0].sleeves},
                         {"equity": 6000, "bond": -2000})
        self.assertEqual(month.reconciliation.max_absolute_sleeve_residual, 0)
        self.assertEqual(month.reconciliation.max_absolute_account_residual, 0)
        self.assertEqual(result.projection.months[0].reconciliation.net_worth_residual, 0)

    def test_natural_drift_changes_second_month_return(self):
        financial = snapshot(profile(brokerage(60000, 40000)), rates={}, months=2)
        path = two_returns([".2", "-.1"], ["-.05", ".05"])
        target_only = policy(target=weights(equity=".6", bond=".4"))
        resolved = inputs(financial, path=path, holdings_model=path_models(), investment_policy=target_only)
        result = project_portfolio(financial, resolved, path=path)
        self.assertEqual(sleeve_values(result, 0), {"equity": 72000, "bond": 38000})
        self.assertEqual(sleeve_values(result), {"equity": 64800, "bond": 39900})
        self.assertEqual([item.closing.net_worth for item in result.projection.months], [110000, 104700])
        self.assertAlmostEqual(result.months[0].closing.accounts[0].current_weights()["equity"], D(".654545454545"))

    def test_target_contribution_starts_earning_the_following_month(self):
        path = two_returns([".1", ".1"], ["0", "0"])
        contribution = activity("save", ActivityKind.CONTRIBUTION, 100, source="cash", destination="brokerage", end=FEB)
        financial = snapshot(profile(brokerage(600, 400), account("cash", 100)), rates={"cash": "0"},
                             activities=[contribution], months=2)
        target = policy(contribution=ContributionPolicy(ContributionKind.TARGET), target=weights(equity=".6", bond=".4"))
        result = project_portfolio(financial, inputs(financial, path=path, holdings_model=path_models(),
                                                     investment_policy=target), path=path)
        self.assertEqual(sleeve_values(result, 0), {"equity": 720, "bond": 440})
        self.assertEqual(sleeve_values(result), {"equity": 792, "bond": 440})
        self.assertEqual(result.projection.months[0].reconciliation.economic_change, 60)
        self.assertEqual(result.months[0].effects[0].amounts.internal_credits, 100)

    def test_current_and_custom_contributions(self):
        financial = snapshot(profile(brokerage(600, 400)), rates={}, activities=[income(106)])
        path = two_returns([".10"], ["0"])
        for rule, expected in (
            (ContributionPolicy(ContributionKind.CURRENT), {"equity": 726, "bond": 440}),
            (ContributionPolicy(ContributionKind.CUSTOM, custom=weights(equity=".25", bond=".75")),
             {"equity": D("686.50"), "bond": D("479.50")}),
        ):
            with self.subTest(kind=rule.kind):
                resolved = inputs(financial, path=path, holdings_model=path_models(),
                                  investment_policy=policy(contribution=rule))
                result = project_portfolio(financial, resolved, path=path)
                self.assertEqual(sleeve_values(result), expected)
                self.assertEqual(result.months[0].effects[0].amounts.external_credits, 106)

    def test_zero_opening_and_total_loss_can_receive_new_contributions(self):
        fallback = weights(equity=".25", bond=".75")
        rule = policy(contribution=ContributionPolicy(ContributionKind.CURRENT, zero_balance_fallback=fallback))
        for start in ((0, 0), (700, 300)):
            with self.subTest(start=start):
                financial = snapshot(profile(brokerage(*start)), rates={}, months=2, activities=[income(100, start=FEB)])
                path = two_returns(["-1", "0"], ["-1", "0"])
                resolved = inputs(financial, path=path, holdings_model=path_models(), investment_policy=rule,
                                  advisory=D(".02"))
                result = project_portfolio(financial, resolved, path=path)
                self.assertEqual(sleeve_values(result, 0), {"equity": 0, "bond": 0})
                self.assertIsNone(result.months[0].closing.accounts[0].current_weights())
                self.assertEqual(result.months[0].effects[0].amounts.advisory_fee, 0)
                self.assertEqual(sleeve_values(result), {"equity": 25, "bond": 75})

    def test_zero_reached_after_monthly_debits_requires_fallback_for_internal_credit(self):
        record = profile(brokerage(60, 40), account("cash", 100))
        financial = snapshot(record, rates={"cash": "0"}, activities=[expense(100), transfer(20)])
        rule = policy(contribution=ContributionPolicy(ContributionKind.CURRENT), withdrawal=WithdrawalPolicy(
            WithdrawalKind.PROPORTIONAL,
        ))
        result = project_portfolio(financial, inputs(financial, investment_policy=rule))
        self.assertEqual(result.projection.termination.issues[0].code, "missing_current_allocation_fallback")
        self.assertEqual(result.projection.completed_months, 0)
        self.assertEqual(sleeve_values(result), {"equity": 60, "bond": 40})
        amended = replace(rule, contribution=ContributionPolicy(ContributionKind.CURRENT,
                                                                zero_balance_fallback=weights(equity="0", bond="1")))
        result = project_portfolio(financial, inputs(financial, investment_policy=amended))
        self.assertEqual(sleeve_values(result), {"equity": 0, "bond": 20})

    def test_proportional_liquidation_and_household_postings(self):
        records = profile(brokerage(700, 300), account("cash", 0))
        rule = policy(withdrawal=WithdrawalPolicy(WithdrawalKind.PROPORTIONAL))
        for debit, household in ((transfer(200, source="brokerage", destination="cash"), 1000), (expense(200), 800)):
            financial = snapshot(records, rates={"cash": "0"}, activities=[debit])
            result = project_portfolio(financial, inputs(financial, investment_policy=rule))
            self.assertEqual(sleeve_values(result), {"equity": 560, "bond": 240})
            self.assertEqual(result.projection.months[0].closing.net_worth, household)
            self.assertEqual(result.months[0].effects[0].amounts.debits, 200)

    def test_custom_liquidation_combines_debits_and_reports_required_sleeves(self):
        rule = policy(withdrawal=WithdrawalPolicy(WithdrawalKind.CUSTOM, custom=weights(equity=".25", bond=".75")))
        records = profile(brokerage(700, 300))
        financial = snapshot(records, rates={}, activities=[expense(200)])
        result = project_portfolio(financial, inputs(financial, investment_policy=rule))
        self.assertEqual(sleeve_values(result), {"equity": 650, "bond": 150})
        financial = snapshot(records, rates={}, activities=[expense(250, key="b"), expense(200, key="a")])
        stopped = project_portfolio(financial, inputs(financial, investment_policy=rule)).projection.termination
        self.assertEqual(stopped.shortfalls, ())
        self.assertEqual(stopped.issues[0].code, "insufficient_sleeve_funding")
        self.assertEqual(stopped.issues[0].amount, D("37.5"))
        self.assertIn("bond", stopped.issues[0].message)

    def test_monthly_effective_fee_matches_annual_retention(self):
        financial = snapshot(profile(brokerage(100000, 0)), rates={}, months=12)
        resolved = inputs(financial, holdings_model=model(constant(".07", EQUITY_ID), fund=D(".001")))
        result = project_portfolio(financial, resolved)
        self.assertAlmostEqual(sleeve_values(result)["equity"], D("106893"), delta=D(".00000007"))
        self.assertGreater(sum(month.effects[0].amounts.fund_expense for month in result.months), 100)
        self.assertTrue(all(month.effects[0].amounts.advisory_fee == 0 for month in result.months))

    def test_fund_then_advisory_fee_reductions_and_aggregate_advisory(self):
        aggregate = AccountInvestmentPlan("cash", InvestmentMode.AGGREGATE, aggregate_return=constant(),
                                          annual_advisory_fee=D(".12"))
        records = profile(brokerage(100, 100), account("cash", 100))
        financial = snapshot(records, rates={"cash": "0"})
        path = two_returns([".1"], ["0"])
        plan = plan_for(modeled_account(fee=D(".24")), aggregate,
                        investments=model(direct(), direct(BOND_ID, BONDS.id), fund=D(".12")))
        result = project_portfolio(financial, resolve_investments(financial, plan, path=path), path=path)
        # Independently compute fees from annual retention and the $110 post-return equity value.
        grid = D(".00000001")
        fund = (110 * (1 - D(".88") ** (D(1) / 12))).quantize(grid)
        remaining = 210 - fund
        advisory = (remaining * (1 - D(".76") ** (D(1) / 12))).quantize(grid)
        aggregate_fee = (100 * (1 - D(".88") ** (D(1) / 12))).quantize(grid)
        equity_advisory = (advisory * (110 - fund) / remaining).quantize(grid)
        self.assertEqual(sleeve_values(result),
                         {"equity": 110 - fund - equity_advisory, "bond": 100 - (advisory - equity_advisory)})
        effects = result.projection.months[0].effects
        self.assertEqual([effect.amount for effect in effects if effect.kind is EffectKind.FUND_EXPENSE], [fund])
        self.assertEqual([effect.amount for effect in effects if effect.kind is EffectKind.ADVISORY_FEE],
                         [advisory, aggregate_fee])
        self.assertEqual(result.projection.months[0].reconciliation.economic_change,
                         10 - fund - advisory - aggregate_fee)

    def test_embedded_and_zero_costs_are_not_separately_deducted(self):
        financial = snapshot(profile(brokerage(100, 0)), rates={})
        path = two_returns([".10"], ["0"])
        embedded = ReturnConvention("USD", (CostKind.FUND_EXPENSE,))
        for separate in (None, D(0)):
            resolved = inputs(financial, path=path, holdings_model=model(direct(convention=embedded), fund=separate),
                              advisory=D(0))
            result = project_portfolio(financial, resolved, path=path)
            self.assertEqual(sleeve_values(result)["equity"], 110)
            self.assertEqual([item.kind for item in result.projection.months[0].effects], [EffectKind.ACCOUNT_RETURN])
        with self.assertRaisesRegex(ValueError, "double count"):
            inputs(financial, path=path, holdings_model=model(direct(convention=embedded), fund=D(".01")))

    def test_mixed_assets_debt_growth_contribution_and_liquidation(self):
        home = Asset("home", "Home", AssetKind.REAL_ESTATE, SOLE, value(1000))
        records = profile(brokerage(700, 300), account("cash", 500), account("aggregate", 200),
                          assets=[home], liabilities=[debt(1000, ".12")])
        save = activity("save", ActivityKind.CONTRIBUTION, 80, source="cash", destination="brokerage")
        financial = snapshot(records, rates={"cash": "0"}, activities=[
            income(400, destination="cash"), expense(100), expense(20, source="cash", key="cash-bill"), save, payment(110),
        ], methodology=PORTFOLIO_METHODOLOGY)
        path = explicit_path((MARKET, [".10"]), (BONDS, [".05"]), (PROPERTY, [".02"]))
        rules = policy(contribution=ContributionPolicy(ContributionKind.TARGET), target=weights(equity=".75", bond=".25"),
                       withdrawal=WithdrawalPolicy(WithdrawalKind.CUSTOM, custom=weights(equity=".7", bond=".3")))
        plan = plan_for(modeled_account(policy=rules),
                        AccountInvestmentPlan("aggregate", InvestmentMode.AGGREGATE,
                                              aggregate_return=direct(BOND_ID, BONDS.id)),
                        investments=model(direct()))
        result = project_portfolio(financial, resolve_investments(financial, plan, path=path), path=path,
                                   exposures=[PositionExposure("home", series_id=PROPERTY.id)])
        self.assertEqual(sleeve_values(result), {"equity": 760, "bond": 290})
        self.assertEqual(result.projection.opening.net_worth, 1700)
        month = result.projection.months[0]
        self.assertEqual(amounts(month.closing), {"cash": 690, "brokerage": 1050, "aggregate": 210, "home": 1020, "loan": 900})
        self.assertEqual(month.closing.net_worth, 2070)
        self.assertEqual(month.reconciliation.economic_change, 370)
        self.assertEqual(month.reconciliation.net_worth_residual, 0)


class PortfolioSettlementTests(unittest.TestCase):
    def test_failed_second_month_commits_no_tentative_investment_economics(self):
        records = profile(brokerage(600, 400), account("cash", 100))
        flows = [income(20), transfer(30, end=FEB), expense(100, source="cash", start=FEB)]
        financial = snapshot(records, rates={"cash": "0"}, months=2, activities=flows)
        path = two_returns([".1", ".2"], ["-.05", ".05"])
        rule = policy(contribution=ContributionPolicy(ContributionKind.TARGET), target=weights(equity=".6", bond=".4"))
        resolved = inputs(financial, path=path, holdings_model=path_models(), investment_policy=rule, advisory=D(".12"))
        result = project_portfolio(financial, resolved, path=path)
        self.assertEqual(result.projection.status, ProjectionStatus.STOPPED)
        self.assertEqual(result.projection.completed_months, 1)
        self.assertEqual(len(result.months), 1)
        self.assertEqual(result.projection.termination.period.start_on, FEB)
        self.assertEqual(result.projection.termination.shortfalls[0].unfunded, 30)
        self.assertGreater(result.months[0].effects[0].amounts.advisory_fee, 0)
        self.assertEqual(sum(sleeve_values(result).values()), amounts(result.projection.months[-1].closing)["brokerage"])
        reference = snapshot(records, rates={"cash": "0"}, activities=flows)
        first_path = path.subpath(JAN, FEB)
        first = project_portfolio(reference, inputs(reference, path=first_path, holdings_model=path_models(),
                                                     investment_policy=rule, advisory=D(".12")), path=first_path)
        self.assertEqual(result.months, first.months)
        self.assertEqual(result.projection.months, first.projection.months)

    def test_debt_stop_discards_growth_income_and_fees_before_liquidation(self):
        records = profile(brokerage(60, 40), liabilities=[debt(1200, ".10")])
        financial = snapshot(records, rates={}, activities=[income(10)])
        target = policy(contribution=ContributionPolicy(ContributionKind.TARGET), target=weights(equity=".6", bond=".4"))
        resolved = inputs(financial, holdings_model=model(constant(".12"), fund=D(".1")),
                          investment_policy=target, advisory=D(".12"))
        result = project_portfolio(financial, resolved)
        self.assertEqual(result.projection.termination.issues[0].code, "missing_debt_payment")
        self.assertEqual(result.months, ())
        self.assertEqual(result.projection.months, ())
        self.assertEqual(sleeve_values(result), {"equity": 60, "bond": 40})

    def test_same_month_internal_receipts_cannot_fund_multiple_debits(self):
        records = profile(brokerage(70, 30), account("cash", 200))
        credits = [transfer(100)]
        debits = [expense(70, key="b"), expense(60, key="a")]
        rule = policy(contribution=ContributionPolicy(ContributionKind.CURRENT),
                      withdrawal=WithdrawalPolicy(WithdrawalKind.PROPORTIONAL))
        for flows in (credits + debits, list(reversed(credits + debits))):
            financial = snapshot(records, rates={"cash": "0"}, activities=flows)
            result = project_portfolio(financial, inputs(financial, investment_policy=rule))
            shortage = result.projection.termination.shortfalls[0]
            self.assertEqual((shortage.available, shortage.required, shortage.unfunded), (100, 130, 30))
            self.assertEqual([item.activity_id for item in shortage.debits], ["a", "b"])
        financial = snapshot(records, rates={"cash": "0"}, activities=credits + debits + [income(50)])
        result = project_portfolio(financial, inputs(financial, investment_policy=rule))
        self.assertEqual(sleeve_values(result), {"equity": 84, "bond": 36})
        account_flows = result.months[0].effects[0].amounts
        self.assertEqual((account_flows.external_credits, account_flows.debits, account_flows.internal_credits),
                         (50, 130, 100))

    def test_debt_payment_can_be_funded_by_explicit_liquidation(self):
        records = profile(brokerage(70, 30), liabilities=[debt(100, ".12")])
        debit = activity("loan-payment", ActivityKind.DEBT_PAYMENT, 21, source="brokerage", liability="loan")
        financial = snapshot(records, rates={}, activities=[debit])
        rule = policy(withdrawal=WithdrawalPolicy(WithdrawalKind.PROPORTIONAL))
        result = project_portfolio(financial, inputs(financial, investment_policy=rule))
        self.assertEqual(sleeve_values(result), {"equity": D("55.3"), "bond": D("23.7")})
        self.assertEqual(result.months[0].effects[0].amounts.debits, 21)
        self.assertEqual(amounts(result.projection.months[0].closing)["loan"], 80)
        self.assertEqual(result.projection.months[0].reconciliation.economic_change, -1)

    def test_external_income_is_allocated_before_custom_liquidation(self):
        records = profile(brokerage(100, 0))
        rule = policy(contribution=ContributionPolicy(ContributionKind.CUSTOM, custom=weights(equity=0, bond=1)),
                      withdrawal=WithdrawalPolicy(WithdrawalKind.CUSTOM, custom=weights(equity=0, bond=1)))
        financial = snapshot(records, rates={}, activities=[expense(40), income(50)])
        result = project_portfolio(financial, inputs(financial, investment_policy=rule))
        self.assertEqual(sleeve_values(result), {"equity": 100, "bond": 10})
        flows = {item.sleeve_id: item.amounts for item in result.months[0].effects[0].sleeves}
        self.assertEqual((flows["bond"].external_credits, flows["bond"].debits), (50, 40))

    def test_access_missing_policies_and_aggregate_funding_remain_distinct(self):
        valid = policy(withdrawal=WithdrawalPolicy(WithdrawalKind.PROPORTIONAL))
        cases = [
            (brokerage(70, 30, access=Access.CONDITIONAL), [expense(10)], valid, "restricted_funding"),
            (brokerage(70, 30), [expense(10)], None, "missing_withdrawal_policy"),
            (brokerage(70, 30), [income(10)], policy(target=weights(equity=".7", bond=".3")),
             "missing_contribution_policy"),
            (brokerage(70, 30, total=110), [], None, "unclassified_opening"),
        ]
        for record, flows, rule, code in cases:
            with self.subTest(code=code):
                financial = snapshot(profile(record), rates={}, activities=flows)
                with self.assertRaises(ProjectionReadinessError) as raised:
                    project_portfolio(financial, inputs(financial, investment_policy=rule))
                self.assertIn(code, [issue.code for issue in raised.exception.issues])
        records = profile(brokerage(70, 30))
        financial = snapshot(records, rates={"brokerage": "0"}, activities=[expense(10)])
        aggregate = AccountInvestmentPlan("brokerage", InvestmentMode.AGGREGATE, aggregate_return=constant())
        with self.assertRaisesRegex(ProjectionReadinessError, "fully disclosed cash"):
            project_portfolio(financial, resolve_investments(financial, plan_for(aggregate)))
        with self.assertRaisesRegex(ProjectionReadinessError, "fully disclosed cash"):
            project_monthly(financial)
        path = two_returns(["0"], ["0"])
        with self.assertRaisesRegex(ProjectionReadinessError, "fully disclosed cash"):
            project_economic_path(financial, path, [static("brokerage")])

    def test_zero_scheduled_activity_and_supported_scheduled_changes(self):
        records = profile(brokerage(70, 30))
        financial = snapshot(records, rates={}, activities=[income(0)])
        self.assertEqual(project_portfolio(financial, inputs(financial)).projection.completed_months, 1)
        change = ScheduledAmountChange("raise", "income", FEB, usd(25))
        financial = snapshot(records, rates={}, activities=[income(0)], changes=[change], months=2)
        with self.assertRaisesRegex(ProjectionReadinessError, "credits require"):
            project_portfolio(financial, inputs(financial))

    def test_new_policies_are_accepted_without_inventing_flows(self):
        financial = snapshot(profile(brokerage(70, 30)), rates={})
        target = weights(equity=".7", bond=".3")
        cases = [
            (policy(target=target, contribution=ContributionPolicy(ContributionKind.REBALANCE_DIRECTED)), 0),
            (policy(target=target, withdrawal=WithdrawalPolicy(WithdrawalKind.REBALANCE_DIRECTED)), 0),
            (policy(target=target, rebalance=RebalancePolicy(RebalanceKind.CALENDAR, calendar_months=(1,))), 1),
        ]
        cash_first = policy(withdrawal=WithdrawalPolicy(WithdrawalKind.CASH_FIRST, cash_sleeve_id="bond",
                                                       secondary=WithdrawalPolicy(WithdrawalKind.PROPORTIONAL)))
        for rule, evaluations in cases + [(cash_first, 0)]:
            resolved = inputs(financial, investment_policy=rule, holdings_model=model(bonds=constant(exposure="cash")))
            result = project_portfolio(financial, resolved)
            self.assertEqual(result.projection.months[0].effects, ())
            self.assertEqual(sleeve_values(result), {"equity": 70, "bond": 30})
            self.assertEqual(len(result.months[0].rebalances), evaluations)
            self.assertTrue(all(item.one_way_traded_value == 0 for item in result.months[0].rebalances))

    def test_independent_reconciliation_rejects_offsetting_sleeve_errors_and_bad_postings(self):
        financial = snapshot(profile(brokerage(70, 30)), rates={})
        result = project_portfolio(financial, inputs(financial))
        month = result.months[0]
        ledger = result.projection.months[0].effects
        financial_close = {"brokerage": D(100)}
        account_sleeves = month.closing.accounts[0]
        bond, equity = account_sleeves.sleeves
        tampered = replace(month.closing, accounts=(replace(account_sleeves, sleeves=(
            replace(bond, value=bond.value + 1), replace(equity, value=equity.value - 1),
        )),))
        with self.assertRaisesRegex(ReconciliationError, "sleeve balance"):
            reconcile_investments(result.opening, tampered, month.effects, financial_close, ledger)
        with self.assertRaisesRegex(ReconciliationError, "financial account"):
            reconcile_investments(result.opening, month.closing, month.effects, {"brokerage": D(101)}, ledger)
        account_effect = month.effects[0]
        bogus = replace(account_effect, amounts=replace(account_effect.amounts, fund_expense=D(1)))
        with self.assertRaisesRegex(ReconciliationError, "account postings"):
            reconcile_investments(result.opening, month.closing, (bogus,), financial_close, ledger)
        reconcile(financial_close, financial_close, {"brokerage": PositionKind.ACCOUNT}, ledger)


class PortfolioBoundaryTests(unittest.TestCase):
    def test_fractional_tie_and_tiny_fees_are_exact_and_context_independent(self):
        financial = snapshot(profile(brokerage(".00000001", ".00000001")), rates={}, activities=[income(".00000001")])
        current = policy(contribution=ContributionPolicy(ContributionKind.CURRENT))
        resolved = inputs(financial, investment_policy=current, holdings_model=model(fund=D(".00000001")),
                          advisory=D(".00000001"))
        expected = project_portfolio(financial, resolved)
        with localcontext(prec=4):
            result = project_portfolio(financial, resolved)
        self.assertEqual(sleeve_values(result), {"equity": D(".00000001"), "bond": D(".00000002")})
        self.assertEqual(result.to_json(), expected.to_json())
        self.assertEqual(result.months[0].effects[0].amounts.fund_expense, 0)
        self.assertEqual(result.months[0].effects[0].amounts.advisory_fee, 0)

    def test_multiple_tiny_credits_are_apportioned_once_per_group(self):
        records = profile(brokerage(0, 0), account("cash", 1))
        rule = policy(contribution=ContributionPolicy(ContributionKind.TARGET), target=weights(equity=".5", bond=".5"))
        credits = [transfer(".00000001", key="first"), transfer(".00000001", key="second")]
        financial = snapshot(records, rates={"cash": "0"}, activities=credits)
        result = project_portfolio(financial, inputs(financial, investment_policy=rule))
        self.assertEqual(sleeve_values(result), {"bond": D(".00000001"), "equity": D(".00000001")})
        self.assertEqual(result.projection.months[0].closing.net_worth, 1)

    def test_explicit_residual_can_evolve_and_stays_unclassified_in_group(self):
        financial = snapshot(profile(brokerage(60, 30, total=100)), rates={})
        path = two_returns([".1"], ["0"])
        holdings_model = path_models()
        modeled = (*holdings_model[:2], replace(holdings_model[2], treatment=direct()))
        resolved = inputs(financial, path=path, holdings_model=modeled, residual=True)
        result = project_portfolio(financial, resolved, path=path)
        self.assertEqual(sleeve_values(result), {"equity": 66, "bond": 30, "remainder": 11})
        group = PortfolioGroup(Revision("residual-group", "1"), "Brokerage", ("brokerage",))
        summary = summarize_projected_portfolio(group, result, financial, resolved)
        self.assertEqual((summary.total, summary.unclassified_value), (107, 11))

    def test_runtime_weights_and_values_can_exceed_opening_domain_precision_and_range(self):
        financial = snapshot(profile(brokerage("100000000000000", 3)), rates={}, activities=[income(100)])
        path = two_returns(["100000000000000"], ["0"])
        current = policy(contribution=ContributionPolicy(ContributionKind.CURRENT))
        result = project_portfolio(financial, inputs(financial, path=path, holdings_model=path_models(),
                                                     investment_policy=current), path=path)
        with localcontext(prec=60):
            self.assertEqual(sleeve_values(result),
                             {"equity": D("100000000000000") * D("100000000000001") + 100, "bond": 3})
        weights_now = result.months[0].closing.accounts[0].current_weights()
        self.assertGreater(weights_now["bond"], 0)
        self.assertLess(weights_now["bond"], D("1e-20"))

    def test_large_advisory_deduction_and_complete_liquidation_preserve_the_grid(self):
        financial = snapshot(profile(brokerage("999999999999999980", 10)), rates={})
        result = project_portfolio(financial, inputs(financial, advisory=D(".99999999")))
        with localcontext(prec=60):
            expected = (D("999999999999999990") * D(".00000001") ** (D(1) / 12)).quantize(D(".00000001"))
            self.assertEqual(sum(sleeve_values(result).values()), expected)
        cash_out = policy(withdrawal=WithdrawalPolicy(WithdrawalKind.PROPORTIONAL))
        financial = snapshot(profile(brokerage(".00000002", ".00000001")), rates={}, activities=[expense(".00000003")])
        result = project_portfolio(financial, inputs(financial, investment_policy=cash_out))
        self.assertEqual(sleeve_values(result), {"equity": 0, "bond": 0})

    def test_extreme_return_range_error_is_not_a_funding_stop(self):
        financial = snapshot(profile(brokerage(100, 0)), rates={}, months=2)
        path = two_returns(["100000000000000000", "100000000000000000"], ["0", "0"])
        resolved = inputs(financial, path=path, holdings_model=path_models())
        with self.assertRaisesRegex(ProjectionRangeError, "2030-02-01.*investment gain"):
            project_portfolio(financial, resolved, path=path)
        with self.assertRaisesRegex(EconomicPathError, "at least|greater|cannot"):
            two_returns(["-1.01"], ["0"])

    def test_exact_input_binding_and_unambiguous_outside_growth(self):
        records = profile(brokerage(70, 30), account("cash", 10))
        financial = snapshot(records, rates={})
        path = two_returns(["0"], ["0"])
        resolved = inputs(financial, path=path)
        with self.assertRaisesRegex(ValueError, "recorded economic path"):
            project_portfolio(financial, resolved)
        with self.assertRaisesRegex(ValueError, "recorded financial snapshot"):
            project_portfolio(snapshot(records, rates={"cash": ".1"}), resolved, path=path)
        for exposures, message in (
            ([], "missing growth exposures"),
            ([static("brokerage"), static("cash")], "conflicting financial growth"),
            ([static("cash"), static("cash")], "duplicate"),
        ):
            with self.assertRaisesRegex(EconomicPathError, message):
                project_portfolio(financial, resolved, path=path, exposures=exposures)
        financial = snapshot(records, rates={"cash": "0"})
        with self.assertRaisesRegex(EconomicPathError, "duplicate or conflicting"):
            project_portfolio(financial, inputs(financial), exposures=[static("cash")])
        growth = snapshot(records, rates={"brokerage": ".01", "cash": "0"})
        with self.assertRaisesRegex(ValueError, "conflict with aggregate"):
            inputs(growth)
        bad = replace(resolved, accounts=(replace(
            resolved.accounts[0], sleeves=tuple(replace(item, amount=100 - item.amount)
                                               for item in resolved.accounts[0].sleeves),
        ),))
        # A changed composition has a valid total and a new hash but still cannot execute as reported.
        with self.assertRaisesRegex(ValueError, "reported holdings"):
            project_portfolio(snapshot(records, rates={}), bad, path=path, exposures=[static("cash")])

    def test_common_path_composite_exposure_grouping_and_input_replay(self):
        records = profile(brokerage(600, 400), account("cash", 50))
        financial = snapshot(records, rates={"cash": "0"})
        path = explicit_path((MARKET, [".1"]), (BONDS, ["-.05"]), (PRICES, [".02"]))
        holdings_model = model(ReturnTreatment(USD, (SeriesExposure(EQUITY_ID, MARKET.id, D(".6")),
                                                    SeriesExposure(BOND_ID, BONDS.id, D(".4")))),
                               direct(BOND_ID, BONDS.id))
        factual = inputs(financial, path=path, holdings_model=holdings_model)
        alternative = inputs(financial, path=path, holdings_model=holdings_model, local=InvestmentOverrides(accounts=[
            AccountInvestmentOverride("brokerage", allocation=weights(equity=".75", bond=".25")),
        ]))
        old = financial.to_json(), factual.to_json(), alternative.to_json(), path.to_json()
        first = project_portfolio(financial, factual, path=path)
        second = project_portfolio(financial, alternative, path=path)
        self.assertEqual(sleeve_values(first), {"equity": 624, "bond": 380})
        self.assertEqual(sleeve_values(second), {"equity": 780, "bond": D("237.5")})
        self.assertNotEqual(first.execution_content_id, second.execution_content_id)
        self.assertEqual(first.execution.path_content_id, second.execution.path_content_id)
        self.assertEqual(old, (financial.to_json(), factual.to_json(), alternative.to_json(), path.to_json()))
        replay = project_portfolio(ResolvedAnalysis.from_json(old[0]), ResolvedInvestmentInputs.from_json(old[1]),
                                   path=EconomicPath.from_json(old[3]))
        self.assertEqual(first.to_json(), replay.to_json())
        self.assertEqual(first.execution_content_id, replay.execution_content_id)
        self.assertEqual(json.loads(first.to_json())["execution"]["result_schema_version"], 2)
        with self.assertRaises(FrozenInstanceError):
            first.opening.accounts[0].sleeves[0].value = 0

        combined = PortfolioGroup(Revision("combined", "1"), "Combined", ("cash", "brokerage"))
        separate = PortfolioGroup(Revision("separate", "1"), "Investments", ("brokerage",))
        views = [summarize_projected_portfolio(group, first, financial, factual) for group in (combined, separate)]
        self.assertEqual([(item.total, item.unclassified_value) for item in views], [(1054, 50), (1004, 0)])
        self.assertEqual({item.exposure_id: item.amount for item in views[0].exposures},
                         {EQUITY_ID: D("374.4"), BOND_ID: D("629.6")})
        opening_group = summarize_projected_portfolio(combined, second, financial, alternative, completed_month=0)
        self.assertEqual(opening_group.total, 1050)
        self.assertEqual(opening_group.hypothetical_accounts, ("brokerage",))
        self.assertEqual(len(first.projection.months[0].closing.positions), 2)

    def test_execution_identity_changes_with_policies_fees_paths_and_other_treatments(self):
        financial = snapshot(profile(brokerage(70, 30), account("cash", 10)), rates={})
        path = two_returns(["0"], ["0"])
        base = project_portfolio(financial, inputs(financial, path=path), path=path, exposures=[static("cash")])
        variants = [
            project_portfolio(financial, inputs(financial, path=path, advisory=D(".01")), path=path,
                              exposures=[static("cash")]),
            project_portfolio(financial, inputs(financial, path=path, investment_policy=policy(
                withdrawal=WithdrawalPolicy(WithdrawalKind.PROPORTIONAL),
            )), path=path, exposures=[static("cash")]),
            project_portfolio(financial, inputs(financial, path=path), path=path,
                              exposures=[PositionExposure("cash", annual_effective_rate=D(".01"))]),
        ]
        other_path = two_returns([".01"], ["0"])
        variants.append(project_portfolio(financial, inputs(financial, path=other_path), path=other_path,
                                          exposures=[static("cash")]))
        self.assertEqual(len({base.execution_content_id, *(item.execution_content_id for item in variants)}), 5)

    def test_real_dollar_reporting_and_framework_independence(self):
        financial = snapshot(profile(brokerage(70, 30)), rates={}, real=True)
        path = explicit_path((MARKET, ["0"]), (PRICES, [".25"]))
        result = project_portfolio(financial, inputs(financial, path=path), path=path)
        self.assertEqual(result.projection.months[0].closing.real_net_worth, 80)
        with self.assertRaisesRegex(ProjectionReadinessError, "annual inflation"):
            project_portfolio(financial, inputs(financial))
        no_path = snapshot(financial.profile, rates={}, real=True, inflation="0")
        self.assertEqual(project_portfolio(no_path, inputs(no_path)).projection.months[0].closing.real_net_worth, 100)
        code = """
import sys
sys.path.insert(0, "tests")
from test_portfolio_projection import brokerage, inputs, profile, snapshot, project_portfolio
financial = snapshot(profile(brokerage(70, 30)), rates={})
assert project_portfolio(financial, inputs(financial)).projection.completed_months == 1
assert not any(name.split(".")[0] in {"streamlit", "supabase", "suite"} for name in sys.modules)
"""
        subprocess.run([sys.executable, "-S", "-c", code], cwd=Path(__file__).resolve().parents[1], check=True)
