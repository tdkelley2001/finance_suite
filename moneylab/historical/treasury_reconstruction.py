"""Reconstruct and retain monthly Treasury research series from an exact Board release."""

from collections import Counter
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from enum import Enum
from math import isclose

from moneylab._calendar import month_boundary
from moneylab.domain.values import Revision
from moneylab.fixed_income.bonds import BOND_PRICING, check_bond_eligibility, curve_moments, holding_period_return
from moneylab.fixed_income.curves import FITTED_CURVE_EVALUATION, Evaluation, FixedIncomeError
from moneylab.fixed_income.treasury_returns import (
    DEFAULT_STRATEGIES, RETURN_PRECISION, StrategyKind, TreasuryStrategy, canonical_return, equal_weight_return, open_bond,
)

from ._records import CanonicalRecord, HistoricalDataError
from .coverage import inspect_coverage
from .curve_history import (
    CURVE_SERIES_IDS, FED_CURVE_ASSEMBLY, CurveAbsence, FedCurveHistory, SelectionStatus,
)
from .fed_curve_contract import METHODOLOGY as BOARD_METHODOLOGY
from .provenance import DataUse
from .releases import DatasetRelease
from .series import (
    Adjustments, CostBasis, Distributions, Frequency, Measurement, MissingReason, Normalization, NormalizedSeries,
    Observation, Period, PriceBasis, Quality, SeriesDefinition, SeriesReference, Timing, Unit,
)
from .storage import HistoricalStore, ReleaseReference


COLLECTION = "reconstructed-treasury-monthly"
CALENDAR_METHOD = Revision("common-board-month-end-calendar", "1")
PIPELINE = Revision("board-treasury-monthly-reconstruction", "1")
_DAY = timedelta(days=1)
_LIMITATION = "Hypothetical gross nominal USD returns from a retrospective fitted Treasury curve vintage."


class ReturnIssue(str, Enum):
    BOUNDARY = "valuation_boundary"
    OPENING_TENOR = "opening_tenor"
    BOND_CONSTRUCTION = "bond_construction"
    CLOSING_CASH_FLOW = "closing_cash_flow"
    NUMERICAL = "numerical_valuation"
    COMPONENT = "unavailable_component"


@dataclass(frozen=True, slots=True)
class ReconstructionPlan:
    strategies: tuple[TreasuryStrategy, ...] = DEFAULT_STRATEGIES
    first_month: date | None = None
    last_month: date | None = None
    as_of: date | None = None
    max_lag_days: int = 7

    def __post_init__(self):
        for value in (self.first_month, self.last_month):
            if value is not None and (type(value) is not date or value.day != 1):
                raise HistoricalDataError("return range requires first-of-month calendar dates")
        if self.as_of is not None and type(self.as_of) is not date:
            raise HistoricalDataError("as-of requires a calendar date")
        if type(self.max_lag_days) is not int or self.max_lag_days < 0:
            raise HistoricalDataError("freshness requires a nonnegative number of calendar days")
        if (not isinstance(self.strategies, tuple) or not self.strategies
                or any(not isinstance(item, TreasuryStrategy) for item in self.strategies)):
            raise HistoricalDataError("the plan requires immutable Treasury strategy definitions")
        if len({item.revision.id for item in self.strategies}) != len(self.strategies):
            raise HistoricalDataError("strategy IDs must be distinct")
        par = [item.maturities[0] for item in self.strategies if item.kind is StrategyKind.PAR]
        if len(par) != len(set(par)) or any(
            not set(item.maturities) <= set(par) for item in self.strategies if item.kind is StrategyKind.PORTFOLIO
        ):
            raise HistoricalDataError("each portfolio requires one selected par strategy per component maturity")


@dataclass(frozen=True, slots=True)
class Boundary:
    cutoff: date
    observed_on: date | None
    lag_days: int | None
    curve_id: str | None
    artifact_id: str | None
    absence: CurveAbsence | None
    detail: str = ""


@dataclass(frozen=True, slots=True)
class ValuationCalendar(CanonicalRecord):
    max_lag_days: int
    boundaries: tuple[Boundary, ...]
    methodology: Revision = CALENDAR_METHOD


@dataclass(frozen=True, slots=True)
class BondEvidence:
    maturity: date
    coupon_rate: float
    opening_dirty: float
    closing_dirty: float
    coupon_cash: float
    principal_cash: float
    closing_value: float
    remaining_years: float
    opening_zero_yield: float
    closing_zero_yield: float
    opening_duration: float
    opening_convexity: float
    short_end_opening: bool
    short_end_closing: bool


@dataclass(frozen=True, slots=True)
class ReturnEvidence:
    month: date
    value: Decimal | None = None
    bond: BondEvidence | None = None
    issue: ReturnIssue | None = None
    detail: str = ""
    missing_components: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class StrategyCoverage:
    first_attempted: date
    last_attempted: date
    first_usable: date | None
    last_usable: date | None
    attempted: int
    usable: int
    missing: int
    segments: tuple[Period, ...]
    longest: Period | None
    missing_reasons: tuple[tuple[str, int], ...]


@dataclass(frozen=True, slots=True)
class StrategyEvidence:
    strategy: TreasuryStrategy
    methodology: Revision
    reference: SeriesReference
    components: tuple[SeriesReference, ...]
    coverage: StrategyCoverage
    observations: tuple[ReturnEvidence, ...]


@dataclass(frozen=True, slots=True)
class ReconstructionEvidence(CanonicalRecord):
    source_release: ReleaseReference
    source_series: tuple[SeriesReference, ...]
    artifact_ids: tuple[str, ...]
    calendar: ValuationCalendar
    strategies: tuple[StrategyEvidence, ...]
    source_methodology: Revision = BOARD_METHODOLOGY
    assembly_methodology: Revision = FED_CURVE_ASSEMBLY
    evaluation_methodology: Revision = FITTED_CURVE_EVALUATION
    bond_pricing_methodology: Revision = BOND_PRICING
    return_representation: Revision = RETURN_PRECISION
    methodology: Revision = PIPELINE


def _calendar_dates(history, plan, source_stamp):
    first_day, last_day = history.observation_span
    as_of = plan.as_of or date.fromisoformat(source_stamp[:10])
    last_candidate = month_boundary(last_day, 0)
    candidate_end = month_boundary(last_candidate, 1) - _DAY
    if candidate_end >= as_of or (candidate_end - last_day).days > plan.max_lag_days:
        last_candidate = month_boundary(last_candidate, -1)
    latest = min(last_candidate, month_boundary(as_of, -1))
    first = plan.first_month or month_boundary(first_day, 1)
    last = plan.last_month or latest
    if first > last or last > latest:
        raise HistoricalDataError("return range must end within the closed source evidence horizon")
    if first < month_boundary(first_day, 0):
        raise HistoricalDataError("return range precedes the first source observation month")
    return first, last, as_of


def _build_calendar(history, plan, source_stamp):
    first, last, as_of = _calendar_dates(history, plan, source_stamp)
    month = month_boundary(first, -1)
    boundaries, curves = [], []
    while month <= last:
        selected = history.month_end(month, as_of=as_of, max_lag_days=plan.max_lag_days)
        if selected.status is SelectionStatus.INCOMPLETE_MONTH:
            raise HistoricalDataError("the valuation calendar contains an incomplete month")
        item = selected.result
        curves.append(item)
        boundaries.append(Boundary(selected.cutoff, item.curve.as_of if item else None, selected.lag_days,
                                   item.curve.evidence_id if item else None, item.artifact.content_id if item else None,
                                   selected.absence, selected.reason))
        month = month_boundary(month, 1)
    return ValuationCalendar(plan.max_lag_days, tuple(boundaries)), curves


def _bond_return(strategy, month, opening, closing):
    if opening.as_of >= closing.as_of:
        return ReturnEvidence(month, issue=ReturnIssue.BOUNDARY, detail="selected dates do not advance")
    try:
        opening.maturity(strategy.maturities[0])
    except FixedIncomeError as exc:
        return ReturnEvidence(month, issue=ReturnIssue.OPENING_TENOR, detail=str(exc))
    try:
        bond = open_bond(strategy, opening)
    except FixedIncomeError as exc:
        return ReturnEvidence(month, issue=ReturnIssue.BOND_CONSTRUCTION, detail=str(exc))
    try:
        check_bond_eligibility(bond, closing)
    except FixedIncomeError as exc:
        return ReturnEvidence(month, issue=ReturnIssue.CLOSING_CASH_FLOW, detail=str(exc))
    try:
        result = holding_period_return(bond, opening, closing)
        if not isclose(result.closing_value, result.closing.dirty + result.coupon_cash + result.principal_cash,
                       rel_tol=1e-14, abs_tol=1e-12):
            raise FixedIncomeError("holding-period price and cash do not reconcile")
        value = canonical_return(result.total_return)
        remaining = result.closing.remaining_years
        duration, convexity = curve_moments(bond, opening)
        ending_yield = closing.zero_yield(remaining, mode=Evaluation.BOND_CASH_FLOW)
    except FixedIncomeError as exc:
        return ReturnEvidence(month, issue=ReturnIssue.NUMERICAL, detail=str(exc))
    evidence = BondEvidence(
        bond.matures_on, bond.coupon_rate, result.opening.dirty, result.closing.dirty,
        result.coupon_cash, result.principal_cash, result.closing_value, remaining,
        opening.zero_yield(bond.original_years),
        ending_yield,
        duration, convexity,
        result.opening.used_short_end_fit, result.closing.used_short_end_fit,
    )
    return ReturnEvidence(month, value, evidence)


def _individual_rows(strategy, calendar, curves):
    for index, (opening, closing) in enumerate(zip(curves, curves[1:])):
        before, after = calendar.boundaries[index:index + 2]
        month = after.cutoff.replace(day=1)
        if opening is None or closing is None:
            details = "; ".join(f"{label} {entry.absence.value}: {entry.detail}" for label, entry in
                                (("opening", before), ("closing", after)) if entry.absence is not None)
            yield ReturnEvidence(month, issue=ReturnIssue.BOUNDARY, detail=details)
        else:
            yield _bond_return(strategy, month, opening.curve, closing.curve)


def _portfolio_rows(components):
    for rows in zip(*(item.observations for item in components), strict=True):
        month = rows[0].month
        if any(row.month != month for row in rows):
            raise HistoricalDataError("portfolio component periods do not share the common valuation calendar")
        missing = tuple(item.reference.revision.id for item, row in zip(components, rows) if row.value is None)
        if missing:
            yield ReturnEvidence(month, issue=ReturnIssue.COMPONENT, missing_components=missing)
        else:
            yield ReturnEvidence(month, equal_weight_return(tuple(row.value for row in rows)))


def strategy_coverage(series, rows):
    report = inspect_coverage(series)
    if report.gaps:
        raise HistoricalDataError("a reconstructed monthly series must represent unavailable periods explicitly")
    segments = report.usable_segments
    counts = Counter(row.issue.value for row in rows if row.issue is not None)
    return StrategyCoverage(
        report.first_period.start_on, report.last_period.start_on,
        report.first_usable.start_on if report.first_usable else None,
        report.last_usable.start_on if report.last_usable else None,
        report.observation_count, report.observation_count - report.explicit_missing_count, report.explicit_missing_count,
        segments, max(segments, key=lambda s: (s.end_before.year - s.start_on.year) * 12
                      + s.end_before.month - s.start_on.month, default=None),
        tuple(sorted(counts.items())),
    )


def _build_series(strategy, rows, parents, links, artifacts, calendar):
    definition = SeriesDefinition(
        strategy.revision, strategy.revision.id.replace("-", " "),
        f"Gross nominal USD monthly total return of a reconstructed {strategy.kind.value.replace('_', ' ')} strategy.",
        Measurement.TOTAL_RETURN, Unit.FRACTION, Frequency.MONTHLY, Timing.CALENDAR_PERIOD, links, strategy.currency,
        Adjustments(price_basis=PriceBasis.NOMINAL, cost_basis=CostBasis.GROSS, distributions=Distributions.INCLUDED),
        strategy.methodology, _LIMITATION,
    )
    observations = tuple(
        Observation(strategy.revision.id, Period(row.month, month_boundary(row.month, 1)), row.value,
                    (MissingReason.REJECTED if row.issue is ReturnIssue.NUMERICAL else MissingReason.UNAVAILABLE)
                    if row.value is None else None, Quality.RECONSTRUCTED if row.value is not None else None,
                    boundary.observed_on if boundary.observed_on and boundary.observed_on >= row.month else None,
                    artifact_content_id=boundary.artifact_id)
        for row, boundary in zip(rows, calendar.boundaries[1:], strict=True)
    )
    return NormalizedSeries(definition, observations, Normalization(PIPELINE, inputs=parents), artifacts)


def reconstruct(source, plan: ReconstructionPlan):
    """Build exact returns and evidence in memory from the verified source dependency subset."""
    source = replace(source, series=tuple(item for item in source.series
                                         if item.definition.revision.id in CURVE_SERIES_IDS))
    history = FedCurveHistory(source)
    if not source.assess_usage(DataUse.RETAIN_NORMALIZED_OBSERVATIONS).explicitly_permitted:
        raise HistoricalDataError("source evidence requires explicit permission for normalized research retention")
    calendar, curves = _build_calendar(history, plan, source.release.created_at)
    parents = tuple(item.reference for item in source.series)
    links = tuple(sorted({link for item in source.series for link in item.definition.sources},
                         key=lambda link: (link.source.id, link.source.version, link.source_series_id)))
    artifacts = tuple(sorted({artifact for item in source.series for artifact in item.artifacts},
                             key=lambda artifact: artifact.content_id))
    individual = sorted((s for s in plan.strategies if s.kind is not StrategyKind.PORTFOLIO), key=lambda s: s.revision.id)
    portfolios = sorted((s for s in plan.strategies if s.kind is StrategyKind.PORTFOLIO), key=lambda s: s.revision.id)
    normalized, evidence, par = [], [], {}
    for strategy in (*individual, *portfolios):
        components = tuple(par[year] for year in strategy.maturities) if strategy.kind is StrategyKind.PORTFOLIO else ()
        component_refs = tuple(item.reference for item in components)
        rows = tuple(_portfolio_rows(components) if components else _individual_rows(strategy, calendar, curves))
        series = _build_series(strategy, rows, component_refs or parents, links, artifacts, calendar)
        record = StrategyEvidence(strategy, strategy.methodology, series.reference, component_refs,
                                  strategy_coverage(series, rows), rows)
        normalized.append(series)
        evidence.append(record)
        if strategy.kind is StrategyKind.PAR:
            par[strategy.maturities[0]] = record
    manifest = ReconstructionEvidence(ReleaseReference(source.release.revision, source.release.content_id), parents,
                                      tuple(item.content_id for item in artifacts), calendar, tuple(evidence))
    return manifest, tuple(normalized)


def resolve_release(store, content_id):
    for reference in store.list_releases():
        if reference.content_id == content_id:
            return reference
    raise HistoricalDataError(f"exact historical release {content_id} is unavailable in {store.root}")


def publish_reconstruction(store: HistoricalStore, reference: ReleaseReference, plan: ReconstructionPlan = ReconstructionPlan()):
    source = store.load_release(reference.revision, expected_content_id=reference.content_id, series_ids=CURVE_SERIES_IDS)
    evidence, series = reconstruct(source, plan)
    identity = evidence.content_id
    revision = Revision(COLLECTION, identity)
    release = DatasetRelease(revision, datetime.now(timezone.utc).isoformat(), tuple(item.reference for item in series),
                             source.release.sources, permissions=source.release.permissions, limitations=_LIMITATION)
    prior = next((item for item in store.list_releases() if item.revision == revision), None)
    if prior:
        accepted, _ = load_reconstruction(store, prior)
        if replace(release, created_at=accepted.release.created_at) != accepted.release:
            raise HistoricalDataError("existing analytical release differs from the reconstructed definitions")
        return prior, evidence
    store._put(store._path("reconstructions", identity), evidence.to_json().encode("utf-8"))
    try:
        return store.save_release(release, series=series), evidence
    except HistoricalDataError:
        # Concurrent identical runs can differ in their receipt timestamp.
        prior = next((item for item in store.list_releases() if item.revision == revision), None)
        if prior:
            accepted, _ = load_reconstruction(store, prior)
            if replace(release, created_at=accepted.release.created_at) == accepted.release:
                return prior, evidence
        raise


def load_reconstruction(store: HistoricalStore, reference: ReleaseReference):
    if reference.revision.id != COLLECTION:
        raise HistoricalDataError("expected an exact Treasury reconstruction release")
    dataset = store.load_release(reference.revision, expected_content_id=reference.content_id)
    key = reference.revision.version
    evidence = store._record(store._path("reconstructions", key), ReconstructionEvidence, key)
    source = store.load_release(evidence.source_release.revision, expected_content_id=evidence.source_release.content_id,
                                series_ids=(CURVE_SERIES_IDS[0],))
    if (set(dataset.release.series) != {item.reference for item in evidence.strategies}
            or set(evidence.source_series) != {item for item in source.release.series
                                               if item.revision.id in CURVE_SERIES_IDS}
            or dataset.release.permissions != source.release.permissions):
        raise HistoricalDataError("reconstruction evidence disagrees with exact release dependencies")
    catalog = {series.reference: series for series in dataset.series}
    for item in evidence.strategies:
        series = catalog[item.reference]
        if (set(series.normalization.inputs) != set(item.components or evidence.source_series)
                or {artifact.content_id for artifact in series.artifacts} != set(evidence.artifact_ids)
                or len(series.observations) != len(evidence.calendar.boundaries) - 1
                or tuple((row.period.start_on, row.value) for row in series.observations)
                != tuple((row.month, row.value) for row in item.observations)):
            raise HistoricalDataError("reconstruction evidence differs from its normalized series")
    return dataset, evidence
