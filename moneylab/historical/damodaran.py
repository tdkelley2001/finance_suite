"""Acquire the reviewed annual columns of Damodaran's historical returns workbook."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
import re
from xml.etree import ElementTree

from moneylab.domain.values import Revision

from ._records import HistoricalDataError, digest
from .acquisition import AcquisitionError, Candidate, RecheckedWindow, RequestPlan, capture_artifact, check_acquisition
from .archives import read_zip_members
from .provenance import (
    AcquisitionMethod, ArtifactFormat, DataUse, PermissionPolicy, PermissionStatus, SourceDefinition, SourceSeries,
    UsagePermission,
)
from .series import (
    Adjustments, Distributions, Frequency, Measurement, MissingReason, Normalization, NormalizedSeries, Observation,
    PriceBasis, Quality, Seasonality, SeriesDefinition, Timing, Unit, period_containing, require_historical_decimal,
)


WORKBOOK_URL = "https://pages.stern.nyu.edu/~adamodar/pc/datasets/histretSP.xlsx"
_GUIDE = "https://pages.stern.nyu.edu/~adamodar/New_Home_Page/guide.html"
_ATTRIBUTION = "Aswath Damodaran, Damodaran Online, NYU Stern School of Business"
_REVIEWED_ON = date(2026, 12, 11)
_REVIEWER = Revision("moneylab-source-use-review", "1")
_METHOD = AcquisitionMethod.PROGRAMMATIC_DOWNLOAD
_HISTORY = "Returns by year"
_FAQ = "Explanations and FAQ"
_FIRST_YEAR = 1928

_SOURCE = SourceDefinition(
    Revision("damodaran-us-historical-returns", "1"), _ATTRIBUTION, "Historical Returns on Stocks, Bonds and Bills",
    (_METHOD,),
    official_url="https://pages.stern.nyu.edu/~adamodar/New_Home_Page/datacurrent.html",
    documentation_url="https://pages.stern.nyu.edu/~adamodar/New_Home_Page/datafile/histretSP.html",
    methodology=Revision("damodaran-published-annual-us-history", "1"),
    permissions=PermissionPolicy(
        Revision("damodaran-workbook-acquisition-research-assessment", "1"),
        (UsagePermission(DataUse.ACQUISITION, PermissionStatus.PERMITTED),),
        terms_url=_GUIDE, license_reference="Published research-use assessment limited to this official download",
        reviewed_on=_REVIEWED_ON, reviewer=_REVIEWER, attribution=_ATTRIBUTION,
    ),
    notes="Publisher permits research and asks for attribution. Commercial resale is restricted. "
          "The workbook includes third-party raw data outside the reviewed normalized selection.",
)


@dataclass(frozen=True, slots=True)
class _Column:
    letter: str
    key: str
    title: str
    meaning: str
    annotation_label: str
    measurement: Measurement
    timing: Timing
    attribution: str = _ATTRIBUTION


_COLUMNS = (
    _Column("B", "sp500-total-return", "U.S. large-cap equity with dividends",
            "Damodaran's annual S&P 500 price change plus dividends, with earlier large-cap index backfill.",
            "Stocks (Large Cap)", Measurement.TOTAL_RETURN, Timing.CALENDAR_PERIOD),
    _Column("C", "small-cap-bottom-decile", "U.S. bottom size decile equity return",
            "Value-weighted return of the smallest U.S. equity size decile in the French research portfolios.",
            "Stocks (Small Cap)", Measurement.TOTAL_RETURN, Timing.CALENDAR_PERIOD,
            f"{_ATTRIBUTION}; Kenneth R. French Data Library"),
    _Column("D", "treasury-bill-3m-rate", "U.S. three-month Treasury bill rate",
            "Calendar-year average of quoted three-month Treasury bill rates. This is an interest rate.",
            "US T.Bill", Measurement.INTEREST_RATE, Timing.PERIOD_AVERAGE),
    _Column("E", "treasury-10y-total-return", "U.S. ten-year Treasury bond return",
            "Published model return combining coupon and repricing while holding Treasury maturity at ten years.",
            "US T.Bond", Measurement.TOTAL_RETURN, Timing.CALENDAR_PERIOD),
)
_NOMINAL_HEADER = (
    "Year", "S&P 500 (includes dividends)", "US Small cap (bottom decile)", "3-month T.Bill",
    "US T. Bond (10-year)", "Baa Corporate Bond", "Real Estate", "Gold*",
)
_EXCLUDED_UPSTREAM = (
    "French U.S. size deciles", "S&P historical levels and dividend inputs", "FRED DTB3", "FRED CPIAUCNS",
    "U.S. Treasury 10-year constant-maturity yield", "Moody's AAA", "Moody's BAA", "Shiller historical home prices",
    "S&P CoreLogic Case-Shiller CSUSHPINSA", "LBMA gold price", "National Mining Association historical gold price",
)
_SS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_OFFICE_RELS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_PACKAGE_RELS = "{http://schemas.openxmlformats.org/package/2006/relationships}"
_CONTENT_TYPES = "{http://schemas.openxmlformats.org/package/2006/content-types}"
_WORKBOOK_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"
_CELL = re.compile(r"([A-Z]{1,3})([1-9][0-9]{0,4})")
_NUMBER = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]{1,2})?")
_ACTIVE_PART = re.compile(r"(?:^|/)(?:activex|embeddings|externallinks|macrosheets|vbaproject)", re.I)
_XL_SHEET = re.compile(r"(?:/xl/)?(worksheets/sheet[1-9][0-9]*\.xml)")


def _xml(members, part, root_tag):
    """Read a bounded UTF-8 XML part after rejecting DTDs and entity declarations."""
    try:
        text = members[part].decode("utf-8-sig")
        if re.search(r"<!\s*(?:DOCTYPE|ENTITY)\b", text, re.I):
            raise AcquisitionError("workbook XML contains unsupported declarations")
        root = ElementTree.fromstring(text)
    except (KeyError, UnicodeError, ElementTree.ParseError):
        raise AcquisitionError("workbook is missing or has a malformed required XML part") from None
    if root.tag != root_tag:
        raise AcquisitionError("workbook XML part does not match the expected schema")
    return root


def _sheet_parts(members):
    workbook = _xml(members, "xl/workbook.xml", _SS + "workbook")
    relations = _xml(members, "xl/_rels/workbook.xml.rels", _PACKAGE_RELS + "Relationships")
    by_id = {}
    for relation in relations.findall(_PACKAGE_RELS + "Relationship"):
        identity = relation.get("Id")
        if not identity or identity in by_id:
            raise AcquisitionError("workbook has ambiguous relationships")
        by_id[identity] = relation
    names = {}
    for sheet in workbook.findall(_SS + "sheets/" + _SS + "sheet"):
        name = sheet.get("name", "")
        if not name or name.casefold() in names:
            raise AcquisitionError("workbook has ambiguous worksheet names")
        names[name.casefold()] = sheet

    parts = {}
    for name in (_HISTORY, _FAQ):
        sheet = names.get(name.casefold())
        if sheet is None or sheet.get("name") != name:
            raise AcquisitionError("workbook does not contain its expected named worksheets")
        relation = by_id.get(sheet.get(f"{{{_OFFICE_RELS}}}id"))
        if (relation is None or relation.get("Type") != f"{_OFFICE_RELS}/worksheet"
                or relation.get("TargetMode", "Internal") != "Internal"):
            raise AcquisitionError("workbook worksheet uses an unsupported relationship")
        match = _XL_SHEET.fullmatch(relation.get("Target", ""))
        if match is None:
            raise AcquisitionError("workbook worksheet uses an unsupported part path")
        parts[name] = f"xl/{match[1]}"
    if len(set(parts.values())) != len(parts):
        raise AcquisitionError("workbook has duplicate worksheet bindings")
    return parts, tuple(sheet.get("name") for sheet in names.values())


def _rows(members, part):
    sheet = _xml(members, part, _SS + "worksheet")
    rows = {}
    for row in sheet.findall(_SS + "sheetData/" + _SS + "row"):
        number = row.get("r", "")
        if re.fullmatch(r"[1-9][0-9]{0,4}", number) is None or int(number) in rows:
            raise AcquisitionError("workbook contains an invalid or duplicate row address")
        cells = {}
        for cell in row.findall(_SS + "c"):
            match = _CELL.fullmatch(cell.get("r", ""))
            if match is None or match[2] != number or match[1] in cells:
                raise AcquisitionError("workbook contains an invalid or duplicate cell address")
            cells[match[1]] = cell
        rows[int(number)] = cells
    return rows


def _value(cell, shared, *, cached_number=False):
    if cell is None:
        return ""
    kind = cell.get("t", "n")
    value = cell.findtext(_SS + "v", "").strip()
    if cell.find(_SS + "f") is not None and (not cached_number or kind != "n" or not value):
        raise AcquisitionError("workbook formula requires a numeric cached result in a data cell")
    if kind == "s":
        if re.fullmatch(r"[0-9]{1,6}", value) is None or int(value) >= len(shared):
            raise AcquisitionError("workbook cell has an invalid shared string")
        return shared[int(value)].strip()
    if kind == "inlineStr":
        return "".join(item.text or "" for item in cell.iter(_SS + "t")).strip()
    if kind in {"n", "str"}:
        return value
    raise AcquisitionError("workbook has an unsupported or erroneous data cell")


def _numeric(cell, shared):
    raw = _value(cell, shared, cached_number=True)
    if not raw:
        return None, MissingReason.BLANK
    if raw in {"#N/A", "N/A"}:
        return None, MissingReason.UNAVAILABLE
    if cell.get("t", "n") != "n" or len(raw) > 48 or _NUMBER.fullmatch(raw) is None:
        raise AcquisitionError("workbook annual value is not a numeric fraction")
    # This grammar supplies Decimal with a finite ASCII coefficient and an
    # optional exponent with at most two digits. Historical bounds are tighter.
    value = Decimal(raw)
    try:
        require_historical_decimal(value)
    except HistoricalDataError as exc:
        raise AcquisitionError(f"workbook annual value exceeds supported precision or range: {exc}") from None
    return value, None


def _annual_table(rows, shared, as_of):
    headers = [number for number, cells in rows.items() if _value(cells.get("A"), shared) == "Year"]
    if len(headers) != 1:
        raise AcquisitionError("workbook annual history header is missing or ambiguous")
    header = headers[0]
    group = _value(rows.get(header - 1, {}).get("B"), shared)
    columns = {letter: _value(cell, shared) for letter, cell in rows[header].items()}
    if (group != "Annual Returns on Investments in"
            or tuple(columns.get(letter) for letter in "ABCDEFGH") != _NOMINAL_HEADER
            or not columns.get("I")):
        raise AcquisitionError("workbook nominal annual columns do not match the reviewed layout")
    final = [number for number, cells in rows.items() if number > header
             and _value(cells.get("A"), shared) == "Arithmetic Average Historical Return"]
    if len(final) != 1:
        raise AcquisitionError("workbook annual history has no unique end marker")
    data = {}
    for number in sorted(rows):
        if header < number < final[0]:
            cells = rows[number]
            year = _value(cells.get("A"), shared)
            if not year and all(not _value(cells.get(item.letter), shared, cached_number=True) for item in _COLUMNS):
                continue
            if (re.fullmatch(r"[0-9]{4}", year) is None or int(year) != _FIRST_YEAR + len(data)
                    or cells["A"].get("t", "n") != "n"):
                raise AcquisitionError("workbook annual years are invalid, duplicated or noncontiguous")
            values = []
            for item in _COLUMNS:
                try:
                    values.append(_numeric(cells.get(item.letter), shared))
                except AcquisitionError as exc:
                    raise AcquisitionError(f"Damodaran {item.letter}, {year}: {exc}") from None
            data[int(year)] = tuple(values)
    oldest_acceptable_last = as_of.year - (2 if as_of.month == 1 else 1)
    if not data or not oldest_acceptable_last <= next(reversed(data)) < as_of.year:
        raise AcquisitionError("workbook annual history is incomplete or beyond the last closed calendar year")
    if any(all(value is None for value, _ in column) for column in zip(*data.values())):
        raise AcquisitionError("workbook contains a selected annual column with no usable values")
    return {key: label for key, label in columns.items() if key != "A" and label}, data


def _annotations(rows, shared):
    labels = {item.annotation_label for item in _COLUMNS}
    notes = {}
    for cells in rows.values():
        label = _value(cells.get("A"), shared)
        if label in labels:
            note = " ".join(_value(cells.get("B"), shared).split())
            if label in notes or not note:
                raise AcquisitionError("workbook source methodology notes are missing or ambiguous")
            notes[label] = note
    if notes.keys() != labels:
        raise AcquisitionError("workbook source methodology notes do not match the selected series")
    return notes


def _workbook(data, as_of):
    members = read_zip_members(data, label="Damodaran workbook", max_total_bytes=8 * 1024 * 1024)
    if any(_ACTIVE_PART.search(name) or not name.lower().endswith((".xml", ".rels", ".png", ".vml"))
           for name in members):
        raise AcquisitionError("workbook contains unsupported or executable parts")
    content_types = _xml(members, "[Content_Types].xml", _CONTENT_TYPES + "Types")
    if any("macroenabled" in item.get("ContentType", "").lower() for item in content_types):
        raise AcquisitionError("macro-enabled workbooks are not supported")
    workbook_types = [item.get("ContentType") for item in content_types.findall(_CONTENT_TYPES + "Override")
                      if item.get("PartName") == "/xl/workbook.xml"]
    if workbook_types != [_WORKBOOK_TYPE]:
        raise AcquisitionError("workbook is not the supported non-macro XLSX format")
    parts, sheets = _sheet_parts(members)
    shared = ()
    if "xl/sharedStrings.xml" in members:
        strings = _xml(members, "xl/sharedStrings.xml", _SS + "sst")
        shared = tuple("".join(item.text or "" for item in entry.iter(_SS + "t"))
                       for entry in strings.findall(_SS + "si"))
    path = parts[_HISTORY]
    columns, observations = _annual_table(_rows(members, path), shared, as_of)
    notes = _annotations(_rows(members, parts[_FAQ]), shared)
    return path, digest(members[path]), sheets, columns, observations, notes


def _native_id(letter):
    return f"{_HISTORY}!{letter}"


def _selected_link(source, column):
    rules = tuple(UsagePermission(use, PermissionStatus.PERMITTED) for use in (
        DataUse.RETAIN_NORMALIZED_OBSERVATIONS, DataUse.INTERNAL_RESEARCH,
    ))
    evidence = PermissionPolicy(
        Revision(f"damodaran-{column.key}-research-assessment", "1"), rules,
        terms_url=_GUIDE, license_reference="Published personal research-use assessment for selected annual series",
        reviewed_on=_REVIEWED_ON, reviewer=_REVIEWER, attribution=column.attribution,
    )
    return SourceSeries(source.revision, _native_id(column.letter), evidence)


class DamodaranAdapter:
    """Download one annual research collection from the publisher."""

    collection_id = "damodaran-us-annual"
    revision = Revision("damodaran-xlsx-annual-adapter", "1")
    source = _SOURCE
    sources = (_SOURCE,)

    def acquire(self, transport, *, acquired_at, as_of):
        source = self.source
        selected = {column.letter: _selected_link(source, column) for column in _COLUMNS}
        check_acquisition(source, selected.values(), normalize=True)
        data = transport.fetch(RequestPlan("Damodaran annual workbook", WORKBOOK_URL, WORKBOOK_URL))
        path, member_digest, sheets, columns, rows, notes = _workbook(data, as_of)
        inventory = [
            selected.get(letter, SourceSeries(source.revision, _native_id(letter))) for letter in columns
        ]
        inventory.extend(SourceSeries(source.revision, f"worksheet:{name}") for name in sheets)
        inventory.extend(SourceSeries(source.revision, f"upstream:{name}") for name in _EXCLUDED_UPSTREAM)
        payload = capture_artifact(
            data, source, tuple(inventory), name="histretSP.xlsx", format=ArtifactFormat.EXCEL,
            method=_METHOD, acquired_at=acquired_at, locator=WORKBOOK_URL,
            notes=f"Annual worksheet {path}, SHA-256 {member_digest}. Workbook contains mixed upstream data. "
                  + "Published data columns: " + ", ".join(f"{key}: {label}" for key, label in sorted(columns.items())),
        )
        series = []
        windows = []
        for index, column in enumerate(_COLUMNS):
            key = f"damodaran-{column.key}"
            total_return = column.measurement is Measurement.TOTAL_RETURN
            definition = SeriesDefinition(
                Revision(key, "1"), column.title, column.meaning, column.measurement, Unit.FRACTION,
                Frequency.ANNUAL, column.timing, (selected[column.letter],), "USD",
                Adjustments(Seasonality.UNADJUSTED, PriceBasis.NOMINAL,
                            distributions=Distributions.INCLUDED if total_return else Distributions.UNKNOWN),
                source.methodology,
            )
            observations = []
            for year, values in rows.items():
                value, missing = values[index]
                day = date(year, 1, 1)
                quality = None
                if value is not None and (column.letter == "E" or (column.letter == "B" and year < 1957)):
                    quality = Quality.RECONSTRUCTED
                observations.append(Observation(
                    key, period_containing(day, Frequency.ANNUAL), value, missing, quality,
                    artifact_content_id=payload.artifact.content_id,
                ))
            try:
                series.append(NormalizedSeries(
                    definition, tuple(observations), Normalization(self.revision), (payload.artifact,),
                    f"Publisher's workbook note ({column.annotation_label}): {notes[column.annotation_label]}",
                ))
            except HistoricalDataError as exc:
                raise AcquisitionError(f"Damodaran annual column {column.letter}: {exc}") from None
            windows.append(RecheckedWindow(key, date(_FIRST_YEAR, 1, 1), date(next(reversed(rows)), 1, 1)))
        return Candidate((source,), tuple(series), (payload,), tuple(windows),
                         tuple((item.definition.revision.id, Unit.FRACTION) for item in series))
