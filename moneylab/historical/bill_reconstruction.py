"""Monthly quote-linked cash accrual and continuous held-to-maturity Treasury bill rolls."""

from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from enum import Enum
from math import expm1, fsum

from moneylab._calendar import month_boundary
from moneylab.domain.values import Revision
from moneylab.fixed_income.bills import BILL_CARRY, BILL_PRICING, Bill, BillInvestment, BillPrice, price_bill
from moneylab.fixed_income.curves import FixedIncomeError, number
from moneylab.fixed_income.treasury_returns import RETURN_PRECISION, canonical_return

from ._records import CanonicalRecord, HistoricalDataError
from .bill_quotes import BILL_COLLECTION, BILL_SOURCE, DISCOUNT, QUOTE_METHOD, TERMS, native_discount, quote_key
from .provenance import DataUse
from .releases import DatasetRelease
from .series import (
    Adjustments, CostBasis, Distributions, Frequency, Measurement, MissingReason, Normalization, NormalizedSeries,
    Observation, Period, PriceBasis, Quality, SeriesDefinition, SeriesReference, Timing, Unit,
)
from .storage import HistoricalStore, ReleaseReference
from .treasury_reconstruction import StrategyCoverage, strategy_coverage


COLLECTION = "reconstructed-treasury-bill-monthly"
DAILY_ACCRUAL = Revision("treasury-bill-quotation-linked-daily-accrual", "1")
HELD_ROLL = Revision("treasury-bill-held-to-maturity-roll", "1")
REINVESTMENT = Revision("treasury-bill-settle-then-reinvest", "1")
MONTHLY = Revision("treasury-bill-calendar-month-book-value", "1")
_DAY = timedelta(days=1)
_LIMITATION = "Hypothetical gross nominal USD cash-equivalent returns from Treasury reference quotations."


class BillFamily(str, Enum):
    DAILY_ACCRUAL = "quotation_linked_daily_accrual"
    HELD_ROLL = "held_to_maturity"


class Reinvestment(str, Enum):
    ALLOW_SAME_DAY = "allow_same_day"
    NEXT_QUOTATION_DAY = "next_quotation_day"


class MonthIssue(str, Enum):
    NO_QUOTE = "no_eligible_source_quote"
    NOT_INITIALIZED = "opening_state_not_initialized"
    STALE = "reference_quote_exceeds_freshness"
    NUMERICAL = "numerical_return"


class EventKind(str, Enum):
    PURCHASE = "purchase"
    MATURITY = "maturity"


@dataclass(frozen=True, slots=True)
class BillStrategy:
    revision: Revision
    family: BillFamily
    days: int
    currency: str = "USD"

    def __post_init__(self):
        if (not isinstance(self.revision, Revision) or not isinstance(self.family, BillFamily) or type(self.days) is not int
                or self.days not in TERMS or self.currency != "USD"):
            raise HistoricalDataError("bill strategy requires a revision, recognized family, nominal USD and 28, 91 or 182 days")

    @property
    def native_id(self):
        return native_discount(self.days)

    @property
    def quote_id(self):
        return quote_key(self.native_id)

    @property
    def methodology(self) -> Revision:
        return DAILY_ACCRUAL if self.family is BillFamily.DAILY_ACCRUAL else HELD_ROLL


DEFAULT_STRATEGIES = tuple(
    BillStrategy(Revision(f"treasury-bill-{label}-{days // 7}w", "1"), family, days)
    for family, label in ((BillFamily.DAILY_ACCRUAL, "accrual"), (BillFamily.HELD_ROLL, "held")) for days in TERMS
)


@dataclass(frozen=True, slots=True)
class BillPlan:
    strategies: tuple[BillStrategy, ...] = DEFAULT_STRATEGIES
    first_month: date | None = None
    last_month: date | None = None
    as_of: date | None = None
    max_lag_days: int = 7
    reinvestment: Reinvestment = Reinvestment.ALLOW_SAME_DAY

    def __post_init__(self):
        for item in (self.first_month, self.last_month):
            if item is not None and (type(item) is not date or item.day != 1):
                raise HistoricalDataError("bill history range requires first-of-month dates")
        if self.as_of is not None and type(self.as_of) is not date:
            raise HistoricalDataError("as-of must be a calendar date")
        if type(self.max_lag_days) is not int or self.max_lag_days < 0 or not isinstance(self.reinvestment, Reinvestment):
            raise HistoricalDataError("bill history requires explicit freshness and reinvestment policies")
        if (type(self.strategies) is not tuple or not self.strategies
                or any(not isinstance(item, BillStrategy) for item in self.strategies)
                or len({item.revision.id for item in self.strategies}) != len(self.strategies)):
            raise HistoricalDataError("select distinct immutable bill strategies")


@dataclass(frozen=True, slots=True)
class QuoteInterval:
    start_on: date
    end_before: date
    quote_on: date | None
    issue: MonthIssue | None


@dataclass(frozen=True, slots=True)
class WealthState:
    on: date
    cash: float
    carrying: float
    invested_on: date | None
    initialized: bool

    @property
    def value(self) -> float:
        return self.cash + self.carrying


@dataclass(frozen=True, slots=True)
class BillEvent:
    day: date
    kind: EventKind
    invested_on: date
    amount: float
    investment: BillInvestment | None = None
    quote_artifact: str | None = None
    idle_days: int = 0


@dataclass(frozen=True, slots=True)
class BillMonth:
    month: date
    value: Decimal | None
    issue: MonthIssue | None
    quote_intervals: tuple[QuoteInterval, ...]
    log_growth: float | None = None
    opening: WealthState | None = None
    closing: WealthState | None = None
    cash_days: int = 0


@dataclass(frozen=True, slots=True)
class RollDiagnostics:
    first_purchase: date | None
    purchases: int
    maturities: int
    delayed_reinvestments: int
    cash_days: int
    longest_delay_days: int
    pending_cash_days: int
    months_with_maturities: int
    months_with_carry_in: int


@dataclass(frozen=True, slots=True)
class BillStrategyEvidence:
    strategy: BillStrategy
    methodology: Revision
    quote_series: SeriesReference
    reference: SeriesReference
    coverage: StrategyCoverage
    months: tuple[BillMonth, ...]
    events: tuple[BillEvent, ...]
    roll: RollDiagnostics | None


@dataclass(frozen=True, slots=True)
class BillEvidence(CanonicalRecord):
    source: ReleaseReference
    artifact_ids: tuple[str, ...]
    strategies: tuple[BillStrategyEvidence, ...]
    max_lag_days: int
    reinvestment: Reinvestment
    quote_methodology: Revision = QUOTE_METHOD
    pricing: Revision = BILL_PRICING
    daily_accrual: Revision = DAILY_ACCRUAL
    carrying: Revision = BILL_CARRY
    reinvestment_methodology: Revision = REINVESTMENT
    monthly: Revision = MONTHLY
    return_representation: Revision = RETURN_PRECISION


def _days(begin, end):
    day = begin
    while day < end:
        yield day
        day += _DAY


def _months(begin, end):
    month = begin
    while month < end:
        following = month_boundary(month, 1)
        yield month, following
        month = following


def _bounds(source, plan):
    earliest = min(item.observations[0].period.start_on for item in source.series if item.observations)
    latest = max(item.observations[-1].period.start_on for item in source.series if item.observations)
    as_of = plan.as_of or date.fromisoformat(source.release.created_at[:10])
    # A fresh quote can govern the final overnight/weekend intervals of an otherwise completed month.
    source_month = month_boundary(latest, 0)
    if (month_boundary(source_month, 1) - _DAY - latest).days > plan.max_lag_days:
        source_month = month_boundary(source_month, -1)
    supported_last = min(source_month, month_boundary(as_of, -1))
    begin = plan.first_month or month_boundary(earliest, 0)
    last = plan.last_month or supported_last
    if begin < month_boundary(earliest, 0) or not begin <= last <= supported_last:
        raise HistoricalDataError("bill return months must lie within the completed local source horizon")
    return begin, month_boundary(last, 1)


def _daily_quotes(series, strategy, end):
    definition = series.definition
    if (definition.measurement is not DISCOUNT or definition.unit is not Unit.FRACTION
            or definition.frequency is not Frequency.DAILY or definition.timing is not Timing.POINT_IN_TIME
            or definition.currency != strategy.currency or definition.adjustments.price_basis is not PriceBasis.NOMINAL
            or definition.construction != QUOTE_METHOD or len(definition.sources) != 1
            or definition.sources[0].source != BILL_SOURCE or definition.sources[0].source_series_id != strategy.native_id):
        raise HistoricalDataError("exact bill series does not have the required original nominal bank-discount convention")
    rates = {}
    for row in series.observations:
        if row.source_on is None or row.artifact_content_id is None:
            raise HistoricalDataError("daily bill quotations require the dated scoped artifact")
        if row.value is None or row.source_on > end:
            continue
        try:
            quote = price_bill(Bill.for_term(strategy.currency, 1., row.source_on, strategy.days, row.value))
        except FixedIncomeError as exc:
            raise HistoricalDataError(f"unusable {strategy.native_id} on {row.source_on}: {exc}") from None
        rates[row.source_on] = (quote, row.artifact_content_id)
    return rates


def _quote_days(rates, start, end, max_lag):
    earlier = max((day for day in rates if day < start), default=None)
    last = rates[earlier][0] if earlier else None
    for day in _days(start, end):
        if day in rates:
            last = rates[day][0]
        quote_on = last.bill.purchased_on if last else None
        issue = MonthIssue.NO_QUOTE if quote_on is None else (
            MonthIssue.STALE if (day - quote_on).days > max_lag else None
        )
        yield day, quote_on, issue


def _append_interval(intervals, day, quote_on, issue):
    if intervals and (intervals[-1].quote_on, intervals[-1].issue) == (quote_on, issue):
        intervals[-1] = replace(intervals[-1], end_before=day + _DAY)
    else:
        intervals.append(QuoteInterval(day, day + _DAY, quote_on, issue))


def _issue(intervals):
    return next((item.issue for item in intervals if item.issue is not None), None)


def accrue_months(rates, start, end, max_lag):
    """Apply the most recent eligible quote to each date's forward overnight interval."""
    daily = iter(_quote_days(rates, start, end, max_lag))
    for month, following in _months(start, end):
        intervals = []
        for _ in _days(month, following):
            _append_interval(intervals, *next(daily))
        saved = tuple(intervals)
        issue = _issue(saved)
        if issue is not None:
            yield BillMonth(month, None, issue, saved)
            continue
        growth = fsum(rates[i.quote_on][0].daily_log_growth * (i.end_before - i.start_on).days for i in saved)
        try:
            value = canonical_return(expm1(growth))
        except (FixedIncomeError, OverflowError):
            yield BillMonth(month, None, MonthIssue.NUMERICAL, saved, growth)
        else:
            yield BillMonth(month, value, None, saved, growth)


def held_months(rates, start, end, max_lag, reinvestment):
    """Warm up from source inception and replay settlement before any same-day purchase."""
    beginning = min(start, min(rates, default=start))
    cash, holding, settled_on, started_on = 1., None, None, None
    events, boundaries, quote_months, cash_months = [], {}, {}, {}
    for day, quote_on, issue in _quote_days(rates, beginning, end + _DAY, max_lag):
        if holding is not None and day == holding.quote.bill.matures_on:
            cash = holding.face
            events.append(BillEvent(day, EventKind.MATURITY, holding.quote.bill.purchased_on, cash))
            holding, settled_on = None, day
        if holding is None and day in rates and (day != settled_on or reinvestment is Reinvestment.ALLOW_SAME_DAY):
            quote, artifact = rates[day]
            holding = BillInvestment.buy(quote, cash)
            idle_days = (day - settled_on).days if settled_on else 0
            events.append(BillEvent(day, EventKind.PURCHASE, day, cash, holding, artifact, idle_days))
            started_on = started_on or day
            cash, settled_on = 0., None
        if day < start:
            continue
        month = month_boundary(day, 0)
        if day == month:
            boundaries[day] = WealthState(day, cash, holding.carrying_value(day) if holding else 0.,
                                          holding.quote.bill.purchased_on if holding else None, started_on is not None)
        if day < end:
            _append_interval(quote_months.setdefault(month, []), day, quote_on, issue)
            if started_on is not None and holding is None:
                cash_months[month] = cash_months.get(month, 0) + 1

    results = []
    for month, following in _months(start, end):
        opening, closing = boundaries[month], boundaries[following]
        spans = tuple(quote_months[month])
        issue = _issue(spans) if opening.initialized else MonthIssue.NOT_INITIALIZED
        value = None
        if not issue:
            try:
                value = canonical_return(number(closing.value / opening.value - 1, "monthly holding return"))
            except (FixedIncomeError, ZeroDivisionError):
                issue = MonthIssue.NUMERICAL
        results.append(BillMonth(month, value, issue, spans, opening=opening, closing=closing,
                                 cash_days=cash_months.get(month, 0)))
    purchases = tuple(event for event in events if event.kind is EventKind.PURCHASE)
    maturities = tuple(event for event in events if event.kind is EventKind.MATURITY)
    delays = tuple(event.idle_days for event in purchases if event.idle_days)
    pending = (end - settled_on).days if settled_on is not None else 0
    diagnostics = RollDiagnostics(
        started_on, len(purchases), len(maturities), len(delays), sum(delays) + pending,
        max((*delays, pending)), pending,
        len({month_boundary(event.day, 0) for event in maturities if start <= event.day < end}),
        sum(row.opening.invested_on is not None and row.opening.invested_on < row.month for row in results),
    )
    return tuple(results), tuple(events), diagnostics


def _normalized(strategy, months, parent):
    definition = SeriesDefinition(
        strategy.revision, f"{strategy.days}-day Treasury bill {strategy.family.value.replace('_', ' ')}",
        _LIMITATION, Measurement.TOTAL_RETURN, Unit.FRACTION, Frequency.MONTHLY, Timing.CALENDAR_PERIOD,
        parent.definition.sources, strategy.currency,
        Adjustments(price_basis=PriceBasis.NOMINAL, cost_basis=CostBasis.GROSS, distributions=Distributions.INCLUDED),
        strategy.methodology, _LIMITATION,
    )
    rows = tuple(Observation(strategy.revision.id, Period(item.month, month_boundary(item.month, 1)), item.value,
                             (MissingReason.REJECTED if item.issue is MonthIssue.NUMERICAL else MissingReason.UNAVAILABLE)
                             if item.value is None else None, Quality.RECONSTRUCTED if item.value is not None else None)
                 for item in months)
    return NormalizedSeries(definition, rows, Normalization(MONTHLY, inputs=(parent.reference,)), parent.artifacts)


def reconstruct_bills(source, plan=BillPlan()):
    selected = {strategy.quote_id for strategy in plan.strategies}
    dataset = replace(source, series=tuple(item for item in source.series if item.definition.revision.id in selected))
    parent = {item.definition.revision.id: item for item in dataset.series}
    if (source.release.revision.id != BILL_COLLECTION or set(parent) != selected
            or {item.reference for item in parent.values()} - set(source.release.series)):
        raise HistoricalDataError("bill reconstruction requires the exact selected Treasury quotation series")
    if any(not dataset.assess_usage(use).explicitly_permitted
           for use in (DataUse.INTERNAL_RESEARCH, DataUse.RETAIN_NORMALIZED_OBSERVATIONS)):
        raise HistoricalDataError("bill reconstruction requires permission for personal research and normalized retention")
    if any(not item.observations for item in parent.values()):
        raise HistoricalDataError("selected quotation series must include a publication calendar")
    start, end = _bounds(dataset, plan)
    rates_by_key, histories, details = {}, [], []
    for strategy in sorted(plan.strategies, key=lambda item: item.revision.id):
        quotes = parent[strategy.quote_id]
        if strategy.quote_id not in rates_by_key:
            rates_by_key[strategy.quote_id] = _daily_quotes(quotes, strategy, end)
        rates = rates_by_key[strategy.quote_id]
        if strategy.family is BillFamily.DAILY_ACCRUAL:
            months, events, roll = tuple(accrue_months(rates, start, end, plan.max_lag_days)), (), None
        else:
            months, events, roll = held_months(rates, start, end, plan.max_lag_days, plan.reinvestment)
        normalized = _normalized(strategy, months, quotes)
        histories.append(normalized)
        details.append(BillStrategyEvidence(strategy, strategy.methodology, quotes.reference, normalized.reference,
                                            strategy_coverage(normalized, months), months, events, roll))
    artifacts = tuple(sorted({a.content_id for item in parent.values() for a in item.artifacts}))
    return BillEvidence(ReleaseReference(source.release.revision, source.release.content_id), artifacts,
                        tuple(details), plan.max_lag_days, plan.reinvestment), tuple(histories)


def load_bill_reconstruction(store: HistoricalStore, reference: ReleaseReference):
    if reference.revision.id != COLLECTION:
        raise HistoricalDataError("expected an exact reconstructed bill release")
    dataset = store.load_release(reference.revision, expected_content_id=reference.content_id)
    key = reference.revision.version
    evidence = store._record(store._path("reconstructions", key), BillEvidence, key)
    source = store.load_release(evidence.source.revision, expected_content_id=evidence.source.content_id,
                                series_ids=tuple(sorted({record.quote_series.revision.id for record in evidence.strategies})))
    outputs = {series.reference: series for series in dataset.series}
    if (set(outputs) != {record.reference for record in evidence.strategies}
            or {series.reference for series in source.series} != {record.quote_series for record in evidence.strategies}
            or {a.content_id for item in source.series for a in item.artifacts} != set(evidence.artifact_ids)
            or source.release.permissions != dataset.release.permissions):
        raise HistoricalDataError("bill reconstruction evidence disagrees with the exact release dependencies")
    for record in evidence.strategies:
        output = outputs[record.reference]
        if (output.normalization.inputs != (record.quote_series,)
                or tuple((row.period.start_on, row.value) for row in output.observations)
                != tuple((row.month, row.value) for row in record.months)):
            raise HistoricalDataError("bill reconstruction evidence differs from the normalized returns")
    return dataset, evidence


def publish_bill_reconstruction(store: HistoricalStore, reference: ReleaseReference, plan=BillPlan()):
    source = store.load_release(reference.revision, expected_content_id=reference.content_id,
                                series_ids=tuple(sorted({item.quote_id for item in plan.strategies})))
    evidence, series = reconstruct_bills(source, plan)
    key = evidence.content_id
    revision = Revision(COLLECTION, key)
    release = DatasetRelease(revision, datetime.now(timezone.utc).isoformat(), tuple(item.reference for item in series),
                             source.release.sources, permissions=source.release.permissions, limitations=_LIMITATION)
    store._put(store._path("reconstructions", key), evidence.to_json().encode("utf-8"))
    prior = next((item for item in store.list_releases() if item.revision == revision), None)
    if prior is None:
        try:
            return store.save_release(release, series=series), evidence
        except HistoricalDataError:
            prior = next((item for item in store.list_releases() if item.revision == revision), None)
            if prior is None:
                raise
    accepted, _ = load_bill_reconstruction(store, prior)
    if replace(release, created_at=accepted.release.created_at) != accepted.release:
        raise HistoricalDataError("existing bill release differs from the reconstructed analytical evidence")
    return prior, evidence
