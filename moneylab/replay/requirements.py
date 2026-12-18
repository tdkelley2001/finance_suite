"""Resolve economic dependencies once, before selecting any historical dates."""

from dataclasses import dataclass

from moneylab._calendar import month_boundary
from moneylab.configuration.snapshot import ResolvedAnalysis
from moneylab.domain.planning import ActivityKind
from moneylab.domain.profile import Liability
from moneylab.domain.values import distinct_ids, distinct_records, identifier
from moneylab.historical._records import CanonicalRecord
from moneylab.investment.policy import ContributionKind, RebalanceKind
from moneylab.investment.resolve import InvestmentOpening
from moneylab.investment.taxonomy import DEFAULT_TAXONOMY
from moneylab.projection.path_execution import PositionExposure
from moneylab.projection.portfolio_execution import _positive_activity, _validate_policies
from moneylab.projection.readiness import PATH_METHODOLOGY, PORTFOLIO_METHODOLOGY, prepare


INFLATION = "inflation"


@dataclass(frozen=True, slots=True, order=True)
class Binding:
    series_id: str
    role: str

    def __post_init__(self):
        identifier(self.series_id)
        if self.role != INFLATION:
            DEFAULT_TAXONOMY.require(self.role)
        if (self.role == INFLATION) != (self.series_id == INFLATION):
            raise ValueError("inflation is reserved for the price index")


@dataclass(frozen=True, slots=True)
class Requirements:
    bindings: tuple[Binding, ...]
    execution: tuple[str, ...]
    reporting: tuple[str, ...]
    deterministic: tuple[str, ...]
    dormant_investments: tuple[str, ...]
    dormant_positions: tuple[str, ...]


def _destinations(account, incoming):
    """Withdrawals can sell existing value but cannot create a funded sleeve."""
    active = {s.id for s in account.sleeves if s.amount or s.disclosed_weight}
    if not account.opening.amount and not incoming:
        return set()
    policy = account.policy
    allocations = []
    if policy is not None:
        if policy.rebalance.kind is not RebalanceKind.NONE:
            allocations.append(policy.target)
        if incoming and policy.contribution:
            rule = policy.contribution
            if rule.kind is ContributionKind.CURRENT:
                allocations.append(rule.zero_balance_fallback)
            elif rule.kind is ContributionKind.CUSTOM:
                allocations.append(rule.custom)
            else:
                allocations.append(policy.target)
    active.update(w.sleeve_id for a in allocations if a for w in a.weights if w.weight)
    return active


@dataclass(frozen=True, slots=True)
class ReplayPlan(CanonicalRecord):
    snapshot: ResolvedAnalysis
    opening: InvestmentOpening | None = None
    exposures: tuple[PositionExposure, ...] = ()
    real_activities: tuple[str, ...] = ()

    def __post_init__(self):
        object.__setattr__(self, "exposures", distinct_records(
            self.exposures, PositionExposure, key=lambda e: e.position_id))
        object.__setattr__(self, "real_activities", distinct_ids(self.real_activities))
        if self.snapshot.profile.currency != "USD":
            raise ValueError("reviewed historical mappings require a USD financial plan")
        if self.snapshot.assumptions.annual_inflation is not None:
            raise ValueError("path execution requires annual inflation to be unset")
        if self.opening and (self.opening.snapshot_content_id != self.snapshot.content_id
                             or self.opening.taxonomy != DEFAULT_TAXONOMY):
            raise ValueError("investment opening requires this snapshot and the reviewed exposure taxonomy")

    @property
    def start_on(self):
        return self.snapshot.request.inputs.start_on

    @property
    def horizon(self):
        return self.snapshot.preferences.horizon_months

    def requirements(self) -> Requirements:
        accounts = () if self.opening is None else self.opening.accounts
        detailed = frozenset(a.account_id for a in accounts if a.sleeves)
        method = PORTFOLIO_METHODOLOGY if self.opening else PATH_METHODOLOGY
        prepared = prepare(self.snapshot, methodology=method, detailed_accounts=detailed)
        end = month_boundary(self.start_on, self.horizon)
        if self.opening:
            _validate_policies(self.opening, self.snapshot, prepared)
        incoming = {a.to_account_id for a in prepared.activities if _positive_activity(
            a, prepared.changes.get(a.id, ()), self.start_on, end)}
        permitted = {ActivityKind.EXTERNAL_INCOME, ActivityKind.EXTERNAL_EXPENSE}
        invalid = set(self.real_activities) - {a.id for a in prepared.activities if a.kind in permitted}
        if invalid:
            raise ValueError(f"real amounts require active income or expense instructions: {sorted(invalid)}")

        links, deterministic = {}, set()
        dormant, active = set(), set()

        def require(series, role):
            if links.setdefault(series, role) != role:
                raise ValueError(f"conflicting exposure mappings for {series}")
            if series == INFLATION or role == INFLATION:
                raise ValueError("an investment cannot bind to inflation")

        def inspect(key, treatment):
            if not treatment.series:
                deterministic.add(key)
            for link in treatment.series:
                require(link.series_id, link.exposure_id)

        for account in accounts:
            key = account.account_id
            if account.aggregate_return:
                if prepared.opening[key] or key in incoming:
                    inspect(key, account.aggregate_return)
                else:
                    dormant.add(key)
            else:
                funded = _destinations(account, key in incoming)
                active.update(s.sleeve.investment_id for s in account.sleeves if s.id in funded)
        unused = []
        if self.opening:
            for item in self.opening.investments:
                if item.id in active:
                    inspect(item.id, item.investment.treatment)
                else:
                    unused.append(item.id)

        outside = {k for k, p in prepared.positions.items() if not isinstance(p, Liability)}
        outside.difference_update(a.account_id for a in accounts)
        growth = {g.position_id for g in self.snapshot.position_growth} & outside
        deterministic.update(growth)
        for e in self.exposures:
            key = e.position_id
            if key not in outside or key in growth:
                raise ValueError(f"{key}: duplicate or ineligible position growth")
            growth.add(key)
            if e.series_id is None:
                deterministic.add(key)
            elif prepared.opening[key] or key in incoming:
                require(e.series_id, e.series_id)
            else:
                dormant.add(key)
        if outside - growth:
            raise ValueError(f"missing growth bindings for {sorted(outside - growth)}")

        execution = set(links.values())
        if self.real_activities:
            execution.add(INFLATION)
        reporting = (INFLATION,) if self.snapshot.preferences.use_real_dollars else ()
        if self.real_activities or reporting:
            links[INFLATION] = INFLATION
        bindings = tuple(Binding(k, v) for k, v in sorted(links.items()))
        return Requirements(bindings, tuple(sorted(execution)), reporting, tuple(sorted(deterministic)),
                            tuple(sorted(unused)), tuple(sorted(dormant)))
