"""Offline CSV normalization and explicit changes from consecutive index levels."""

import csv
from dataclasses import replace
from datetime import datetime, timedelta
from decimal import Context, Decimal, InvalidOperation, ROUND_HALF_EVEN, localcontext
from io import StringIO
from pathlib import Path
import re

from moneylab.domain.values import Revision

from ._records import HistoricalDataError
from .provenance import ArtifactFormat, RawArtifact
from .series import (
    CsvSpecification, DateAnchor, Frequency, Measurement, MissingReason, Normalization, NormalizedSeries,
    Observation, Quality, SeriesDefinition, Timing, Unit, period_containing, validate_observation,
)


CSV_NORMALIZATION = Revision("explicit-historical-csv", "1")
INDEX_GROWTH = Revision("consecutive-historical-index-changes", "1")
CPI_PERIOD_CHANGE = Revision("consecutive-cpi-reference-period-changes", "1")
_DERIVATION_CONTEXT = Context(prec=80, rounding=ROUND_HALF_EVEN)
_HISTORICAL_QUANTUM = Decimal("1e-24")
_DATE_PATTERNS = {
    "%Y-%m": r"[0-9]{4}-[0-9]{2}",
    "%Y%m": r"[0-9]{6}",
    "%Y-%m-%d": r"[0-9]{4}-[0-9]{2}-[0-9]{2}",
    "%m/%d/%Y": r"[0-9]{2}/[0-9]{2}/[0-9]{4}",
    "%Y": r"[0-9]{4}",
}
_NUMBER = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")


def _require_compatible_csv(definition, specification):
    if not isinstance(definition, SeriesDefinition) or not isinstance(specification, CsvSpecification):
        raise HistoricalDataError("CSV import requires a series definition and import specification")
    if specification.target_unit is not definition.unit:
        raise HistoricalDataError("CSV target unit must match the declared series unit")
    label_frequency = {"%Y-%m": Frequency.MONTHLY, "%Y%m": Frequency.MONTHLY, "%Y": Frequency.ANNUAL}
    required = label_frequency.get(specification.date_format)
    if required is not None and (
        definition.frequency is not required or specification.date_anchor is not DateAnchor.START
        or definition.timing is Timing.POINT_IN_TIME
    ):
        raise HistoricalDataError("CSV period label requires matching frequency, first-day anchoring and period timing")


def _read_period(raw, definition, specification):
    if not re.fullmatch(_DATE_PATTERNS[specification.date_format], raw):
        raise HistoricalDataError(f"invalid date {raw!r} for format {specification.date_format}")
    try:
        day = datetime.strptime(raw, specification.date_format).date()
    except ValueError as exc:
        raise HistoricalDataError(f"invalid calendar date {raw!r}") from exc
    period = period_containing(day, definition.frequency)
    if ((specification.date_anchor is DateAnchor.START and day != period.start_on)
            or (specification.date_anchor is DateAnchor.END and day != period.end_before - timedelta(days=1))):
        raise HistoricalDataError(f"date {raw!r} does not match the declared period anchor")
    return period, day


def _read_value(raw, specification):
    if not raw and specification.blank_is_missing:
        return None, MissingReason.BLANK
    if raw in specification.missing_tokens:
        return None, MissingReason.SENTINEL
    if _NUMBER.fullmatch(raw) is None:
        raise HistoricalDataError(f"invalid numeric observation {raw!r}")
    try:
        value = Decimal(raw)
        if specification.source_unit is not specification.target_unit:
            sign, digits, exponent = value.as_tuple()
            value = Decimal((sign, digits, exponent - 2))
    except (InvalidOperation, OverflowError) as exc:
        raise HistoricalDataError(f"numeric observation outside the decimal range {raw!r}") from exc
    return value, None


def _csv_columns(reader, specification):
    if not specification.header:
        return specification.date_column, specification.value_column, None
    header = next(reader, None)
    if not header or len(header) != len(set(header)):
        raise HistoricalDataError("CSV header is missing or contains duplicate names")
    required = (specification.date_column, specification.value_column)
    missing = [name for name in required if name not in header]
    if missing:
        raise HistoricalDataError(f"missing required CSV columns: {', '.join(missing)}")
    return header.index(required[0]), header.index(required[1]), len(header)


def import_csv_bytes(
    data: bytes, definition: SeriesDefinition, artifact: RawArtifact, specification: CsvSpecification, *,
    methodology: Revision = CSV_NORMALIZATION, contributing_artifacts: tuple[RawArtifact, ...] = (),
) -> NormalizedSeries:
    """Normalize explicitly supplied bytes after checking their original artifact identity."""
    _require_compatible_csv(definition, specification)
    if not isinstance(artifact, RawArtifact) or artifact.format is not ArtifactFormat.CSV:
        raise HistoricalDataError("CSV import requires a declared CSV artifact")
    artifact.verify(data)
    if artifact.source not in {item.source for item in definition.sources}:
        raise HistoricalDataError("CSV artifact source does not match the series definition")
    try:
        content = data.decode(specification.encoding)
    except (LookupError, UnicodeError) as exc:
        raise HistoricalDataError("cannot decode CSV with the declared encoding") from exc
    reader = csv.reader(StringIO(content, newline=""), delimiter=specification.delimiter, strict=True)
    observations = {}
    artifact_id = artifact.content_id
    try:
        date_column, value_column, width = _csv_columns(reader, specification)
        for row in reader:
            line = reader.line_num
            if width is None:
                width = len(row)
            try:
                if len(row) != width or max(date_column, value_column) >= len(row):
                    raise HistoricalDataError("malformed CSV record or missing column value")
                period, day = _read_period(row[date_column].strip(), definition, specification)
                value, missing = _read_value(row[value_column].strip(), specification)
                item = Observation(definition.revision.id, period, value, missing,
                                   specification.quality if missing is None else None, day,
                                   artifact.vintage_on, artifact_id)
                previous = observations.get(period)
                if previous is not None:
                    kind = "duplicate" if item.value == previous.value and item.missing == previous.missing else "conflicting"
                    raise HistoricalDataError(f"{kind} observation for period {period.start_on}")
                validate_observation(definition, item)
            except HistoricalDataError as exc:
                raise HistoricalDataError(f"CSV row {line}: {exc}") from exc
            observations[period] = item
    except csv.Error as exc:
        raise HistoricalDataError(f"CSV row {reader.line_num}: malformed CSV: {exc}") from exc
    if not observations:
        raise HistoricalDataError("CSV contains no observation rows")
    return NormalizedSeries(definition, tuple(observations.values()), Normalization(methodology, csv=specification),
                            (artifact, *contributing_artifacts))


def import_csv(path, definition, artifact, specification, *, methodology=CSV_NORMALIZATION) -> NormalizedSeries:
    return import_csv_bytes(Path(path).read_bytes(), definition, artifact, specification, methodology=methodology)


_INDEX_CHANGES = {
    Measurement.TOTAL_RETURN_INDEX: Measurement.TOTAL_RETURN,
    Measurement.PRICE_INDEX: Measurement.PRICE_RETURN,
    Measurement.CONSUMER_PRICE_INDEX: Measurement.INFLATION,
}


def derive_index_changes(levels: NormalizedSeries, revision: Revision, *, name: str, meaning: str) -> NormalizedSeries:
    """Produce same-frequency changes dated to the period of the later level."""
    definition = levels.definition
    measurement = _INDEX_CHANGES.get(definition.measurement)
    if measurement is Measurement.INFLATION and definition.timing in {Timing.REFERENCE_PERIOD, Timing.PERIOD_AVERAGE}:
        methodology = CPI_PERIOD_CHANGE
    elif measurement is not None and definition.timing is Timing.PERIOD_END:
        methodology = INDEX_GROWTH
    else:
        raise HistoricalDataError("index changes require period-end levels or explicit CPI reference-period or average levels")
    if revision.id == definition.revision.id:
        raise HistoricalDataError("derived changes require an identity distinct from their source levels")
    target = replace(definition, revision=revision, name=name, meaning=meaning, measurement=measurement,
                     unit=Unit.FRACTION, timing=Timing.CALENDAR_PERIOD, construction=methodology)
    observations = []
    previous = None
    with localcontext(_DERIVATION_CONTEXT):
        for current in levels.observations:
            value, missing = None, MissingReason.UNAVAILABLE
            if current.value is None:
                missing = current.missing
            elif previous is not None and previous.value is not None and previous.period.end_before == current.period.start_on:
                value = (current.value / previous.value - 1).quantize(_HISTORICAL_QUANTUM)
                try:
                    if value <= -1:
                        raise HistoricalDataError("rounded index change loses its positive growth factor")
                    item = Observation(revision.id, current.period, value)
                    validate_observation(target, item)
                except HistoricalDataError as exc:
                    raise HistoricalDataError(f"index change for {current.period.start_on}: {exc}") from exc
                missing = None
            observations.append(Observation(revision.id, current.period, value, missing,
                                            Quality.DERIVED if missing is None else None, current.source_on,
                                            current.vintage_on, current.artifact_content_id))
            previous = current
    return NormalizedSeries(target, tuple(observations), Normalization(methodology, inputs=(levels.reference,)),
                            levels.artifacts, levels.limitations)
