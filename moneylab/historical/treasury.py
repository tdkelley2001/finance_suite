"""Acquire original U.S. Treasury daily par-yield curve files."""

import csv
from dataclasses import dataclass
from datetime import date
from io import StringIO
import re

from moneylab.domain.values import Revision

from .acquisition import (
    AcquisitionError, Candidate, RecheckedWindow, RequestPlan, capture_artifact, check_acquisition, numeric_value,
)
from .government import TREASURY_SOURCE
from .provenance import AcquisitionMethod, ArtifactFormat, SourceSeries
from .series import (
    Adjustments, Frequency, Measurement, MissingReason, Normalization, NormalizedSeries, Observation, PriceBasis,
    Seasonality, SeriesDefinition, Timing, Unit, period_containing,
)


_ARCHIVE_START = 1990
_ARCHIVE_END = 2024
_ARCHIVE_URL = "https://home.treasury.gov/system/files/276/yield-curve-rates-1990-2024.csv"
_DAILY_URL = "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/daily-treasury-rates.csv"
_ARCHIVE_HEADERS = ("1 Mo", "2 Mo", "3 Mo", "4 Mo", "6 Mo", "1 Yr", "2 Yr", "3 Yr",
                    "5 Yr", "7 Yr", "10 Yr", "20 Yr", "30 Yr")
_EXTRA_HEADERS = {"1.5 Month", "1.5 Mo"}
_SELECTED = {
    "3 Mo": ("3mo", "3 months"), "1 Yr": ("1yr", "1 year"), "2 Yr": ("2yr", "2 years"),
    "5 Yr": ("5yr", "5 years"), "10 Yr": ("10yr", "10 years"), "30 Yr": ("30yr", "30 years"),
}


def _csv_date(raw, first_year, last_year, *, archive):
    width = 2 if archive else 4
    match = re.fullmatch(rf"([0-9]{{1,2}})/([0-9]{{1,2}})/([0-9]{{{width}}})", raw)
    if not match:
        raise AcquisitionError("Treasury CSV contains an invalid source date")
    month, day, year = map(int, match.groups())
    if archive:
        year += 1900 if year >= 90 else 2000
    try:
        if first_year <= year <= last_year:
            return date(year, month, day)
    except ValueError:
        pass
    raise AcquisitionError("Treasury CSV contains an invalid or out-of-range source date")


def _parse_table(data, first_year, last_year, *, archive):
    try:
        rows = csv.reader(StringIO(data.decode("utf-8-sig"), newline=""), strict=True)
        headers = next(rows, [])
        columns = set(headers) - {"Date"}
        extras = columns - set(_ARCHIVE_HEADERS)
        if (not headers or headers[0] != "Date" or len(headers) != len(set(headers))
                or not set(_ARCHIVE_HEADERS) <= columns
                or (extras and (archive or len(extras) != 1 or not extras <= _EXTRA_HEADERS))):
            raise AcquisitionError("Treasury CSV columns differ from the reviewed native maturity inventory")
        parsed = {}
        for row in rows:
            if len(row) != len(headers):
                raise AcquisitionError("Treasury CSV has a malformed row")
            day = _csv_date(row[0], first_year, last_year, archive=archive)
            if day in parsed:
                raise AcquisitionError("Treasury CSV contains a duplicate observation date")
            values = {}
            for column, cell in zip(headers[1:], row[1:]):
                raw = cell.strip()
                if raw in ("", "N/A"):
                    values[column] = (None, MissingReason.BLANK if not raw else MissingReason.SENTINEL)
                else:
                    values[column] = (numeric_value(raw, percent=True), None)
            parsed[day] = values
    except (csv.Error, UnicodeError):
        raise AcquisitionError("Treasury returned a malformed CSV document") from None
    return tuple(headers[1:]), parsed


def _validate_dates(days, first_year, through, *, pinned):
    start = date(first_year, 1, 1)
    if not days or (days[0] - start).days > 10 or (through - days[-1]).days > (0 if pinned else 10):
        raise AcquisitionError("Treasury CSV has incomplete boundary coverage or a stale latest release")
    if any((after - before).days > 14 for before, after in zip(days, days[1:])):
        raise AcquisitionError("Treasury CSV contains an unexpected gap across published trading dates")
    counts = dict.fromkeys(range(first_year, through.year + 1), 0)
    for day in days:
        counts[day.year] += 1
    for year, count in counts.items():
        if (year < through.year and count < 230) or (year == through.year and count * 7 < (through - date(year, 1, 1)).days * 4):
            raise AcquisitionError("Treasury CSV contains too few observations for the rechecked calendar range")


@dataclass(frozen=True, slots=True)
class TreasuryAdapter:
    through: date | None = None
    collection_id = "us-treasury-par-yields"
    revision = Revision("treasury-par-curve-csv-adapter", "1")
    sources = (TREASURY_SOURCE,)

    def acquire(self, transport, *, acquired_at, as_of):
        through = self.through or as_of
        if type(through) is not date or not date(_ARCHIVE_START, 1, 1) <= through <= as_of:
            raise AcquisitionError("Treasury cutoff must be within the published archive and acquisition date")
        links = {column: SourceSeries(TREASURY_SOURCE.revision, column)
                 for column in (*_ARCHIVE_HEADERS, *sorted(_EXTRA_HEADERS))}
        check_acquisition(TREASURY_SOURCE, (links[column] for column in _SELECTED), normalize=True)
        check_acquisition(TREASURY_SOURCE, links.values(), normalize=False)
        plans = [(_ARCHIVE_START, _ARCHIVE_END, "yield-curve-rates-1990-2024.csv", _ARCHIVE_URL)]
        for year in range(_ARCHIVE_END + 1, through.year + 1):
            name = f"daily-treasury-rates-{year}.csv"
            url = (f"{_DAILY_URL}/{year}/all?type=daily_treasury_yield_curve"
                   f"&field_tdr_date_value={year}&_format=csv")
            plans.append((year, year, name, url))
        payloads, observations, all_days = [], {column: [] for column in _SELECTED}, []
        for first_year, last_year, name, url in plans:
            data = transport.fetch(RequestPlan(f"Treasury {name}", url, url))
            headers, table = _parse_table(data, first_year, last_year, archive=first_year == _ARCHIVE_START)
            reported_days = sorted(day for day in table if day <= through)
            # A new year may start with a few days without a Treasury publication.
            if not reported_days and first_year == through.year and through.day <= 4 and through.month == 1 and not self.through:
                continue
            partition_end = min(through, date(last_year, 12, 31))
            _validate_dates(reported_days, first_year, partition_end, pinned=self.through == partition_end)
            payload = capture_artifact(
                data, TREASURY_SOURCE, tuple(links[column] for column in headers), name=name, format=ArtifactFormat.CSV,
                method=AcquisitionMethod.PROGRAMMATIC_DOWNLOAD, acquired_at=acquired_at, locator=url,
                notes=f"Official CSV for calendar years {first_year} through {last_year}. Rates quoted in percent.",
            )
            payloads.append(payload)
            artifact_id = payload.artifact.content_id
            all_days.extend(reported_days)
            for day in reported_days:
                for column, (slug, _) in _SELECTED.items():
                    value, missing = table[day][column]
                    observations[column].append(Observation(
                        f"treasury-cmt-{slug}", period_containing(day, Frequency.DAILY), value, missing, source_on=day,
                        artifact_content_id=artifact_id,
                    ))
        if not all_days or any((after - before).days > 14 for before, after in zip(all_days, all_days[1:])):
            raise AcquisitionError("Treasury CSV partitions have incomplete combined coverage")
        normalized, windows = [], []
        for column, (slug, tenor) in _SELECTED.items():
            if not any(item.value is not None for item in observations[column]):
                raise AcquisitionError(f"Treasury CSV contains no usable {tenor} rates")
            key = f"treasury-cmt-{slug}"
            definition = SeriesDefinition(
                Revision(key, "1"), f"U.S. Treasury par yield, {tenor}",
                f"Published annualized nominal par yield at the {tenor} constant maturity.",
                Measurement.INTEREST_RATE, Unit.FRACTION, Frequency.DAILY, Timing.POINT_IN_TIME, (links[column],),
                "USD", Adjustments(Seasonality.UNADJUSTED, PriceBasis.NOMINAL), TREASURY_SOURCE.methodology,
                "Source percent divided by 100. No weekend, holiday or maturity-gap imputation.",
            )
            normalized.append(NormalizedSeries(definition, tuple(observations[column]), Normalization(self.revision),
                                               tuple(item.artifact for item in payloads)))
            windows.append(RecheckedWindow(key, date(_ARCHIVE_START, 1, 1), all_days[-1]))
        units = tuple((item.definition.revision.id, Unit.PERCENT) for item in normalized)
        return Candidate(self.sources, tuple(normalized), tuple(payloads), tuple(windows), units)
