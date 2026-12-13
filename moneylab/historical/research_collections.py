"""Exact local research panels. Only complete calendar months enter a segment."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from moneylab._calendar import month_boundary
from moneylab.domain.values import Revision
from moneylab.fixed_income.treasury_returns import DEFAULT_STRATEGIES, StrategyKind

from . import bill_reconstruction as bills
from . import treasury_reconstruction as bonds
from ._records import CanonicalRecord, HistoricalDataError
from .bill_quotes import BILL_COLLECTION
from .coverage import SeriesRequirement, common_coverage, inspect_coverage, selection_mismatches
from .fed_curve_contract import FED_COLLECTION, PARAMETERS, ZERO_COLUMNS
from .funds import FUNDS
from .imports import derive_index_changes
from .investment_returns import derive_market_total_return
from .provenance import DataUse, PermissionFinding, PermissionStatus, assess_findings
from .research_catalog import (
    CANDIDATES, PINS, RECIPES, CollectionDefinition, Recipe, Selection, Valuation,
)
from .series import Period, Seasonality
from .storage import HistoricalStore, ReleaseReference


def months(period: Period) -> int:
    a, b = period.start_on, period.end_before
    return (b.year - a.year) * 12 + b.month - a.month


@dataclass(frozen=True, slots=True)
class UseStatus:
    use: DataUse
    status: PermissionStatus


@dataclass(frozen=True, slots=True)
class Gap:
    period: Period
    reason: str


@dataclass(frozen=True, slots=True)
class History:
    series_id: str
    meaning: str
    limitations: tuple[str, ...]
    source_release: ReleaseReference
    permissions: tuple[UseStatus, ...]
    nominal: Period | None
    usable_segments: tuple[Period, ...]
    explicit_missing: int
    gaps: tuple[Gap, ...]


@dataclass(frozen=True, slots=True)
class ResolvedCollection(CanonicalRecord):
    definition: CollectionDefinition
    histories: tuple[History, ...]
    nominal: Period | None
    segments: tuple[Period, ...]
    permissions: tuple[UseStatus, ...]

    @property
    def count(self):
        return sum(map(months, self.segments))

    @property
    def longest(self):
        return max(self.segments, key=months, default=None)

    def windows(self, years: int) -> int:
        if type(years) is not int or years < 1:
            raise HistoricalDataError("a horizon requires positive whole years")
        return sum(max(0, months(span) - 12 * years + 1) for span in self.segments)


@dataclass(frozen=True, slots=True)
class MonthlyRow:
    month: date
    values: tuple[Decimal, ...]


@dataclass(frozen=True, slots=True)
class Panel:
    """Columns follow the definition's canonical series order. Blocks never span gaps."""

    manifest: ResolvedCollection
    blocks: tuple[tuple[MonthlyRow, ...], ...]

    @property
    def columns(self):
        return tuple(m.mapping.series_id for m in self.manifest.definition.members)


def _locations(stores):
    locations = {}
    for store in stores:
        for ref in store.list_releases():
            locations.setdefault(ref.content_id, (store, ref))
    return locations


def bind(stores, name: str, *, recipe: Recipe | None = None, version="1", pins=None) -> CollectionDefinition:
    """Freeze the selected release members without consulting any mutable selection pointer."""
    if recipe is None:
        if name not in RECIPES:
            raise HistoricalDataError(f"unknown research collection {name}")
        recipe = RECIPES[name]
    locations = _locations(stores)
    pins = PINS if pins is None else pins
    members, manifests = [], {}
    for key in recipe.keys:
        if key not in CANDIDATES:
            raise HistoricalDataError(f"no reviewed monthly mapping for {key}")
        mapping = CANDIDATES[key]
        family = mapping.release_id
        role = mapping.exposure or "inflation"
        if pins.get(family) not in locations:
            raise HistoricalDataError(f"incomplete {name}, missing {role} release {family} {pins.get(family)}")
        store, ref = locations[pins[family]]
        if ref not in manifests:
            manifest = store.load_manifest(ref.revision, expected_content_id=ref.content_id)
            manifests[ref] = {s.revision.id: s for s in manifest.series}
        if key not in manifests[ref]:
            raise HistoricalDataError(f"incomplete {name}, missing {role} series {key}")
        members.append(Selection(mapping, ref, manifests[ref][key]))
    return CollectionDefinition(Revision(name, version), recipe.purpose, recipe.universe, tuple(members))


def _requirements(definition, series):
    rules = tuple(SeriesRequirement(m.mapping.series_id, m.mapping.measurement, definition.unit,
                                    definition.frequency, definition.timing, definition.currency)
                  for m in definition.members)
    issues = selection_mismatches(series, rules)
    if issues:
        raise HistoricalDataError(", ".join(issues))


def _published(mapping, item, data):
    """Validate same-publication parents as well as the label of each derived series."""
    d = item.definition
    family = mapping.release_id
    args = dict(name=d.name, meaning=d.meaning)
    if mapping.valuation is Valuation.NAV:
        fund = next(f for f in FUNDS if f.key == mapping.series_id)
        fund.require_series(item)
        return
    if not set(item.normalization.inputs) <= set(data.release.series):
        raise HistoricalDataError(f"{mapping.series_id} uses a parent outside its release")
    parents = {s.definition.revision.id: s for s in data.lineage if s.reference in item.normalization.inputs}
    if mapping.valuation is Valuation.CPI:
        native = "CUUR0000SA0" if d.adjustments.seasonality is Seasonality.UNADJUSTED else "CUSR0000SA0"
        fields = (native,)
        level = parents.get("bls-" + native.lower())
        if level is None or derive_index_changes(level, d.revision, **args) != item:
            raise HistoricalDataError("inflation differs from its exact consecutive CPI-U changes")
    elif mapping.valuation is Valuation.MARKET:
        fields = ("monthly-factors/Mkt-RF", "monthly-factors/RF")
        excess = parents.get(family + "-market-excess-return")
        rf = parents.get(family + "-risk-free-return")
        if (excess is None or rf is None
                or derive_market_total_return(excess, rf, d.revision, **args) != item):
            raise HistoricalDataError("market total differs from the exact premium plus same-publication RF")
    else:
        fields = ("monthly-factors/RF",)
        if parents:
            raise HistoricalDataError("expected published RF without transformations")
    if tuple((s.source, s.source_series_id) for s in d.sources) != tuple((Revision(family, "1"), f) for f in fields):
        raise HistoricalDataError(f"incorrect source or native field for {mapping.series_id}")


def _reconstructed(mapping, item, evidence):
    record = next(s for s in evidence.strategies if s.reference == item.reference)
    if mapping.valuation is Valuation.CURVE:
        source, fields, rows = FED_COLLECTION, PARAMETERS + ZERO_COLUMNS, record.observations
        strategy = record.strategy
        if (strategy not in DEFAULT_STRATEGIES or evidence.source_release.revision.id != source
                or evidence.methodology != bonds.PIPELINE
                or evidence.calendar.methodology != bonds.CALENDAR_METHOD or evidence.calendar.max_lag_days != 7):
            raise HistoricalDataError("unreviewed fitted-curve strategy or month-end calendar")
        if strategy.kind is StrategyKind.PORTFOLIO:
            expected = {f"treasury-par-{year}y" for year in strategy.maturities}
            if (expected != {ref.revision.id for ref in record.components}
                    or any(s.strategy not in DEFAULT_STRATEGIES for s in evidence.strategies
                           if s.reference in record.components)):
                raise HistoricalDataError("unexpected Treasury grid components")
        elif record.components:
            raise HistoricalDataError("individual Treasury strategy cannot have portfolio constituents")
    else:
        source, fields, rows = BILL_COLLECTION, (record.strategy.native_id,), record.months
        if (record.strategy not in bills.DEFAULT_STRATEGIES or evidence.source.revision.id != source
                or evidence.monthly != bills.MONTHLY
                or evidence.max_lag_days != 7 or evidence.reinvestment is not bills.Reinvestment.ALLOW_SAME_DAY):
            raise HistoricalDataError("unreviewed bill strategy or settlement rule")
    if (record.strategy.revision != item.definition.revision or record.methodology != mapping.construction
            or {(s.source, s.source_series_id) for s in item.definition.sources}
            != {(Revision(source, "1"), f) for f in fields}):
        raise HistoricalDataError("incompatible reconstruction lineage")
    return {r.month: r.issue.value for r in rows if r.issue is not None}


def _gaps(item, coverage, issues):
    result = [Gap(period, "absent") for period in coverage.gaps]
    for row in item.observations:
        if row.value is not None:
            continue
        reason = "explicit/" + row.missing.value
        if row.period.start_on in issues:
            reason += "/" + issues[row.period.start_on]
        if result and result[-1].period.end_before == row.period.start_on and result[-1].reason == reason:
            result[-1] = Gap(Period(result[-1].period.start_on, row.period.end_before), reason)
        else:
            result.append(Gap(row.period, reason))
    return tuple(sorted(result, key=lambda gap: gap.period))


def _history(selection, data, item, source, evidence):
    mapping = selection.mapping
    key = mapping.series_id
    d = item.definition
    if (item.reference != selection.series or d.adjustments != mapping.adjustments
            or d.construction != mapping.construction or item.normalization.methodology != mapping.normalization
            or item.normalization.csv is not None or not item.artifacts):
        raise HistoricalDataError(f"unexpected identity, basis, cost, or construction for {key}")
    if evidence is None:
        _published(mapping, item, data)
        issues = {}
    else:
        issues = _reconstructed(mapping, item, evidence)
    rights = tuple(UseStatus(use, data.assess_usage(use, series_ids=(key,)).status) for use in DataUse)
    if any(r.status is not PermissionStatus.PERMITTED for r in rights if r.use in
           (DataUse.INTERNAL_RESEARCH, DataUse.RETAIN_NORMALIZED_OBSERVATIONS)):
        raise HistoricalDataError(f"{key} lacks explicit internal research or normalized retention permission")
    coverage = inspect_coverage(item)
    limits = tuple(dict.fromkeys(text for text in (d.limitations, item.limitations, data.release.limitations) if text))
    nominal = Period(coverage.first_period.start_on, coverage.last_period.end_before) if coverage.first_period else None
    return History(key, d.meaning, limits, source, rights, nominal, coverage.usable_segments,
                   coverage.explicit_missing_count, _gaps(item, coverage, issues))


def _load(store, ref, selected):
    """Use the reconstruction loaders to verify the exact upstream release and its inherited restrictions."""
    if ref.revision.id == bonds.COLLECTION:
        data, evidence = bonds.load_reconstruction(store, ref)
        source = evidence.source_release
    elif ref.revision.id == bills.COLLECTION:
        data, evidence = bills.load_bill_reconstruction(store, ref)
        source = evidence.source
    else:
        data = store.load_release(ref.revision, expected_content_id=ref.content_id,
                                  series_ids=tuple(sorted({m.mapping.series_id for m in selected})))
        evidence, source = None, ref
    series = {s.reference: s for s in data.series}
    for member in selected:
        if member.series not in series:
            raise HistoricalDataError(f"wrong series reference for {member.mapping.series_id}")
        item = series[member.series]
        yield member, (item, _history(member, data, item, source, evidence))


def _panel(definition, verified):
    series = tuple(verified[m][0] for m in definition.members)
    histories = tuple(verified[m][1] for m in definition.members)
    _requirements(definition, series)
    coverage = common_coverage(series)
    rights = tuple(UseStatus(use, assess_findings(use, (
        PermissionFinding(h.series_id, r.status) for h in histories for r in h.permissions if r.use is use
    )).status) for use in DataUse)
    manifest = ResolvedCollection(definition, histories, coverage.nominal_window, coverage.complete_segments, rights)
    values = [{r.period.start_on: r.value for r in s.observations if r.value is not None} for s in series]
    blocks = []
    for segment in manifest.segments:
        rows = []
        for i in range(months(segment)):
            day = month_boundary(segment.start_on, i)
            rows.append(MonthlyRow(day, tuple(column[day] for column in values)))
        blocks.append(tuple(rows))
    return Panel(manifest, tuple(blocks))


def resolve_all(stores, definitions) -> tuple[Panel, ...]:
    """Verify exact dependencies once for a batch. No cross-run cache of permissions or bytes."""
    definitions = tuple(definitions)
    locations = _locations(stores)
    groups = defaultdict(set)
    for definition in definitions:
        if not isinstance(definition, CollectionDefinition):
            raise HistoricalDataError("expected a versioned collection definition")
        for m in definition.members:
            if m.release.content_id not in locations or locations[m.release.content_id][1] != m.release:
                role = m.mapping.exposure or "inflation"
                raise HistoricalDataError(f"incomplete {definition.revision.id}, missing {role} release {m.release.content_id}")
            groups[m.release].add(m)
    verified = {}
    for ref, members in groups.items():
        verified.update(_load(locations[ref.content_id][0], ref, sorted(members, key=lambda m: m.mapping.series_id)))
    return tuple(_panel(d, verified) for d in definitions)


def publish(stores, destination: HistoricalStore, definitions) -> tuple[Panel, ...]:
    """Verify the entire batch before writing any immutable, observation-free manifests."""
    panels = resolve_all(stores, definitions)
    for panel in panels:
        record = panel.manifest
        destination._put(destination._path("collections", record.content_id), record.to_json().encode("utf-8"))
    return panels


def reopen(stores, destination: HistoricalStore, content_ids) -> tuple[Panel, ...]:
    """Validate canonical manifests and re-establish eligibility and coverage from the stored evidence."""
    records = tuple(destination._record(destination._path("collections", key), ResolvedCollection, key)
                    for key in content_ids)
    panels = resolve_all(stores, (r.definition for r in records))
    if tuple(p.manifest for p in panels) != records:
        raise HistoricalDataError("stored research manifest differs from verified dependencies")
    return panels
