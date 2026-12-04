"""Run resolved investment inputs within the canonical financial projection."""

from collections import defaultdict
from collections.abc import Iterable
from decimal import localcontext
from itertools import repeat

from moneylab._calendar import month_boundary
from moneylab.configuration.models import PositionGrowth
from moneylab.configuration.snapshot import ResolvedAnalysis
from moneylab.domain.profile import Liability
from moneylab.economics import EconomicPath, EconomicPathError, SeriesKind
from moneylab.economics.rates import CALCULATION_CONTEXT, ONE, monthly_effective_rate
from moneylab.investment.inputs import OpeningBasis, ResolvedInvestmentInputs
from moneylab.investment.models import InvestmentMode
from moneylab.investment.policy import ContributionKind, RebalanceKind, WithdrawalKind
from moneylab.investment.portfolio import ExposureValue, PortfolioGroup, PortfolioSummary
from moneylab.investment.resolve import validate_investment_sources

from .accounting import ZERO, ReconciliationError
from .engine import _run_months
from .investment_allocation import apportion_runtime
from .investment_settlement import InvestmentSettlement
from .path_execution import PositionExposure, _capture_exposures, _conditions, _validate_path
from .portfolio_results import PortfolioExecutionReference, PortfolioProjectionResult
from .readiness import PORTFOLIO_METHODOLOGY, ProjectionReadinessError, prepare
from .results import ExecutionIssue, PositionKind


def _positive_activity(activity, changes, start_on, end_before):
    start = max(activity.start_on, start_on)
    end = min(activity.end_before or end_before, end_before)
    amount = activity.amount
    for change in changes:
        if change.effective_on <= start:
            amount = change.new_amount
        elif change.effective_on < end and change.new_amount.amount:
            return True
    return bool(amount.amount)


def _validate_policies(inputs, snapshot, prepared):
    issues = []
    start = snapshot.request.inputs.start_on
    end = month_boundary(start, snapshot.preferences.horizon_months)
    incoming, outgoing = set(), set()
    for activity in prepared.activities:
        if _positive_activity(activity, prepared.changes.get(activity.id, ()), start, end):
            incoming.add(activity.to_account_id)
            outgoing.add(activity.from_account_id)
    for account in inputs.accounts:
        if account.mode is not InvestmentMode.DETAILED:
            continue
        key = account.account_id
        if account.unclassified_opening:
            issues.append(ExecutionIssue("unclassified_opening", "opening value needs complete modeled coverage",
                                         key, account.unclassified_opening))
        policy = account.policy
        contribution = policy.contribution if policy is not None else None
        withdrawal = policy.withdrawal if policy is not None else None
        if contribution is None and key in incoming:
            issues.append(ExecutionIssue("missing_contribution_policy", "credits require explicit contribution weights",
                                         key))
        elif contribution is not None and contribution.kind is ContributionKind.REBALANCE_DIRECTED:
            issues.append(ExecutionIssue("unsupported_contribution_policy", "rebalancing-directed credits are deferred",
                                         key))
        if withdrawal is None and key in outgoing:
            issues.append(ExecutionIssue("missing_withdrawal_policy", "debits require explicit investment liquidation",
                                         key))
        elif withdrawal is not None and withdrawal.kind not in {WithdrawalKind.PROPORTIONAL, WithdrawalKind.CUSTOM}:
            issues.append(ExecutionIssue("unsupported_withdrawal_policy", "this investment liquidation is deferred",
                                         key))
        if policy is not None and policy.rebalance.kind is not RebalanceKind.NONE:
            issues.append(ExecutionIssue("unsupported_rebalancing", "automatic rebalancing is deferred", key))
    if issues:
        raise ProjectionReadinessError(tuple(issues))


def _other_growth(snapshot, positions, investments, path, exposures):
    expected = {key for key, value in positions.items() if not isinstance(value, Liability)} - investments
    series = set() if path is None else {item.id for item in path.series if item.kind is SeriesKind.INVESTMENT_RETURN}
    exposures = _capture_exposures(exposures)
    by_id = {}
    for item in snapshot.position_growth:
        if item.position_id in expected:
            by_id[item.position_id] = PositionExposure(item.position_id, annual_effective_rate=item.annual_effective_rate)
    for entry in exposures:
        key = entry.position_id
        if key in investments or key in by_id:
            raise EconomicPathError(f"{key}: duplicate or conflicting financial growth treatment")
        if key not in expected:
            raise EconomicPathError(f"{key}: growth requires an in-scope account or asset outside the investment plan")
        if entry.series_id is not None and entry.series_id not in series:
            raise EconomicPathError(f"{key}: exposure requires a known investment return series on the selected path")
        by_id[key] = entry
    missing = expected - by_id.keys()
    if missing:
        raise EconomicPathError(f"missing growth exposures for {', '.join(sorted(missing))}")
    return tuple(by_id[key] for key in sorted(by_id))


def project_portfolio(
    snapshot: ResolvedAnalysis, investments: ResolvedInvestmentInputs, *,
    path: EconomicPath | None = None, exposures: Iterable[PositionExposure] = (),
) -> PortfolioProjectionResult:
    """Project one portfolio using its linked financial snapshot and realized path."""
    validate_investment_sources(investments, snapshot, path=path)
    account_ids = {item.account_id for item in investments.accounts}
    detailed = frozenset(item.account_id for item in investments.accounts if item.mode is InvestmentMode.DETAILED)
    prepared = prepare(snapshot, methodology=PORTFOLIO_METHODOLOGY, detailed_accounts=detailed)
    _validate_policies(investments, snapshot, prepared)
    inflation_series = None
    annual_inflation = snapshot.assumptions.annual_inflation
    if path is not None:
        _validate_path(snapshot, path)
        inflation_series = path.inflation_series_id
    elif snapshot.preferences.use_real_dollars and annual_inflation is None:
        raise ProjectionReadinessError((ExecutionIssue("missing_inflation", "real dollars require annual inflation"),))
    others = _other_growth(snapshot, prepared.positions, account_ids, path, exposures)
    growth = tuple(
        PositionGrowth(item.position_id, item.annual_effective_rate)
        for item in others if item.annual_effective_rate is not None
    )
    with localcontext(CALCULATION_CONTEXT):
        investment = InvestmentSettlement(investments, path)
        rates = {item.position_id: monthly_effective_rate(item.annual_effective_rate) for item in growth}
        if path is None:
            factor = None if annual_inflation is None else ONE + monthly_effective_rate(annual_inflation)
            conditions = repeat((rates, factor), snapshot.preferences.horizon_months)
        else:
            conditions = _conditions(path, others, rates, inflation_series)
        financial = _run_months(
            snapshot, prepared, conditions, methodology=PORTFOLIO_METHODOLOGY,
            has_inflation=inflation_series is not None or annual_inflation is not None,
            annual_inflation=annual_inflation, position_growth=growth, investment=investment,
        )
    execution = PortfolioExecutionReference(
        snapshot.content_id, snapshot.schema_version, investments.content_id, investments.schema_version,
        investments.economic_path_content_id, investments.economic_path_schema_version,
        None if path is None else path.metadata.methodology, others,
    )
    return PortfolioProjectionResult(financial, execution, investment.opening, tuple(investment.months))


def summarize_projected_portfolio(
    group: PortfolioGroup, result: PortfolioProjectionResult, snapshot: ResolvedAnalysis,
    investments: ResolvedInvestmentInputs, *, completed_month: int | None = None,
) -> PortfolioSummary:
    """Derive an analytical view at opening or after any committed month."""
    if (result.execution.input_content_id != snapshot.content_id
            or result.execution.investment_content_id != investments.content_id):
        raise ValueError("portfolio grouping requires the recorded projection inputs")
    month = result.projection.completed_months if completed_month is None else completed_month
    if type(month) is not int or not 0 <= month <= result.projection.completed_months:
        raise ValueError("select opening or a committed projection month")
    financial = result.projection.months[month - 1].closing if month else result.projection.opening
    sleeves = result.months[month - 1].closing if month else result.opening
    balances = {item.position_id: item.amount for item in financial.positions if item.kind is PositionKind.ACCOUNT}
    if not set(group.account_ids) <= balances.keys():
        raise ValueError("portfolio groups require existing in-scope, fully covered accounts")
    detail = {item.account_id: item for item in sleeves.accounts}
    models = {item.id: item.investment.treatment for item in investments.investments}
    basis = {(account.account_id, item.id): item.basis for account in investments.accounts for item in account.sleeves}
    hypothetical = {item.position_id for item in snapshot.position_valuations}
    amounts = defaultdict(lambda: ZERO)
    with localcontext(CALCULATION_CONTEXT):
        for key in group.account_ids:
            if key not in detail:
                amounts[None] += balances[key]
                continue
            for sleeve in detail[key].sleeves:
                opening_basis = basis[key, sleeve.sleeve_id]
                if opening_basis is OpeningBasis.HYPOTHETICAL:
                    hypothetical.add(key)
                if opening_basis is OpeningBasis.UNCLASSIFIED:
                    amounts[None] += sleeve.value
                    continue
                weights = models[sleeve.investment_id].exposure_weights()
                for exposure, value in apportion_runtime(sleeve.value, weights).items():
                    amounts[exposure] += value
        total = sum((balances[key] for key in group.account_ids), start=ZERO)
        if sum(amounts.values(), start=ZERO) != total:
            raise ReconciliationError("projected group exposure values do not reconcile to its accounts")
    exposures = tuple(ExposureValue(key, amounts[key]) for key in sorted(key for key in amounts if key is not None))
    return PortfolioSummary(group, result.projection.currency, total, total, exposures, amounts[None], (),
                            tuple(key for key in group.account_ids if key in hypothetical))
