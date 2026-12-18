"""Verified collections, two calendar axes and deterministic historical windows."""

from dataclasses import dataclass
from datetime import date

from moneylab._calendar import month_boundary
from moneylab.domain.values import Revision, distinct_records
from moneylab.economics import EconomicMonth, EconomicObservation, EconomicPath, EconomicSeries, PathMetadata, SeriesKind
from moneylab.economics.paths import MAX_GENERATION_MONTHS
from moneylab.historical._records import CanonicalRecord, HistoricalDataError, require_digest
from moneylab.historical.research_catalog import CANDIDATES, Recipe, Universe
from moneylab.historical.research_collections import Panel, bind, months, resolve_all

from .requirements import Binding, INFLATION


METHOD = Revision("retrospective-historical-calendar-path", "1")
CPI = "bls-cpi-inflation-unadjusted"


def definition(stores, roles, choices, *, pins=None):
    """Require an explicit compatible investment selection. Only CPI has an approved default."""
    roles = set(roles)
    choices = dict(choices)
    if INFLATION in roles:
        choices.setdefault(INFLATION, CPI)
    if roles != choices.keys() or not roles:
        raise HistoricalDataError(f"expected historical roles {sorted(roles)}, missing {sorted(roles - choices.keys())}, "
                                  f"extra {sorted(choices.keys() - roles)}")
    for role, key in choices.items():
        candidate = CANDIDATES.get(key)
        if candidate is None or (candidate.exposure or INFLATION) != role:
            raise HistoricalDataError(f"{role}: incompatible or unreviewed series {key}")
    recipe = Recipe(Universe.REPLAY, "One historical series per required economic role.", tuple(sorted(choices.values())))
    return bind(stores, "historical-replay", recipe=recipe, pins=pins)


def for_plan(stores, plan, choices, *, pins=None):
    needs = plan.requirements()
    return definition(stores, (b.role for b in needs.bindings), choices, pins=pins)


def _boundary(day):
    if type(day) is not date or day.day != 1:
        raise ValueError("expected a first-of-month date")


def _check(start, horizon, match):
    _boundary(start)
    if type(horizon) is not int or not 1 <= horizon <= MAX_GENERATION_MONTHS:
        raise ValueError(f"horizon requires 1 to {MAX_GENERATION_MONTHS} whole months")
    if type(match) is not bool:
        raise ValueError("expected a boolean calendar matching choice")
    month_boundary(start, horizon)


@dataclass(frozen=True, slots=True)
class Window(CanonicalRecord):
    collection_id: str
    historical_start: date
    financial_start: date
    horizon: int
    match_month: bool = False

    def __post_init__(self):
        require_digest(self.collection_id)
        _check(self.financial_start, self.horizon, self.match_month)
        _boundary(self.historical_start)
        month_boundary(self.historical_start, self.horizon)
        if self.match_month and self.financial_start.month != self.historical_start.month:
            raise ValueError("historical start fails calendar matching")

    @property
    def historical_end(self):
        return month_boundary(self.historical_start, self.horizon)

    @property
    def financial_end(self):
        return month_boundary(self.financial_start, self.horizon)

    def correspondence(self, offset):
        if type(offset) is not int or not 0 <= offset < self.horizon:
            raise ValueError("expected an elapsed month within this window")
        return month_boundary(self.financial_start, offset), month_boundary(self.historical_start, offset)


@dataclass(frozen=True, slots=True)
class PathSource(CanonicalRecord):
    window: Window
    bindings: tuple[Binding, ...]
    methodology: Revision = METHOD

    def __post_init__(self):
        if self.methodology != METHOD:
            raise ValueError("unsupported historical methodology")
        object.__setattr__(self, "bindings", distinct_records(self.bindings, Binding, key=lambda b: b.series_id))


@dataclass(frozen=True, slots=True)
class SelectionResult(CanonicalRecord):
    collection_id: str
    financial_start: date
    horizon: int
    windows: tuple[Window, ...]
    rejected: tuple[tuple[date, str], ...]
    stride: int
    match_month: bool
    rolling: bool
    coverage_note: str | None

    @property
    def requested(self):
        return len(self.windows) + len(self.rejected)


@dataclass(frozen=True, slots=True, init=False)
class History:
    """Only the store verifier supplies a panel. Keep it private and share across windows."""

    _panel: Panel

    def __init__(self):
        raise TypeError("use histories() with exact definitions and local stores")

    @property
    def manifest(self):
        return self._panel.manifest

    @property
    def roles(self):
        return tuple(m.mapping.exposure or INFLATION for m in self.manifest.definition.members)

    def _locate(self, start, horizon):
        end = month_boundary(start, horizon)
        for i, segment in enumerate(self.manifest.segments):
            if segment.start_on <= start and segment.end_before >= end:
                offset = (start.year - segment.start_on.year) * 12 + start.month - segment.start_on.month
                return i, offset
        blockers = []
        for role, h in zip(self.roles, self.manifest.histories):
            if not any(s.start_on <= start and s.end_before >= end for s in h.usable_segments):
                gaps = [str(g.period.start_on) for g in h.gaps
                        if start < g.period.end_before and end > g.period.start_on]
                blockers.append(f"{role} ({h.series_id}) gaps {gaps} available {h.usable_segments}")
        longest = self.manifest.longest
        raise HistoricalDataError(f"{start} to {end} unavailable, longest complete horizon "
                                  f"{months(longest) if longest else 0} months. " + " | ".join(blockers))

    def window(self, start, financial_start, horizon, *, match_month=False):
        window = Window(self.manifest.content_id, start, financial_start, horizon, match_month)
        self._locate(start, horizon)
        return window

    def select(self, financial_start, horizon, *, starts=None, stride=1, match_month=False):
        """Stride starts at each segment's first month. Apply month matching after striding."""
        _check(financial_start, horizon, match_month)
        if type(stride) is not int or stride <= 0:
            raise ValueError("stride requires positive whole months")
        rolling = starts is None
        if rolling:
            starts = (month_boundary(s.start_on, i) for s in self.manifest.segments
                      for i in range(0, months(s) - horizon + 1, stride))
        else:
            starts = tuple(starts)
            for start in starts:
                _boundary(start)
            if not starts or len(set(starts)) != len(starts) or stride != 1:
                raise ValueError("explicit starts must be nonempty and distinct without a rolling stride")
            starts = sorted(starts)
        accepted, rejected = [], []
        for start in starts:
            if match_month and start.month != financial_start.month:
                if not rolling:
                    rejected.append((start, "calendar month mismatch"))
                continue
            try:
                accepted.append(self.window(start, financial_start, horizon, match_month=match_month))
            except HistoricalDataError as exc:
                rejected.append((start, str(exc)))
        note = None
        if not accepted:
            longest = self.manifest.longest
            limits = " | ".join(f"{role} ({h.series_id}) {h.usable_segments}"
                                for role, h in zip(self.roles, self.manifest.histories))
            note = (f"No eligible starts for {horizon} months with these filters. "
                    f"Longest complete segment {months(longest) if longest else 0} months. {limits}")
        return SelectionResult(self.manifest.content_id, financial_start, horizon, tuple(accepted),
                               tuple(rejected), stride, match_month, rolling, note)

    def source(self, window, bindings=None):
        if window.collection_id != self.manifest.content_id:
            raise HistoricalDataError("window belongs to a different collection or vintage")
        if bindings is None:
            bindings = tuple(Binding(role, role) for role in self.roles)
        source = PathSource(window, bindings)
        if {b.role for b in source.bindings} != set(self.roles):
            raise HistoricalDataError(f"exact historical bindings required for {sorted(self.roles)}")
        return source

    def path(self, window, bindings=None):
        source = self.source(window, bindings)
        index, offset = self._locate(window.historical_start, window.horizon)
        rows = self._panel.blocks[index][offset:offset + window.horizon]
        columns = [(b.series_id, self.roles.index(b.role)) for b in source.bindings]
        series = tuple(EconomicSeries(b.series_id, SeriesKind.INFLATION if b.role == INFLATION
                                      else SeriesKind.INVESTMENT_RETURN) for b in source.bindings)
        realized = []
        for i in range(window.horizon):
            financial, historical = window.correspondence(i)
            row = rows[i]
            if row.month != historical:
                raise HistoricalDataError(f"unexpected reference month at {historical}")
            observations = tuple(EconomicObservation(key, row.values[column]) for key, column in columns)
            realized.append(EconomicMonth(financial, month_boundary(financial, 1), observations))
        metadata = PathMetadata(METHOD, Revision("historical-path-source", source.content_id))
        return EconomicPath(series, tuple(realized), metadata)


def histories(stores, definitions) -> tuple[History, ...]:
    definitions = tuple(definitions)
    if any(d.universe in (Universe.CASH, Universe.TREASURY) for d in definitions):
        raise HistoricalDataError("choose one explicit mapping per exposure before replaying a comparison")
    result = []
    for panel in resolve_all(stores, definitions):
        history = object.__new__(History)
        object.__setattr__(history, "_panel", panel)
        result.append(history)
    return tuple(result)
