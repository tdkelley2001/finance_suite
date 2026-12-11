"""Acquire the published monthly Fama/French factor and research portfolios."""

import csv
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from io import StringIO
import re

from moneylab._calendar import month_boundary
from moneylab.domain.values import Revision

from ._records import HistoricalDataError, digest
from .acquisition import (
    AcquisitionError, Candidate, RecheckedWindow, RequestPlan, capture_artifact, check_acquisition, numeric_value,
)
from .archives import read_zip_members
from .investment_returns import derive_market_total_return
from .provenance import (
    AcquisitionMethod, ArtifactFormat, DataUse, PermissionPolicy, PermissionStatus, SourceDefinition, SourceSeries,
    UsagePermission,
)
from .series import (
    Adjustments, Distributions, Frequency, Measurement, MissingReason, Normalization, NormalizedSeries, Observation,
    PriceBasis, Seasonality, SeriesDefinition, Timing, Unit, period_containing,
)


_SITE = "https://mba.tuck.dartmouth.edu/pages/faculty/Ken.French/"
_DOWNLOAD = AcquisitionMethod.PROGRAMMATIC_DOWNLOAD
_AUTHOR = "Eugene F. Fama and Kenneth R. French"
_NORMALIZATION = Revision("french-published-monthly-percent-to-fraction", "1")
_VINTAGE = re.compile(r"This file was created using the ([0-9]{6}) (CRSP|Bloomberg) database\.")
_COPYRIGHT = re.compile(rf"Copyright [0-9]{{4}} {re.escape(_AUTHOR)}")
_PORTFOLIO_COLUMNS = ("SMALL LoBM", "ME1 BM2", "SMALL HiBM", "BIG LoBM", "ME2 BM2", "BIG HiBM")
_MISSING = frozenset((Decimal("-99.99"), Decimal("-999")))


@dataclass(frozen=True, slots=True)
class _Table:
    id: str
    heading: str | None
    columns: tuple[str, ...]
    frequency: Frequency
    start_on: date
    annotation_title: str | None = None


def _native_id(table, column):
    return f"{table.id}/{column}"


def _source(collection_id, dataset_name, detail_page, notes):
    permission = PermissionPolicy(
        Revision(f"{collection_id}-personal-research-assessment", "1"),
        (
            *(UsagePermission(use, PermissionStatus.PERMITTED) for use in (
                DataUse.ACQUISITION, DataUse.RETAIN_RAW_BYTES, DataUse.RETAIN_NORMALIZED_OBSERVATIONS,
                DataUse.INTERNAL_RESEARCH,
            )),
            UsagePermission(DataUse.RAW_REDISTRIBUTION, PermissionStatus.CONDITIONAL,
                            "Requires affirmative applicable publisher and upstream permission."),
        ),
        terms_url="https://www.dartmouth.edu/copyright/",
        license_reference="Scoped personal-research assessment based on the author's research downloads, methodology, "
                          "Dartmouth copyright policy and the host robots.txt. No affirmative license grant recorded.",
        reviewed_on=date(2026, 12, 11),
        reviewer=Revision("moneylab-published-return-source-review", "1"),
        attribution=f"{_AUTHOR}, Kenneth French Data Library, {dataset_name}.",
    )
    return SourceDefinition(
        Revision(collection_id, "1"), _AUTHOR, dataset_name, (_DOWNLOAD,),
        official_url=_SITE + "data_library.html", documentation_url=_SITE + "Data_Library/" + detail_page,
        methodology=Revision(f"{collection_id}-published-construction", "1"), permissions=permission, notes=notes,
    )


def _read_rows(member):
    try:
        text = member.decode("utf-8-sig")
        if any(ord(char) < 32 and char not in "\r\n\t" for char in text):
            raise AcquisitionError("French member contains an invalid text control character")
        rows = csv.reader(StringIO(text, newline=""), strict=True)
        return [tuple(" ".join(cell.split()) for cell in row) for row in rows if any(cell.strip() for cell in row)]
    except (UnicodeError, csv.Error):
        raise AcquisitionError("French member is not a supported CSV file") from None


def _line(row):
    return ", ".join(row)


def _source_date(label, frequency):
    pattern = r"[0-9]{6}" if frequency is Frequency.MONTHLY else r"[0-9]{4}"
    if re.fullmatch(pattern, label):
        try:
            return date(int(label[:4]), int(label[4:]) if frequency is Frequency.MONTHLY else 1, 1)
        except ValueError:
            pass
    raise AcquisitionError("French member has an invalid source period")


def _is_data(row):
    return bool(re.fullmatch(r"[0-9]+", row[0]))


def _header_matches(row, table):
    return row[0] == "" and len(row) == len(table.columns) + 1 and set(row[1:]) == set(table.columns)


def _table_start(rows, index, table, notes):
    if table.heading:
        if index >= len(rows) or _line(rows[index]) != table.heading:
            raise AcquisitionError(f"French member is missing its expected {table.id} section")
        index += 1
    if table.annotation_title:
        if index >= len(rows) or not _line(rows[index]).startswith(table.annotation_title):
            raise AcquisitionError(f"French {table.id} table has an unexpected annotation title")
        begin = index
        while index < len(rows) and rows[index][0] and not _is_data(rows[index]):
            index += 1
        notes.append(f"{table.heading} {' '.join(map(_line, rows[begin:index]))}")
    return index


def _table_rows(rows, index, table, vintage):
    if index >= len(rows) or not _header_matches(rows[index], table):
        raise AcquisitionError(f"French {table.id} table has unexpected or duplicate columns")
    columns = rows[index]
    positions = tuple(columns.index(column) for column in table.columns)
    index += 1
    values = {}
    while index < len(rows) and _is_data(rows[index]):
        row = rows[index]
        day = _source_date(row[0], table.frequency)
        if day in values:
            raise AcquisitionError(f"French {table.id} table contains a duplicate period")
        if len(row) != len(columns):
            raise AcquisitionError(f"French {table.id} row has an unexpected column count")
        try:
            values[day] = tuple(numeric_value(row[position]) for position in positions)
        except AcquisitionError as exc:
            raise AcquisitionError(f"French {table.id} {day}: {exc}") from None
        index += 1

    if table.frequency is Frequency.MONTHLY:
        last = vintage
        step = 1
    else:
        last = date(vintage.year - (vintage.month != 12), 1, 1)
        step = 12
    required = set()
    day = table.start_on
    while day <= last:
        required.add(day)
        day = month_boundary(day, step)
    if not required or values.keys() != required:
        raise AcquisitionError(f"French {table.id} table has a gap or truncated coverage")
    return index, values


def _parse_tables(member, tables, provider, as_of):
    rows = _read_rows(member)
    vintage_match = _VINTAGE.fullmatch(_line(rows[0])) if rows else None
    if not vintage_match or vintage_match[2] != provider:
        raise AcquisitionError("French member has an unexpected source database or vintage declaration")
    vintage = _source_date(vintage_match[1], Frequency.MONTHLY)
    if vintage >= as_of.replace(day=1):
        raise AcquisitionError("French member contains an unfinished reference month")

    first = tables[0]
    prefix_end = 1
    while prefix_end < len(rows):
        row = rows[prefix_end]
        if row[0] == "" or _line(row) == first.heading or _is_data(row):
            break
        prefix_end += 1

    # The source database month is captured in structured artifact provenance.
    notes = [" ".join(_line(row) for row in rows[1:prefix_end])]
    index = prefix_end
    selected = None
    for table in tables:
        index = _table_start(rows, index, table, notes)
        index, values = _table_rows(rows, index, table, vintage)
        if table == first:
            selected = tuple(sorted(values.items()))

    if index < len(rows) and not (index == len(rows) - 1 and _COPYRIGHT.fullmatch(_line(rows[index]))):
        raise AcquisitionError("French member contains unexpected trailing tables or content")
    return vintage, selected, "\n".join(note for note in notes if note)


def _fraction(value):
    if value in _MISSING:
        return None, MissingReason.SENTINEL
    sign, digits, exponent = value.as_tuple()
    return Decimal((sign, digits, exponent - 2)), None


@dataclass(frozen=True, slots=True)
class FrenchAdapter:
    """One independent French publication with an exact reviewed table inventory."""

    source: SourceDefinition
    archive_stem: str
    tables: tuple[_Table, ...]
    database: str
    factors: bool
    revision = Revision("french-monthly-archive-adapter", "1")

    @property
    def collection_id(self):
        return self.source.revision.id

    @property
    def sources(self):
        return (self.source,)

    @property
    def member(self):
        return f"{self.archive_stem}.csv"

    @property
    def archive(self):
        return f"{self.archive_stem}_CSV.zip"

    @property
    def url(self):
        return f"{_SITE}ftp/{self.archive}"

    def acquire(self, transport, *, acquired_at, as_of):
        month_table = self.tables[0]
        inventory = tuple(SourceSeries(self.source.revision, _native_id(table, column))
                          for table in self.tables for column in table.columns)
        selected = inventory[:len(month_table.columns)]
        check_acquisition(self.source, selected, normalize=True)
        check_acquisition(self.source, inventory, normalize=False)
        raw = transport.fetch(RequestPlan(self.source.name, self.url, self.url))
        members = read_zip_members(raw, label=self.source.name, expected_names=(self.member,), max_total_bytes=2 * 1024 * 1024)
        member = members[self.member]
        vintage, rows, annotations = _parse_tables(member, self.tables, self.database, as_of)
        payload = capture_artifact(
            raw, self.source, inventory, name=self.archive, format=ArtifactFormat.ZIP, method=_DOWNLOAD,
            acquired_at=acquired_at, locator=self.url, vintage_on=vintage,
            notes=f"CSV member {self.member}, SHA-256 {digest(member)}. "
                  f"{self.database} database vintage {vintage:%Y-%m}; vintage_on represents the first of the vintage month.",
        )
        artifact_id = payload.artifact.content_id
        series = []
        for index, (column, link) in enumerate(zip(month_table.columns, selected)):
            definition = self._series_definition(column, link)
            try:
                observations = tuple(
                    Observation(
                        definition.revision.id, period_containing(day, Frequency.MONTHLY),
                        *_fraction(values[index]),
                        artifact_content_id=artifact_id,
                    )
                    for day, values in rows
                )
                normalized = NormalizedSeries(definition, observations, Normalization(_NORMALIZATION),
                                              (payload.artifact,), limitations=annotations)
            except HistoricalDataError as exc:
                raise AcquisitionError(f"French {month_table.id}/{column}: {exc}") from None
            if all(item.value is None for item in observations):
                raise AcquisitionError(f"French {column} series has no usable observations")
            series.append(normalized)
        units = tuple((item.definition.revision.id, Unit.PERCENT) for item in series)
        if self.factors:
            try:
                series.append(derive_market_total_return(
                    series[0], series[-1], Revision(f"{self.collection_id}-market-total-return", "1"),
                    name=f"{self.source.name} market total return",
                    meaning="Nominal value-weighted regional market holding-period return including distributions.",
                ))
            except HistoricalDataError as exc:
                raise AcquisitionError(f"French market total return: {exc}") from None
        windows = tuple(RecheckedWindow(item.definition.revision.id, month_table.start_on, vintage) for item in series)
        return Candidate(self.sources, tuple(series), (payload,), windows, units)

    def _series_definition(self, column, link):
        if self.factors:
            suffix, label, meaning = _FACTOR_COLUMNS[column]
            if column == "Mkt-RF":
                measurement = Measurement.MARKET_EXCESS_RETURN
                distributions = Distributions.INCLUDED
            elif column == "RF":
                measurement = Measurement.RISK_FREE_RETURN
                distributions = Distributions.UNKNOWN
            else:
                measurement = Measurement.FACTOR_PREMIUM
                distributions = Distributions.UNKNOWN
        else:
            suffix, label = _PORTFOLIO_NAMES[column]
            meaning = f"Published value-weighted US holding-period return on the {label.lower()} research portfolio."
            measurement = Measurement.TOTAL_RETURN
            distributions = Distributions.INCLUDED
        return SeriesDefinition(
            Revision(f"{self.collection_id}-{suffix}", "1"), f"{self.source.name} {label}", meaning,
            measurement, Unit.FRACTION, Frequency.MONTHLY, Timing.CALENDAR_PERIOD, (link,), "USD",
            Adjustments(Seasonality.UNADJUSTED, PriceBasis.NOMINAL, distributions=distributions),
            self.source.methodology,
            "Source table expresses returns in percent. Only this publication's reviewed monthly table is normalized.",
        )


_FACTOR_COLUMNS = {
    "Mkt-RF": ("market-excess-return", "market excess return", "Value-weighted market return less the published USD risk-free return."),
    "SMB": ("smb", "SMB", "Small-minus-big academic factor premium."),
    "HML": ("hml", "HML", "High-minus-low book-to-market academic factor premium."),
    "RMW": ("rmw", "RMW", "Robust-minus-weak operating profitability academic factor premium."),
    "CMA": ("cma", "CMA", "Conservative-minus-aggressive investment academic factor premium."),
    "RF": ("risk-free-return", "risk-free return", "Published USD one-month Treasury bill benchmark holding-period return."),
}
_PORTFOLIO_NAMES = {
    "SMALL LoBM": ("small-low-book-to-market", "Small low book-to-market"),
    "ME1 BM2": ("small-middle-book-to-market", "Small middle book-to-market"),
    "SMALL HiBM": ("small-high-book-to-market", "Small high book-to-market"),
    "BIG LoBM": ("big-low-book-to-market", "Big low book-to-market"),
    "ME2 BM2": ("big-middle-book-to-market", "Big middle book-to-market"),
    "BIG HiBM": ("big-high-book-to-market", "Big high book-to-market"),
}
_US_BASE = (
    "US equity CRSP files use CIZ beginning with the January 2025 data release. CIZ compounds daily returns "
    "with dividend reinvestment on ex-dates. Historical FIZ vintages used monthly holding-period returns with "
    "reinvestment at month end. Current back history can differ from prior published vintages."
)
_INTERNATIONAL_BASE = (
    "Value-weighted regional equity returns are published in USD including dividends and capital gains. "
    "The market excess return uses the publication's own USD one-month Treasury bill benchmark."
)


def _factors(collection_id, name, archive, detail, database, year, notes, *, emerging=False):
    columns = ("Mkt-RF", "SMB", "HML", *(("RMW", "CMA") if emerging else ()), "RF")
    tables = (
        _Table("monthly-factors", None, columns, Frequency.MONTHLY, date(year, 7, 1)),
        _Table("annual-factors", "Annual Factors: January-December", columns, Frequency.ANNUAL, date(year + 1, 1, 1)),
    )
    return FrenchAdapter(_source(collection_id, name, detail, notes), archive, tables, database, True)


_FORMATION = "For portfolios formed in June of year t"
_US_START = date(1926, 7, 1)
_US_ANNUAL_START = date(1927, 1, 1)
_ACCOUNTING_START = date(1963, 7, 1)
_MONTHLY = Frequency.MONTHLY
_ANNUAL = Frequency.ANNUAL
_PORTFOLIO_TABLES = tuple(
    _Table(table, title, _PORTFOLIO_COLUMNS, frequency, start, annotation)
    for table, title, frequency, start, annotation in (
        ("value-weighted-monthly", "Average Value Weighted Returns -- Monthly", _MONTHLY, _US_START, None),
        ("equal-weighted-monthly", "Average Equal Weighted Returns -- Monthly", _MONTHLY, _US_START, None),
        ("value-weighted-annual", "Average Value Weighted Returns -- Annual", _ANNUAL, _US_ANNUAL_START, None),
        ("equal-weighted-annual", "Average Equal Weighted Returns -- Annual", _ANNUAL, _US_ANNUAL_START, None),
        ("number-of-firms", "Number of Firms in Portfolios", _MONTHLY, _US_START, None),
        ("average-market-cap", "Average Market Cap", _MONTHLY, _US_START, None),
        ("book-to-market-december-equity", _FORMATION, _MONTHLY, _US_START, "Value Weight Average of BE/ME Calculated"),
        ("book-to-market-june-equity", _FORMATION, _MONTHLY, _US_START, "Value Weight Average of BE_FYt-1/ME_June t"),
        ("operating-profitability", _FORMATION, _MONTHLY, _ACCOUNTING_START, "Value Weight Average of OP Calculated"),
        ("investment", _FORMATION, _MONTHLY, _ACCOUNTING_START, "Value Weight Average of investment"),
    )
)


FRENCH_SOURCES = {adapter.collection_id: adapter for adapter in (
    _factors(
        "french-us", "Fama/French 3 Factors", "F-F_Research_Data_Factors", "f-f_factors.html", "CRSP", 1926,
        f"{_US_BASE} The monthly RF benchmark uses Ibbotson Associates through May 2024 and the ICE BofA "
        "US 1-Month Treasury Bill Index from June 2024.",
    ),
    _factors(
        "french-developed-ex-us", "Fama/French Developed ex US 3 Factors", "Developed_ex_US_3_Factors",
        "f-f_3developed.html", "Bloomberg", 1990, _INTERNATIONAL_BASE,
    ),
    _factors(
        "french-emerging", "Fama/French Emerging 5 Factors", "Emerging_5_Factors", "f-f_5emerging.html",
        "Bloomberg", 1989, f"{_INTERNATIONAL_BASE} Published history uses IFC and Bloomberg through 1994 "
        "and Bloomberg from 1995.", emerging=True,
    ),
    FrenchAdapter(
        _source("french-us-size-value", "6 Portfolios Formed on Size and Book-to-Market (2 x 3)", "six_portfolios.html",
                f"{_US_BASE} These are June sorts by the NYSE size median and the 30th and 70th NYSE book-to-market "
                "percentile breakpoints."),
        "6_Portfolios_2x3", _PORTFOLIO_TABLES, "CRSP", False,
    ),
)}
