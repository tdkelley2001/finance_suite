"""Historical cost decisions and one independent run of the shared financial executor."""

from dataclasses import dataclass, replace
from decimal import Decimal, localcontext
from enum import Enum

from moneylab.domain.values import Revision
from moneylab.economics.rates import CALCULATION_CONTEXT
from moneylab.historical._records import CanonicalRecord, HistoricalDataError
from moneylab.historical.series import CostBasis
from moneylab.investment.exposures import CostKind, ReturnConvention, ReturnTreatment
from moneylab.projection.accounting import ReconciliationError, money_round
from moneylab.projection.path_execution import PathProjectionResult, PositionExposure, project_economic_path
from moneylab.projection.portfolio_execution import project_portfolio
from moneylab.projection.portfolio_results import PortfolioProjectionResult

from .paths import History, PathSource, Window
from .requirements import ReplayPlan


class UnknownExpense(str, Enum):
    APPLY = "apply_configured_implementation_cost"
    OMIT = "no_additional_implementation_cost"


@dataclass(frozen=True, slots=True)
class CostDecision:
    account_id: str
    sleeve_id: str | None
    investment_id: str | None
    historical_series: str
    source_basis: CostBasis
    configured_fund: Decimal | None
    applied_fund: Decimal | None
    configured_advisory: Decimal | None
    applied_advisory: Decimal | None
    reason: str


@dataclass(frozen=True, slots=True)
class Execution(CanonicalRecord):
    plan_id: str
    source: PathSource
    economic_path_id: str
    financial_execution_id: str
    costs: tuple[CostDecision, ...]
    methodology: Revision = Revision("historical-financial-replay", "1")


class Status(str, Enum):
    COMPLETED = "completed"
    SHORTFALL = "funding_shortfall"
    STOPPED = "unresolved_servicing_or_policy_stop"


@dataclass(frozen=True, slots=True)
class Replay:
    execution: Execution
    result: PortfolioProjectionResult | PathProjectionResult

    @property
    def projection(self):
        return self.result.projection

    @property
    def status(self):
        stop = self.projection.termination
        if stop is None:
            return Status.COMPLETED
        if stop.shortfalls or (stop.issues and all(i.code == "insufficient_sleeve_funding" for i in stop.issues)):
            return Status.SHORTFALL
        return Status.STOPPED

    @property
    def last(self):
        p = self.projection
        return p.months[-1].closing if p.months else p.opening

    @property
    def terminal(self):
        return self.last if self.status is Status.COMPLETED else None

    @property
    def stopped_on(self):
        if self.projection.termination is not None:
            return self.execution.source.window.correspondence(self.projection.completed_months)
        return None


def real_balance(observation, position_id):
    """Opening purchasing power, with the same closing index and rounding as real net worth."""
    if observation.inflation_index is None:
        raise ValueError("real balances require inflation")
    with localcontext(CALCULATION_CONTEXT):
        for item in observation.positions:
            if item.position_id == position_id:
                return money_round(item.amount / observation.inflation_index, field="real position")
    raise ValueError(f"unknown position {position_id}")


def _treatment(treatment, configured, members, choices):
    if not treatment.series:
        return treatment, configured
    if CostKind.ADVISORY_FEE in treatment.convention.embedded_costs:
        raise ValueError("historical sources do not establish embedded advisory costs")
    apply, bases = set(), set()
    for link in treatment.series:
        basis = members[link.exposure_id].adjustments.cost_basis
        bases.add(basis)
        apply.add(basis is CostBasis.GROSS or (basis is CostBasis.UNKNOWN and
                                               choices[link.exposure_id] is UnknownExpense.APPLY))
    if len(apply) > 1 and configured:
        raise NotImplementedError("different expense decisions within one composite require separate sleeves")
    if CostKind.FUND_EXPENSE in treatment.convention.embedded_costs and bases != {CostBasis.NET}:
        raise ValueError("configured embedded fund expense conflicts with historical evidence")
    embedded = (CostKind.FUND_EXPENSE,) if bases == {CostBasis.NET} else ()
    resolved = replace(treatment, convention=ReturnConvention(treatment.convention.currency, embedded))
    return resolved, configured if apply == {True} else None


def _inactive(treatment):
    # Structural placeholder for the portfolio engine's complete sleeve catalog.
    # No observation is generated. Fail closed if the zero-value invariant ever breaks.
    if not treatment.series:
        return treatment
    roles = treatment.exposure_weights()
    return ReturnTreatment(treatment.convention, annual_effective_rate=Decimal(0),
                           constant_exposure_id=next(iter(roles)) if len(roles) == 1 else None)


def _resolve(plan, needs, history, choices):
    members = {m.mapping.exposure: m.mapping for m in history.manifest.definition.members if m.mapping.exposure}
    unknown = {role for role, m in members.items() if m.adjustments.cost_basis is CostBasis.UNKNOWN}
    if set(choices) != unknown or any(not isinstance(c, UnknownExpense) for c in choices.values()):
        raise ValueError(f"explicit unknown-cost choices required exactly for {sorted(unknown)}")
    decisions = []

    def record(role, key, sleeve=None, investment=None, configured=None, applied=None, advisory=None):
        m = members[role]
        basis = m.adjustments.cost_basis
        if basis is CostBasis.NET:
            reason = "Observed net class as proxy. Embedded costs retained, product equivalence unverified."
        elif basis is CostBasis.GROSS:
            reason = "Gross reconstruction. Apply configured separate expense."
        else:
            reason = choices[role].value
        decisions.append(CostDecision(key, sleeve, investment, m.series_id, basis, configured, applied,
                                      advisory, advisory, reason))

    outside = []
    for e in plan.exposures:
        if e.position_id in needs.dormant_positions:
            e = PositionExposure(e.position_id, annual_effective_rate=Decimal(0))
        elif e.series_id is not None:
            record(e.series_id, e.position_id)
        outside.append(e)
    opening = plan.opening
    if not opening:
        outside.extend(PositionExposure(g.position_id, annual_effective_rate=g.annual_effective_rate)
                       for g in plan.snapshot.position_growth)
        return None, tuple(outside), tuple(decisions)

    investments, configured = {}, {}
    for item in opening.investments:
        model = item.investment
        configured[item.id] = model.annual_fund_expense
        if item.id in needs.dormant_investments:
            treatment, fee = _inactive(model.treatment), None
        else:
            treatment, fee = _treatment(model.treatment, model.annual_fund_expense, members, choices)
        investments[item.id] = replace(item, investment=replace(model, treatment=treatment, annual_fund_expense=fee))
    accounts = []
    for a in opening.accounts:
        key = a.account_id
        if a.aggregate_return:
            if key in needs.dormant_positions:
                treatment = _inactive(a.aggregate_return)
            else:
                treatment, _ = _treatment(a.aggregate_return, None, members, choices)
                for link in treatment.series:
                    record(link.exposure_id, key, advisory=a.annual_advisory_fee)
            a = replace(a, aggregate_return=treatment)
        for sleeve in a.sleeves:
            model = investments[sleeve.sleeve.investment_id].investment
            for link in model.treatment.series:
                record(link.exposure_id, key, sleeve.id, model.id, configured[model.id],
                       model.annual_fund_expense, a.annual_advisory_fee)
        accounts.append(a)
    return replace(opening, accounts=tuple(accounts), investments=tuple(investments.values())), tuple(outside), tuple(decisions)


def _verify_dormant(result, needs):
    if needs.dormant_positions:
        for month in result.projection.months:
            if any(p.amount and p.position_id in needs.dormant_positions for p in month.closing.positions):
                raise ReconciliationError("an inactive position received value")
    if needs.dormant_investments:
        for month in result.months:
            for account in month.closing.accounts:
                if any(s.value and s.investment_id in needs.dormant_investments for s in account.sleeves):
                    raise ReconciliationError("an inactive investment received value")


def replay(plan: ReplayPlan, history: History, window: Window, *, unknown_costs=None) -> Replay:
    """Re-resolve fees on an immutable copy. Each call starts with fresh household and sleeve state."""
    if (window.financial_start, window.horizon) != (plan.start_on, plan.horizon):
        raise HistoricalDataError("window does not match the financial plan calendar")
    needs = plan.requirements()
    source = history.source(window, needs.bindings)
    opening, exposures, costs = _resolve(plan, needs, history, dict(unknown_costs or {}))
    path = history.path(window, needs.bindings)
    if opening is None:
        result = project_economic_path(plan.snapshot, path, exposures, real_activities=plan.real_activities)
    else:
        bound = opening.bind(plan.snapshot, path)
        result = project_portfolio(plan.snapshot, bound, path=path, exposures=exposures,
                                   real_activities=plan.real_activities)
    _verify_dormant(result, needs)
    execution = Execution(plan.content_id, source, result.execution.path_content_id, result.execution_content_id, costs)
    return Replay(execution, result)
