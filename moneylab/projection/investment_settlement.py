"""Tentative sleeve economics and settlement within a shared financial month."""

from collections import defaultdict
from dataclasses import dataclass, replace
from decimal import Decimal

from moneylab.economics.rates import monthly_effective_rate
from moneylab.investment.exposures import realized_return
from moneylab.investment.models import InvestmentMode
from moneylab.investment.policy import ContributionKind, WithdrawalKind

from .accounting import AMOUNT_LIMIT, MONEY_QUANTUM, ZERO, ProjectionRangeError, ReconciliationError, money_round
from .investment_allocation import apportion_runtime, directed_allocation
from .investment_rebalance import propose_rebalance
from .portfolio_results import (
    AccountInvestmentEffects, AccountSleeves, InvestmentAmounts, InvestmentMonth, InvestmentObservation,
    InvestmentReconciliation, SleeveBalance, SleeveEffects,
)
from .results import EffectKind, ExecutionIssue, FinancialEffect, MonthPeriod, Posting


@dataclass(frozen=True, slots=True)
class _InvestmentAccrual:
    period: MonthPeriod
    accounts: tuple[AccountSleeves, ...]
    accruals: tuple[AccountInvestmentEffects, ...]
    balances: dict[str, Decimal]
    effects: tuple[FinancialEffect, ...]


def _fee_fraction(annual):
    return -monthly_effective_rate(-annual) if annual else ZERO


def _gain(value, rate):
    if not rate.is_finite() or rate < -1:
        raise ProjectionRangeError("investment return must be finite and at least -100%")
    return money_round(value * rate, field="investment gain")


def _fee(value, fraction):
    fee = money_round(value * fraction, field="investment fee")
    if not ZERO <= fee <= value:
        raise ReconciliationError("investment fee exceeds the value available for its deduction")
    return fee


def _values(account):
    return {item.sleeve_id: item.value for item in account.sleeves}


def _with_values(account, values):
    return replace(account, sleeves=tuple(replace(item, value=values[item.sleeve_id]) for item in account.sleeves))


def _total(values):
    return sum(values, start=ZERO)


def _growth_effects(accruals):
    return tuple(
        FinancialEffect(kind, amount, (Posting(account.account_id, amount * sign),))
        for kind, field, sign in (
            (EffectKind.ACCOUNT_RETURN, "investment_gain", 1),
            (EffectKind.FUND_EXPENSE, "fund_expense", -1),
            (EffectKind.ADVISORY_FEE, "advisory_fee", -1),
        )
        for account in accruals if (amount := getattr(account.amounts, field))
    )


def _accrue_sleeves(account, rates, fund_fractions, advisory_fraction):
    gains = {item.sleeve_id: _gain(item.value, rates[item.investment_id]) for item in account.sleeves}
    grown = {
        item.sleeve_id: money_round(item.value + gains[item.sleeve_id], field="post-return sleeve value")
        for item in account.sleeves
    }
    money_round(_total(grown.values()), field="post-return account value")
    fund = {item.sleeve_id: _fee(grown[item.sleeve_id], fund_fractions[item.investment_id])
            for item in account.sleeves}
    after_fund = {key: value - fund[key] for key, value in grown.items()}
    total_after_fund = money_round(_total(after_fund.values()), field="post-fund-expense account value")
    advisory_total = _fee(total_after_fund, advisory_fraction)
    advisory = apportion_runtime(advisory_total, after_fund)
    balances = _with_values(account, {key: after_fund[key] - advisory[key] for key in grown})
    amounts = InvestmentAmounts(
        money_round(_total(gains.values()), field="account investment gain"), _total(fund.values()), advisory_total,
    )
    effects = tuple(SleeveEffects(key, InvestmentAmounts(gains[key], fund[key], advisory[key])) for key in grown)
    return balances, AccountInvestmentEffects(account.account_id, amounts, effects), total_after_fund - advisory_total


def _weights(allocation):
    return {item.sleeve_id: item.weight for item in allocation.weights}


def _credit(account, value, balances):
    if not value:
        return dict.fromkeys(balances, ZERO), None
    policy = account.policy.contribution
    if policy.kind is ContributionKind.REBALANCE_DIRECTED:
        return directed_allocation(value, balances, _weights(account.policy.target), withdrawal=False), None
    if policy.kind is ContributionKind.CURRENT:
        if any(balances.values()):
            return apportion_runtime(value, balances), None
        allocation = policy.zero_balance_fallback
        if allocation is None:
            return None, ExecutionIssue(
                "missing_current_allocation_fallback", "a credit at zero value requires explicit fallback weights",
                account.account_id, value,
            )
    else:
        allocation = account.policy.target if policy.kind is ContributionKind.TARGET else policy.custom
    return apportion_runtime(value, _weights(allocation)), None


def _liquidate(account, rule, debit, available):
    if not debit:
        return dict.fromkeys(available, ZERO), ()
    if rule.kind is WithdrawalKind.CASH_FIRST:
        key = rule.cash_sleeve_id
        cash = min(debit, available[key])
        remaining = {**available, key: available[key] - cash}
        allocation, issues = _liquidate(account, rule.secondary, debit - cash, remaining)
        allocation[key] += cash
        return allocation, issues
    if rule.kind is WithdrawalKind.REBALANCE_DIRECTED:
        return directed_allocation(debit, available, _weights(account.policy.target), withdrawal=True), ()

    weights = _weights(rule.custom) if rule.kind is WithdrawalKind.CUSTOM else available
    allocation = apportion_runtime(debit, weights)
    issues = tuple(
        ExecutionIssue(
            "insufficient_sleeve_funding",
            f"sleeve {key} has {available[key]} available but its liquidation requires {value}",
            account.account_id, value - available[key],
        )
        for key, value in allocation.items() if value > available[key]
    )
    if issues and rule.kind is WithdrawalKind.PROPORTIONAL:
        raise ReconciliationError("proportional liquidation exceeds a funded sleeve")
    return allocation, issues


def _settle_sleeves(account, opening, accrual, amounts):
    balances = _values(opening)
    external, issue = _credit(account, amounts.external_credits, balances)
    if issue is not None:
        return None, (), (issue,)
    available = {key: money_round(value + external[key], field="available sleeve value")
                 for key, value in balances.items()}
    liquidated = dict.fromkeys(available, ZERO)
    if amounts.debits:
        liquidated, issues = _liquidate(account, account.policy.withdrawal, amounts.debits, available)
        if issues:
            return None, (), issues

    remaining = {key: value - liquidated[key] for key, value in available.items()}
    internal, issue = _credit(account, amounts.internal_credits, remaining)
    if issue is not None:
        return None, (), (issue,)
    closing = _with_values(opening, {key: money_round(value + internal[key], field="closing sleeve value")
                                    for key, value in remaining.items()})
    effects = tuple(
        replace(item, amounts=replace(
            item.amounts, external_credits=external[item.sleeve_id], internal_credits=internal[item.sleeve_id],
            debits=liquidated[item.sleeve_id],
        ))
        for item in accrual.sleeves
    )
    return closing, effects, ()


def _account_postings(ledger, accounts):
    totals = {key: InvestmentAmounts() for key in accounts}
    for effect in ledger:
        for posting in effect.postings:
            key, change = posting.position_id, posting.change
            if key not in totals:
                continue
            amounts = totals[key]
            field, value = _investment_posting(effect, change)
            totals[key] = replace(amounts, **{field: getattr(amounts, field) + value})
    return totals


def _investment_posting(effect, change):
    count = 1
    if effect.kind is EffectKind.ACCOUNT_RETURN:
        field, value = "investment_gain", change
    elif effect.kind is EffectKind.FUND_EXPENSE:
        field, value = "fund_expense", -change
    elif effect.kind is EffectKind.ADVISORY_FEE:
        field, value = "advisory_fee", -change
    elif effect.kind is EffectKind.INCOME:
        field, value = "external_credits", change
    elif effect.kind in {EffectKind.TRANSFER, EffectKind.CONTRIBUTION, EffectKind.WITHDRAWAL}:
        count = 2
        field, value = ("debits", -change) if change < ZERO else ("internal_credits", change)
    elif effect.kind in {EffectKind.EXPENSE, EffectKind.INTEREST_PAID, EffectKind.PRINCIPAL_PAID}:
        count = 1 if effect.kind is EffectKind.EXPENSE else 2
        field, value = "debits", -change
    else:
        raise ReconciliationError("unexpected financial effect kind on an investment account")
    if effect.amount != value or len(effect.postings) != count or (field != "investment_gain" and value < ZERO):
        raise ReconciliationError("investment effect disagrees with its financial posting")
    return field, value


def _reconcile_trades(rebalance, sleeves):
    if rebalance is None:
        return {}
    recorded = {row.sleeve_id: row for row in rebalance.sleeves}
    if recorded.keys() != sleeves.keys() or len(recorded) != len(rebalance.sleeves):
        raise ReconciliationError(f"{rebalance.account_id}: rebalancing sleeve catalogs differ")
    for row in recorded.values():
        values = (row.before, row.target, row.trade, row.after)
        if (any(not isinstance(amount, Decimal) or not amount.is_finite()
                or amount.copy_abs() >= AMOUNT_LIMIT or amount % MONEY_QUANTUM for amount in values)
                or min(row.before, row.target, row.after) < ZERO
                or row.before + row.trade != row.after or row.target != row.after):
            raise ReconciliationError(f"{rebalance.account_id}/{row.sleeve_id}: invalid rebalancing trade")
    purchases = _total(row.trade for row in recorded.values() if row.trade > ZERO)
    sales = -_total(row.trade for row in recorded.values() if row.trade < ZERO)
    if purchases != sales or (rebalance.purchases, rebalance.sales) != (purchases, sales):
        raise ReconciliationError(f"{rebalance.account_id}: rebalancing purchases and sales do not reconcile")
    return recorded


def _check_sleeves(before, after, effects, rebalance):
    opening = {item.sleeve_id: item for item in before.sleeves}
    closing = {item.sleeve_id: item for item in after.sleeves}
    by_id = {item.sleeve_id: item.amounts for item in effects}
    if (opening.keys() != closing.keys() or opening.keys() != by_id.keys()
            or len(opening) != len(before.sleeves) or len(closing) != len(after.sleeves) or len(by_id) != len(effects)):
        raise ReconciliationError(f"{before.account_id}: sleeve reconciliation catalogs differ")
    trades = _reconcile_trades(rebalance, closing)
    for key, sleeve in closing.items():
        start = opening[key]
        amounts = by_id[key]
        deductions_and_activity = (amounts.fund_expense, amounts.advisory_fee, amounts.external_credits,
                                   amounts.internal_credits, amounts.debits)
        if sleeve.investment_id != start.investment_id or any(
            not amount.is_finite() or amount < ZERO for amount in deductions_and_activity
        ):
            raise ReconciliationError(f"{before.account_id}/{key}: invalid sleeve investment or effects")
        expected = (start.value + amounts.investment_gain - amounts.fund_expense - amounts.advisory_fee
                    + amounts.external_credits + amounts.internal_credits - amounts.debits)
        if key in trades:
            trade = trades[key]
            if trade.before != expected or trade.after != sleeve.value:
                raise ReconciliationError(f"{before.account_id}/{key}: rebalancing values disagree with settlement")
            expected += trade.trade
        if not sleeve.value.is_finite() or sleeve.value < ZERO or sleeve.value != expected:
            raise ReconciliationError(f"{before.account_id}/{key}: sleeve balance does not reconcile")


def reconcile_investments(opening, closing, effects, financial_closing, ledger, *, rebalances=()):
    """Verify sleeve equations and amounts against the independent financial postings."""
    before = {item.account_id: item for item in opening.accounts}
    after = {item.account_id: item for item in closing.accounts}
    accounts = {item.account_id: item for item in effects}
    trades = {item.account_id: item for item in rebalances}
    if (before.keys() != after.keys() or not before.keys() <= accounts.keys()
            or len(before) != len(opening.accounts) or len(after) != len(closing.accounts)
            or len(accounts) != len(effects) or not trades.keys() <= after.keys() or len(trades) != len(rebalances)):
        raise ReconciliationError("investment reconciliation account catalogs differ")
    posted = _account_postings(ledger, accounts)
    for key, account in accounts.items():
        if account.amounts != posted[key]:
            raise ReconciliationError(f"{key}: investment effects do not reconcile to account postings")
        if key not in after:
            continue
        _check_sleeves(before[key], after[key], account.sleeves, trades.get(key))
        for field in InvestmentAmounts.__dataclass_fields__:
            if _total(getattr(item.amounts, field) for item in account.sleeves) != getattr(account.amounts, field):
                raise ReconciliationError(f"{key}: sleeve {field} does not reconcile to account effects")
        if _total(_values(after[key]).values()) != financial_closing[key]:
            raise ReconciliationError(f"{key}: sleeve balances do not reconcile to the financial account")
    # Every residual above must be exactly zero on the shared monetary grid.
    return InvestmentReconciliation(ZERO, ZERO)


class InvestmentSettlement:
    """Keep each run's committed sleeve state separate from tentative monthly changes."""

    def __init__(self, inputs, path):
        self.inputs = inputs
        self.path = path
        self.accounts = {item.account_id: item for item in inputs.accounts}
        self.models = {item.id: item.investment for item in inputs.investments}
        self.fund_fractions = {key: _fee_fraction(item.annual_fund_expense) for key, item in self.models.items()}
        self.advisory_fractions = {key: _fee_fraction(item.annual_advisory_fee) for key, item in self.accounts.items()}
        self.opening = InvestmentObservation(inputs.start_on, tuple(
            AccountSleeves(account.account_id, tuple(
                SleeveBalance(item.id, item.sleeve.investment_id, item.amount) for item in account.sleeves
            ))
            for account in inputs.accounts if account.mode is InvestmentMode.DETAILED
        ))
        self.current = self.opening
        self.months = []

    def accrue(self, period, opening):
        detail = {item.account_id: item for item in self.current.accounts}

        def month_rate(treatment):
            return realized_return(treatment, currency=self.inputs.currency, taxonomy=self.inputs.taxonomy,
                                   path=self.path, month_on=period.start_on)

        rates = {key: month_rate(item.treatment) for key, item in self.models.items()}
        accruals = []
        accounts = []
        balances = {}
        for key, account in self.accounts.items():
            fraction = self.advisory_fractions[key]
            if key in detail:
                sleeve_opening = detail[key]
                if _total(_values(sleeve_opening).values()) != opening[key]:
                    raise ReconciliationError(f"{key}: opening sleeve balances do not reconcile to the financial account")
                grown, accrual, balance = _accrue_sleeves(sleeve_opening, rates, self.fund_fractions, fraction)
                accounts.append(grown)
            else:
                gain = _gain(opening[key], month_rate(account.aggregate_return))
                grown = money_round(opening[key] + gain, field="post-return account value")
                advisory = _fee(grown, fraction)
                accrual = AccountInvestmentEffects(key, InvestmentAmounts(gain, advisory_fee=advisory))
                balance = grown - advisory
            balances[key] = balance
            accruals.append(accrual)
        return _InvestmentAccrual(period, tuple(accounts), tuple(accruals), balances, _growth_effects(accruals))

    def settle(self, draft, income, debits, financial_closing, ledger):
        external = defaultdict(lambda: ZERO)
        internal = defaultdict(lambda: ZERO)
        outgoing = defaultdict(lambda: ZERO)
        for effect in income:
            external[effect.postings[0].position_id] += effect.amount
        for debit in debits:
            outgoing[debit.activity.from_account_id] += debit.amount
            if debit.activity.to_account_id is not None:
                internal[debit.activity.to_account_id] += debit.amount

        detail = {item.account_id: item for item in draft.accounts}
        accounts, effects, issues = [], [], []
        for accrual in draft.accruals:
            key = accrual.account_id
            amounts = replace(accrual.amounts, external_credits=external[key], internal_credits=internal[key],
                              debits=outgoing[key])
            sleeves = ()
            if key in detail:
                closing, sleeves, blocked = _settle_sleeves(self.accounts[key], detail[key], accrual, amounts)
                issues.extend(blocked)
                if closing is not None:
                    accounts.append(closing)
            effects.append(AccountInvestmentEffects(key, amounts, sleeves))
        if issues:
            return None, tuple(issues)
        rebalances = []
        closing_accounts = []
        for account in accounts:
            report = propose_rebalance(
                account.account_id, draft.period, self.accounts[account.account_id].policy, _values(account),
            )
            if report is not None:
                rebalances.append(report)
                account = _with_values(account, {row.sleeve_id: row.after for row in report.sleeves})
            closing_accounts.append(account)
        observation = InvestmentObservation(draft.period.end_before, tuple(closing_accounts))
        reconciliation = reconcile_investments(
            self.current, observation, effects, financial_closing, ledger, rebalances=rebalances,
        )
        return InvestmentMonth(draft.period, observation, tuple(effects), reconciliation, tuple(rebalances)), ()

    def commit(self, month):
        self.current = month.closing
        self.months.append(month)
