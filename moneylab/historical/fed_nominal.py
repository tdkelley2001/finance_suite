"""Acquire the Federal Reserve Board staff nominal fitted Treasury curves."""

import csv
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from io import StringIO
import re

from moneylab.domain.values import Revision

from ._records import HistoricalDataError
from .acquisition import (
    AcquisitionError, Candidate, RecheckedWindow, RequestPlan, capture_artifact, check_acquisition, iso_date,
)
from .fed_curve_contract import COLUMNS, FED_COLLECTION, METHODOLOGY, PARAMETERS, SOURCE_REVISION, column_convention, series_key
from .provenance import (
    AcquisitionMethod, ArtifactFormat, DataUse, PermissionPolicy, PermissionStatus, SourceDefinition, SourceSeries,
    UsagePermission,
)
from .series import (
    Adjustments, CurveParameterObservation, Frequency, MissingReason, Normalization, NormalizedSeries, Observation,
    Period, PriceBasis, Quality, Seasonality, SeriesDefinition, Timing,
)


FED_PAGE = "https://www.federalreserve.gov/data/nominal-yield-curve.htm"
FED_CSV = "https://www.federalreserve.gov/data/yield-curve-tables/feds200628.csv"
FED_PAPER = "https://www.federalreserve.gov/pubs/feds/2006/200628/"
FED_COPYRIGHT = "https://www.federalreserve.gov/disclaimer.htm"
FIRST_OBSERVATION = date(1961, 6, 14)
_LIMIT = 32 * 1024 * 1024
_STEP = timedelta(days=1)
_METHOD = AcquisitionMethod.PROGRAMMATIC_DOWNLOAD
_NUMBER = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]{1,2})?")
_CONVENTIONS = (
    ("Series", "Compounding Convention", "Mnemonic(s)"),
    ("Zero-coupon yield", "Continuously Compounded", "SVENYXX"),
    ("Par yield", "Coupon-Equivalent", "SVENPYXX"),
    ("Instantaneous forward rate", "Continuously Compounded", "SVENFXX"),
    ("One-year forward rate", "Coupon-Equivalent", "SVEN1FXX"),
    ("Parameters", "N/A", "BETA0 to TAU2"),
)
SOURCE = SourceDefinition(
    SOURCE_REVISION, "Board of Governors of the Federal Reserve System",
    "Staff estimated nominal Treasury yield curve (Gürkaynak, Sack and Wright)", (_METHOD,),
    official_url=FED_PAGE, documentation_url=FED_PAPER, methodology=METHODOLOGY,
    permissions=PermissionPolicy(
        Revision("board-nominal-curve-personal-research", "1"),
        tuple(UsagePermission(use, PermissionStatus.PERMITTED) for use in (
            DataUse.ACQUISITION, DataUse.RETAIN_RAW_BYTES, DataUse.RETAIN_NORMALIZED_OBSERVATIONS, DataUse.INTERNAL_RESEARCH,
        )),
        terms_url=FED_COPYRIGHT, license_reference="Board public-domain website policy for this unmarked staff publication",
        reviewed_on=date(2026, 12, 11), reviewer=Revision("moneylab-published-return-source-review", "1"),
        attribution="Federal Reserve Board staff, Gürkaynak, Sack and Wright, FEDS 2006-28",
    ),
    notes="Off-the-run nominal coupon securities. Treasury bills and floating-rate notes are excluded. "
          "Historical estimates are revised and publication is usually weekly.",
)


def _value(raw, native):
    if raw in ("NA", ""):
        return None, MissingReason.UNAVAILABLE if raw else MissingReason.BLANK
    if native == "TAU2" and raw == "-999.99":
        return None, MissingReason.SENTINEL
    if len(raw) > 64 or not _NUMBER.fullmatch(raw):
        raise AcquisitionError("invalid coefficient or published yield notation")
    return Decimal(raw), None


def _read_curves(data, *, first_on, as_of, artifact_id):
    if len(data) > _LIMIT:
        raise AcquisitionError("Board nominal curve CSV exceeds the reviewed size limit")
    columns = {name: [] for name in COLUMNS}
    try:
        reader = csv.reader(StringIO(data.decode("utf-8-sig"), newline=""), strict=True)
        preamble = []
        for raw in reader:
            row = tuple(item.strip() for item in raw)
            if row and row[0] == "Date":
                header = row
                break
            if any(row):
                preamble.append(tuple(" ".join(item.split()) for item in row))
            if len(preamble) > 12:
                raise AcquisitionError("Board nominal curve CSV has an unexpected preamble")
        else:
            raise AcquisitionError("Board nominal curve CSV is missing the Date header")
        if (len(header) != 1 + len(COLUMNS) or set(header[1:]) != set(COLUMNS)
                or len(preamble) != 1 + len(_CONVENTIONS) or not preamble[0][0].startswith("Note:")
                or tuple(preamble[1:]) != _CONVENTIONS):
            raise AcquisitionError("Board nominal curve columns or quotation conventions differ from the reviewed publication")

        cells = tuple((name, series_key(name),
                       CurveParameterObservation if name in PARAMETERS else Observation, columns[name])
                      for name in header[1:])
        dates = set()
        for raw in reader:
            if not raw:
                continue
            if len(raw) != len(header):
                raise AcquisitionError("Board nominal curve CSV contains a row with the wrong width")
            day = iso_date(raw[0].strip(), "Board curve observation date")
            if day in dates or not first_on <= day <= as_of or day.weekday() >= 5:
                raise AcquisitionError("Board nominal curve CSV has a duplicate or out-of-range observation date")
            dates.add(day)
            period = Period(day, day + _STEP)
            for (native, key, observation, output), cell in zip(cells, raw[1:]):
                try:
                    value, missing = _value(cell.strip(), native)
                    output.append(observation(
                        key, period, value, missing, Quality.ESTIMATED if value is not None else None,
                        source_on=day, artifact_content_id=artifact_id,
                    ))
                except HistoricalDataError as exc:
                    raise AcquisitionError(f"Board nominal curve {native} on {day}: {exc}") from None
    except (UnicodeError, csv.Error):
        raise AcquisitionError("Board nominal curve response is not well-formed UTF-8 CSV") from None

    if not dates or min(dates) != first_on:
        raise AcquisitionError("Board nominal curve CSV lacks its reviewed historical start")
    last = max(dates)
    if (as_of - last).days > 14:
        raise AcquisitionError("Board nominal curve publication is stale or truncated")
    weeks, days = divmod((last - first_on).days + 1, 7)
    expected = weeks * 5 + sum((first_on.weekday() + offset) % 7 < 5 for offset in range(days))
    if len(dates) != expected:
        raise AcquisitionError("Board nominal curve CSV omits an expected weekday row")
    if not any(row.value is not None and (last - row.period.start_on).days <= 7 for row in columns["SVENY01"]):
        raise AcquisitionError("Board nominal curve has no recent one-year fitted yield in the retrieved window")
    return columns, last, " ".join(preamble[0])


@dataclass(frozen=True, slots=True)
class FedNominalAdapter:
    first_on: date = FIRST_OBSERVATION
    source: SourceDefinition = SOURCE
    collection_id = FED_COLLECTION
    revision = Revision("board-nominal-curve-csv-adapter", "1")

    @property
    def sources(self):
        return (self.source,)

    def acquire(self, transport, *, acquired_at, as_of):
        source = self.source
        links = tuple(SourceSeries(source.revision, native) for native in COLUMNS)
        check_acquisition(source, links, normalize=True)
        data = transport.fetch(RequestPlan("Board nominal curve CSV", FED_CSV, FED_CSV, max_bytes=_LIMIT))
        payload = capture_artifact(
            data, source, links, name="feds200628.csv", format=ArtifactFormat.CSV, method=_METHOD,
            acquired_at=acquired_at, locator=FED_CSV,
            notes="The Date column keys observations. The native inventory identifies all 99 economic columns.",
        )
        columns, last, annotation = _read_curves(
            data, first_on=self.first_on, as_of=as_of, artifact_id=payload.artifact.content_id,
        )
        histories, windows, units = [], [], []
        for native, link in zip(COLUMNS, links):
            measurement, unit, title = column_convention(native)
            key = series_key(native)
            definition = SeriesDefinition(
                Revision(key, "1"), f"{native} · {title}", title, measurement, unit, Frequency.DAILY,
                Timing.POINT_IN_TIME, (link,), "USD", Adjustments(Seasonality.UNADJUSTED, PriceBasis.NOMINAL),
                METHODOLOGY, "Staff estimates. Published tenors and missing observations vary by date.",
            )
            histories.append(NormalizedSeries(definition, tuple(columns.pop(native)), Normalization(self.revision),
                                              (payload.artifact,), limitations=annotation))
            windows.append(RecheckedWindow(key, self.first_on, last))
            units.append((key, unit))
        return Candidate(self.sources, tuple(histories), (payload,), tuple(windows), tuple(units))
