"""Inspect calendar coverage and compatibility without filling missing data."""

from dataclasses import dataclass

from moneylab.domain.values import currency_code, distinct_ids, identifier

from ._records import HistoricalDataError
from .series import Frequency, Measurement, NormalizedSeries, Period, SeriesDefinition, Timing, Unit


def _segments(periods):
    segments = []
    for period in periods:
        if segments and segments[-1].end_before == period.start_on:
            segments[-1] = Period(segments[-1].start_on, period.end_before)
        else:
            segments.append(period)
    return tuple(segments)


@dataclass(frozen=True, slots=True)
class SeriesCoverage:
    definition: SeriesDefinition
    first_period: Period | None
    last_period: Period | None
    first_usable: Period | None
    last_usable: Period | None
    observation_count: int
    explicit_missing_count: int
    gaps: tuple[Period, ...]
    usable_segments: tuple[Period, ...]


def inspect_coverage(series: NormalizedSeries) -> SeriesCoverage:
    periods = tuple(item.period for item in series.observations)
    usable = tuple(item.period for item in series.observations if item.value is not None)
    gaps = tuple(Period(before.end_before, after.start_on) for before, after in zip(periods, periods[1:])
                 if before.end_before < after.start_on)
    return SeriesCoverage(
        series.definition, periods[0] if periods else None, periods[-1] if periods else None,
        usable[0] if usable else None, usable[-1] if usable else None,
        len(periods), len(periods) - len(usable), gaps, _segments(usable),
    )


@dataclass(frozen=True, slots=True)
class SeriesRequirement:
    series_id: str
    measurement: Measurement
    unit: Unit
    frequency: Frequency
    timing: Timing
    currency: str | None

    def __post_init__(self):
        identifier(self.series_id)
        for value, expected in ((self.measurement, Measurement), (self.unit, Unit),
                                (self.frequency, Frequency), (self.timing, Timing)):
            if not isinstance(value, expected):
                raise HistoricalDataError(f"expected an explicit selection {expected.__name__}")
        if self.currency is not None:
            currency_code(self.currency)


def selection_mismatches(series, requirements) -> tuple[str, ...]:
    """Check caller-declared roles for selected series without converting data."""
    catalog = {item.definition.revision.id: item.definition for item in series}
    issues = []
    for expected in requirements:
        found = catalog.get(expected.series_id)
        if found is None:
            issues.append(f"{expected.series_id}: series is missing")
            continue
        for field in ("measurement", "unit", "frequency", "timing", "currency"):
            actual, required = getattr(found, field), getattr(expected, field)
            if actual != required:
                issues.append(f"{expected.series_id}: {field} is {actual}, expected {required}")
    return tuple(issues)


@dataclass(frozen=True, slots=True)
class CommonCoverage:
    frequency: Frequency
    nominal_window: Period | None
    complete_segments: tuple[Period, ...]
    usable_period_count: int
    series: tuple[SeriesCoverage, ...]


def common_coverage(series) -> CommonCoverage:
    """Intersect existing usable periods on a shared calendar without resampling."""
    selected = tuple(series)
    if not selected or any(not isinstance(item, NormalizedSeries) for item in selected):
        raise HistoricalDataError("select one or more normalized historical series")
    distinct_ids(item.definition.revision.id for item in selected)
    frequency = selected[0].definition.frequency
    if any(item.definition.frequency is not frequency for item in selected):
        raise HistoricalDataError("common coverage requires a shared historical frequency")
    selected = tuple(sorted(selected, key=lambda item: item.definition.revision.id))
    coverages = tuple(inspect_coverage(item) for item in selected)
    window = None
    if all(item.first_period is not None for item in coverages):
        start = max(item.first_period.start_on for item in coverages)
        end = min(item.last_period.end_before for item in coverages)
        if start < end:
            window = Period(start, end)
    usable = set.intersection(*({obs.period for obs in item.observations if obs.value is not None} for item in selected))
    return CommonCoverage(frequency, window, _segments(sorted(usable)), len(usable), coverages)
