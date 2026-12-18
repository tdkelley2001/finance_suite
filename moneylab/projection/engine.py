"""Execute complete months with all-or-nothing funding and explicit postings."""

from dataclasses import dataclass, replace
from decimal import Decimal, localcontext
from itertools import repeat

from moneylab._calendar import month_boundary
from moneylab.configuration.snapshot import ResolvedAnalysis
from moneylab.domain.planning import ActivityKind, RecurringActivity
from moneylab.domain.profile import Account, Liability
from moneylab.economics.rates import CALCULATION_CONTEXT, ONE, monthly_effective_rate

from .accounting import (
    ZERO, ProjectionRangeError, advance_inflation_index, money_round, observe, reconcile,
)
from .debt import quote_debt
from .readiness import METHODOLOGY, prepare
from .results import (
    EffectKind, FinancialEffect, FundingShortfall, MonthPeriod, MonthResult, PlannedAmount,
    PositionKind, Posting, ProjectionResult, ProjectionStatus, Termination,
)


@dataclass(frozen=True, slots=True)
class _Debit:
    activity: RecurringActivity
    amount: Decimal
    effects: tuple[FinancialEffect, ...]


_MOVEMENT_KINDS = {
    ActivityKind.TRANSFER: EffectKind.TRANSFER,
    ActivityKind.CONTRIBUTION: EffectKind.CONTRIBUTION,
    ActivityKind.WITHDRAWAL: EffectKind.WITHDRAWAL,
}


def _active_activities(prepared, period):
    for activity in prepared.activities:
        if activity.start_on > period.start_on or (
            activity.end_before is not None and activity.end_before <= period.start_on
        ):
            continue
        for change in reversed(prepared.changes.get(activity.id, ())):
            if change.effective_on <= period.start_on:
                activity = replace(activity, amount=change.new_amount)
                break
        yield activity


def _accrue_growth(opening, kinds, monthly_rates):
    balances = dict(opening)
    effects = []
    for position_id, rate in monthly_rates.items():
        gain = money_round(opening[position_id] * rate, field=f"growth for {position_id}")
        if gain:
            balances[position_id] += gain
            kind = (EffectKind.ACCOUNT_RETURN if kinds[position_id] is PositionKind.ACCOUNT
                    else EffectKind.ASSET_REVALUATION)
            effects.append(FinancialEffect(kind, gain, (Posting(position_id, gain),)))
    return balances, effects


def _activity_effects(activities, available, indexed):
    income = []
    debits = []
    debt_payments = {}
    for activity in activities:
        amount = indexed.get(activity.id, activity.amount.amount)
        if activity.kind is ActivityKind.DEBT_PAYMENT:
            debt_payments[activity.liability_id] = activity
        elif not amount:
            continue
        elif activity.kind is ActivityKind.EXTERNAL_INCOME:
            available[activity.to_account_id] += amount
            income.append(FinancialEffect(
                EffectKind.INCOME, amount, (Posting(activity.to_account_id, amount),), activity.id,
            ))
        else:
            postings = (Posting(activity.from_account_id, -amount),)
            kind = EffectKind.EXPENSE
            if activity.kind in _MOVEMENT_KINDS:
                kind = _MOVEMENT_KINDS[activity.kind]
                postings += (Posting(activity.to_account_id, amount),)
            effect = FinancialEffect(kind, amount, postings, activity.id)
            debits.append(_Debit(activity, amount, (effect,)))
    return income, debits, debt_payments


def _funding_shortfalls(available, debits):
    accounts = {}
    for debit in debits:
        accounts.setdefault(debit.activity.from_account_id, []).append(
            PlannedAmount(debit.activity.id, debit.amount)
        )
    shortfalls = []
    for account_id, charges in sorted(accounts.items()):
        required = sum((item.amount for item in charges), start=ZERO)
        balance = available[account_id]
        if required > balance:
            shortfalls.append(FundingShortfall(
                account_id, balance, required, required - balance,
                tuple(sorted(charges, key=lambda item: item.activity_id)),
            ))
    return tuple(shortfalls)


def _execute_month(prepared, period, opening, kinds, monthly_rates, inflation_index, real_dollars, investment=None,
                   real_activities=(), opening_index=None):
    activities = tuple(_active_activities(prepared, period))
    indexed = {a.id: money_round(a.amount.amount * opening_index, field=f"indexed amount for {a.id}")
               for a in activities if a.id in real_activities}
    available, growth = _accrue_growth(opening, kinds, monthly_rates)
    draft = None
    if investment is not None:
        draft = investment.accrue(period, opening)
        available.update(draft.balances)
        growth.extend(draft.effects)
    income, debits, debt_payments = _activity_effects(activities, available, indexed)

    liabilities = {}
    issues = []
    debt_accruals = []
    for position_id, position in prepared.positions.items():
        if not isinstance(position, Liability):
            continue
        payment = debt_payments.get(position_id)
        quote = quote_debt(position, opening[position_id], payment, period)
        if quote.issue is not None:
            issues.append(quote.issue)
            continue
        liabilities[position_id] = quote.closing
        for effect in quote.effects:
            if effect.kind is EffectKind.INTEREST_ACCRUED:
                debt_accruals.append(effect)
        if quote.payment:
            debits.append(_Debit(payment, quote.payment, tuple(
                effect for effect in quote.effects if effect.kind is not EffectKind.INTEREST_ACCRUED
            )))

    shortfalls = _funding_shortfalls(available, debits) if not issues else ()
    if issues or shortfalls:
        return _termination(period, activities, indexed, issues, shortfalls)

    # Test funding against the aggregate before adding internal receipts. Build
    # closing balances independently of the postings used for reconciliation.
    closing = dict(available)
    closing.update(liabilities)
    for debit in debits:
        activity = debit.activity
        closing[activity.from_account_id] -= debit.amount
        if activity.to_account_id is not None:
            closing[activity.to_account_id] += debit.amount
    # The ledger presents accruals before end-of-month income and settlements.
    ledger = (*growth, *debt_accruals, *income,
              *(effect for debit in debits for effect in debit.effects))
    investment_month = None
    if draft is not None:
        investment_month, policy_issues = investment.settle(draft, income, debits, closing, ledger)
        if policy_issues:
            return _termination(period, activities, indexed, policy_issues)
    reconciliation = reconcile(opening, closing, kinds, ledger)
    observation = observe(period.end_before, closing, kinds, inflation_index, real_dollars)
    return MonthResult(period, observation, ledger, reconciliation), closing, investment_month


def _termination(period, activities, indexed, issues, shortfalls=()):
    planned = tuple(PlannedAmount(a.id, indexed.get(a.id, a.amount.amount)) for a in activities)
    return Termination(period, planned, tuple(issues), shortfalls)


def _run_months(
    snapshot, prepared, conditions, *, methodology, has_inflation, annual_inflation, position_growth, investment=None,
    real_activities=(),
):
    """Run prevalidated month inputs in the common Decimal context."""
    if real_activities:
        eligible = {a.id for a in prepared.activities if a.kind in
                    (ActivityKind.EXTERNAL_INCOME, ActivityKind.EXTERNAL_EXPENSE)}
        if not has_inflation or not set(real_activities) <= eligible:
            raise ValueError("indexed activities require inflation and in-scope income or expense instructions")
    index = ONE if has_inflation else None
    real_dollars = snapshot.preferences.use_real_dollars is True
    inputs = snapshot.request.inputs
    horizon = snapshot.preferences.horizon_months
    kinds = {
        key: (PositionKind.LIABILITY if isinstance(position, Liability) else
              PositionKind.ACCOUNT if isinstance(position, Account) else PositionKind.ASSET)
        for key, position in prepared.positions.items()
    }
    balances = prepared.opening
    initial = observe(inputs.start_on, balances, kinds, index, real_dollars)
    months = []
    termination = None
    for offset, (monthly_rates, inflation_factor) in enumerate(conditions):
        period = MonthPeriod(month_boundary(inputs.start_on, offset),
                             month_boundary(inputs.start_on, offset + 1))
        try:
            opening_index = index
            if inflation_factor is not None:
                index = advance_inflation_index(index, inflation_factor)
            executed = _execute_month(prepared, period, balances, kinds, monthly_rates, index, real_dollars, investment,
                                      real_activities, opening_index)
        except ProjectionRangeError as exc:
            raise ProjectionRangeError(f"{period.start_on}: {exc}") from exc
        if isinstance(executed, Termination):
            termination = executed
            break
        month, balances, investment_month = executed
        months.append(month)
        if investment is not None:
            investment.commit(investment_month)
    if termination is None and len(months) != horizon:
        raise RuntimeError("month driver did not supply the requested horizon")
    return ProjectionResult(
        input_content_id=snapshot.content_id, methodology=methodology,
        currency=snapshot.profile.currency, subject=inputs.subject, requested_months=horizon,
        completed_months=len(months),
        status=ProjectionStatus.COMPLETED if termination is None else ProjectionStatus.STOPPED,
        opening=initial, months=tuple(months), annual_inflation=annual_inflation,
        position_growth=position_growth, termination=termination,
    )


def project_monthly(snapshot: ResolvedAnalysis) -> ProjectionResult:
    """Execute M03 with constant rates and the original deterministic result contract."""
    prepared = prepare(snapshot)
    with localcontext(CALCULATION_CONTEXT):
        rates = {
            item.position_id: monthly_effective_rate(item.annual_effective_rate)
            for item in snapshot.position_growth
        }
        inflation = snapshot.assumptions.annual_inflation
        factor = ONE + monthly_effective_rate(inflation) if inflation is not None else None
        conditions = repeat((rates, factor), snapshot.preferences.horizon_months)
        return _run_months(
            snapshot, prepared, conditions, methodology=METHODOLOGY, has_inflation=inflation is not None,
            annual_inflation=inflation, position_growth=snapshot.position_growth,
        )
