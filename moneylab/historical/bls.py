"""BLS public API acquisition of published monthly CPI-U reference levels."""

from dataclasses import dataclass, field
from datetime import date
import json
import re

from moneylab._calendar import month_boundary
from moneylab.domain.values import Revision

from .acquisition import (
    AcquisitionError, Candidate, RecheckedWindow, RequestPlan, capture_artifact, check_acquisition, check_credential,
    json_object, numeric_value,
)
from .government import BLS_SOURCE
from .imports import derive_index_changes
from .provenance import AcquisitionMethod, ArtifactFormat, SourceSeries
from .series import (
    Adjustments, Frequency, Measurement, MissingReason, Normalization, NormalizedSeries, Observation, PriceBasis,
    Quality, Seasonality, SeriesDefinition, Timing, Unit, period_containing,
)


_SERIES = {
    "CUUR0000SA0": (1913, "unadjusted", Seasonality.UNADJUSTED),
    "CUSR0000SA0": (1947, "adjusted", Seasonality.ADJUSTED),
}
_OCTOBER_2025 = date(2025, 10, 1)
_LEVEL_NORMALIZATION = Revision("bls-timeseries-adapter", "1")


def partition_years(native_starts, through_year, limit):
    """Newest first, splitting at changes in the expected native series inventory."""
    end = through_year
    while end >= min(native_starts.values()):
        active = tuple(key for key, begin in native_starts.items() if begin <= end)
        begin = max(end - limit + 1, max(native_starts[key] for key in active))
        yield begin, end, active
        end = begin - 1


def _provider_series(data, requested, label, secret):
    response = json_object(data, label, secret=secret)
    status = response.get("status")
    if status != "REQUEST_SUCCEEDED":
        reason = {"REQUEST_NOT_PROCESSED": "request was not processed (check daily quota)",
                  "INVALID_PARAMETERS": "request parameters were rejected",
                  "REQUEST_FAILED": "provider reported request failure"}.get(
                      status if isinstance(status, str) else None, "provider status was unsuccessful",
                  )
        raise AcquisitionError(f"{label}: {reason}")
    if response.get("message") != []:
        raise AcquisitionError(f"{label}: provider returned an unexpected advisory or warning")
    results = response.get("Results")
    records = results.get("series") if isinstance(results, dict) else None
    if not isinstance(records, list) or any(not isinstance(item, dict) for item in records):
        raise AcquisitionError(f"{label}: invalid BLS series envelope")
    ids = [item.get("seriesID") for item in records]
    if any(not isinstance(key, str) for key in ids) or len(ids) != len(requested) or set(ids) != set(requested):
        raise AcquisitionError(f"{label}: returned native series inventory differs from the request")
    return records


def _footnotes(raw):
    if not isinstance(raw, list) or any(not isinstance(note, dict) for note in raw):
        raise AcquisitionError("BLS observation has an invalid footnote field")
    notes = set()
    for note in raw:
        code, wording = note.get("code", ""), note.get("text", "")
        if (not isinstance(code, str) or not re.fullmatch(r"[A-Za-z0-9-]{0,12}", code)
                or not isinstance(wording, str) or len(wording) > 500
                or any(ord(ch) < 32 and ch not in "\t\r\n" for ch in wording)):
            raise AcquisitionError("BLS observation has an invalid footnote")
        wording = " ".join(wording.split())
        if code or wording:
            notes.add((code.upper(), wording))
    return tuple(sorted(notes))


def _parse_rows(rows, key, start_year, end_year, through, artifact_content_id):
    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
        raise AcquisitionError("BLS returned an invalid observation array")
    parsed, footnotes, latest, seen = {}, {}, [], set()
    for row in rows:
        year, period = row.get("year"), row.get("period")
        if (not isinstance(year, str) or not re.fullmatch(r"[0-9]{4}", year)
                or not start_year <= int(year) <= end_year or int(year) < _SERIES[key][0]
                or not isinstance(period, str) or re.fullmatch(r"M(?:0[1-9]|1[0-3])", period) is None):
            raise AcquisitionError("BLS returned an invalid year or period for the requested series")
        identity = (year, period)
        if identity in seen:
            raise AcquisitionError(f"BLS returned duplicate observations for {key} {year} {period}")
        seen.add(identity)
        if period == "M13":
            continue
        start = date(int(year), int(period[1:]), 1)
        if row.get("latest") in ("true", True):
            latest.append(start)
        if through is not None and start > through:
            continue
        notes = _footnotes(row.get("footnotes", []))
        codes = {code for code, _ in notes}
        raw = row.get("value")
        missing = MissingReason.UNAVAILABLE if raw == "-" else None
        value = None if missing is not None else numeric_value(raw)
        quality = None
        if value is not None:
            if "P" in codes or any("preliminary" in wording.lower() for _, wording in notes):
                quality = Quality.PROVISIONAL
            elif "R" in codes or any("revised" in wording.lower() for _, wording in notes):
                quality = Quality.REVISED
        parsed[start] = Observation(f"bls-{key.lower()}", period_containing(start, Frequency.MONTHLY),
                                    value, missing, quality, source_on=start, artifact_content_id=artifact_content_id)
        if notes:
            footnotes[start] = notes
    return parsed, footnotes, latest


def _validate_months(key, observed, begin, end):
    months = (end.year - begin.year) * 12 + end.month - begin.month + 1
    required = {month_boundary(begin, offset) for offset in range(months)}
    omitted = required - observed.keys() - {_OCTOBER_2025}
    if omitted:
        raise AcquisitionError(f"BLS {key} has an incomplete partition; missing {min(omitted):%Y-%m}")


@dataclass(frozen=True, slots=True)
class BlsAdapter:
    key: str | None = field(default=None, repr=False)
    start_year: int = 1913
    through: date | None = None
    collection_id = "bls-cpi"
    revision = Revision("bls-timeseries-adapter", "2")
    sources = (BLS_SOURCE,)

    def acquire(self, transport, *, acquired_at, as_of):
        key = check_credential(self.key, "BLS_API_KEY")
        if (type(self.start_year) is not int or not 1913 <= self.start_year <= as_of.year
                or (self.through is not None and (
                    type(self.through) is not date or self.through.day != 1
                    or not date(self.start_year, 1, 1) <= self.through <= as_of
                ))):
            raise AcquisitionError("BLS range must be within source coverage and end in a requested calendar month")
        finish = self.through or as_of.replace(day=1)
        starts = {native: max(self.start_year, info[0]) for native, info in _SERIES.items()}
        if finish.year < max(starts.values()):
            raise AcquisitionError("BLS collection must cover both selected CPI series")
        links = {native: SourceSeries(BLS_SOURCE.revision, native) for native in _SERIES}
        check_acquisition(BLS_SOURCE, links.values(), normalize=True)
        plans = tuple(partition_years(starts, finish.year, 20 if key else 10))
        if len(plans) > (500 if key else 25):
            raise AcquisitionError("BLS plan exceeds the documented daily request limit")
        endpoint = f"https://api.bls.gov/publicAPI/v{2 if key else 1}/timeseries/data/"
        data_by_series = {native: {} for native in _SERIES}
        notes_by_series = {native: {} for native in _SERIES}
        through_by_series = {}
        payloads = []
        for start_year, end_year, requested in plans:
            label = f"BLS CPI {start_year} to {end_year}"
            body = {"seriesid": requested, "startyear": str(start_year), "endyear": str(end_year)}
            if key:
                body["registrationkey"] = key
            # One attempt per API POST keeps requests within the preflight daily budget.
            plan = RequestPlan(label, endpoint, endpoint, json.dumps(body).encode(), retries=0)
            data = transport.fetch(plan)
            records = _provider_series(data, requested, label, key)
            payload = capture_artifact(
                data, BLS_SOURCE, tuple(links[native] for native in requested), name=f"cpi-{start_year}-{end_year}.json",
                format=ArtifactFormat.JSON, method=AcquisitionMethod.PUBLIC_API, acquired_at=acquired_at, locator=endpoint,
                notes=f"Requested calendar years {start_year} through {end_year}.",
            )
            for item in records:
                native = item["seriesID"]
                rows, notes, latest = _parse_rows(item.get("data"), native, start_year, end_year, self.through,
                                                  payload.artifact.content_id)
                if native not in through_by_series:
                    if self.through is None and (
                        len(latest) != 1 or not rows or latest[0] != max(rows) or latest[0] > finish
                        or latest[0] < month_boundary(finish, -3)
                    ):
                        raise AcquisitionError(f"BLS {native} latest period is unverified; supply --bls-through")
                    through_by_series[native] = self.through or latest[0]
                end = min(date(end_year, 12, 1), through_by_series[native])
                if any(day > end for day in rows):
                    raise AcquisitionError(f"BLS {native} returned observations beyond the verified period")
                _validate_months(native, rows, date(max(start_year, starts[native]), 1, 1), end)
                if rows.keys() & data_by_series[native].keys():
                    raise AcquisitionError(f"BLS {native} contains duplicate periods across partitions")
                data_by_series[native].update(rows)
                notes_by_series[native].update(notes)
            payloads.append(payload)

        series, windows = [], []
        for native, (_, slug, seasonality) in _SERIES.items():
            relevant = tuple(item.artifact for item in payloads if links[native] in item.artifact.source_series)
            annotations = "\n".join(
                f"BLS {native} {day:%Y-%m} [{code or 'no code'}] {wording}".rstrip()
                for day, footnotes in sorted(notes_by_series[native].items())
                for code, wording in footnotes
            )
            definition = SeriesDefinition(
                Revision(f"bls-{native.lower()}", "1"), f"CPI-U all items, {slug}",
                "Monthly U.S. city average CPI for all urban consumers, index reference-period level.",
                Measurement.CONSUMER_PRICE_INDEX, Unit.INDEX_POINTS, Frequency.MONTHLY, Timing.REFERENCE_PERIOD,
                (links[native],), "USD", Adjustments(seasonality, PriceBasis.NOMINAL), BLS_SOURCE.methodology,
                "1982–84 = 100. Annual averages excluded. Historical levels can be revised.",
            )
            observations = NormalizedSeries(definition, tuple(data_by_series[native].values()),
                                            Normalization(_LEVEL_NORMALIZATION), relevant, limitations=annotations)
            inflation = derive_index_changes(
                observations, Revision(f"bls-cpi-inflation-{slug}", "1"),
                name=f"CPI-U monthly inflation, {slug}", meaning="Simple change from the preceding CPI reference month.",
            )
            for item in (observations, inflation):
                series.append(item)
                windows.append(RecheckedWindow(item.definition.revision.id, date(starts[native], 1, 1),
                                                through_by_series[native]))
        units = tuple((item.definition.revision.id, Unit.INDEX_POINTS) for item in series if not item.normalization.inputs)
        return Candidate(self.sources, tuple(series), tuple(payloads), tuple(windows), units)
