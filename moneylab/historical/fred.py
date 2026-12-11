"""Opt-in FRED API access to reviewed Board of Governors rate series."""

from dataclasses import dataclass, field
from datetime import date
import json
from pathlib import Path
import re
from urllib.parse import urlencode

from moneylab.domain.values import Revision

from .acquisition import (
    AcquisitionError, AcquisitionSkipped, Candidate, RecheckedWindow, RequestPlan, capture_artifact,
    check_acquisition, iso_date, json_object, numeric_value,
)
from .government import BOARD_H15, FRED_SERIES, FRED_TERMS
from .provenance import AcquisitionMethod, ArtifactFormat, PermissionPolicy, SourceDefinition, SourceSeries
from .series import (
    Adjustments, Frequency, Measurement, MissingReason, Normalization, NormalizedSeries, Observation, PriceBasis,
    Seasonality, SeriesDefinition, Timing, Unit, period_containing,
)


_API = "https://api.stlouisfed.org/fred/"
_SERIES = dict(FRED_SERIES)
_MAX_PAGES = 100
_PAGE_SIZE = 10_000
_RATE_NORMALIZATION = Revision("fred-observations-adapter", "1")
_SOURCE = SourceDefinition(
    Revision("fred-government-rates", "2"), "Federal Reserve Board via FRED",
    "Selected government rate publications", (AcquisitionMethod.PUBLIC_API,),
    official_url=BOARD_H15, documentation_url="https://fred.stlouisfed.org/docs/api/fred/",
    methodology=Revision("federal-reserve-board-h15-selected-rates", "1"),
    notes="Board of Governors H.15 series distributed by Federal Reserve Bank of St. Louis.",
)


def _read_policies(path, key):
    try:
        data = path.read_bytes()
    except OSError:
        raise AcquisitionError("FRED authorization file could not be read") from None
    scoped = json_object(data, "FRED authorization file", secret=key)
    if not scoped or not scoped.keys() <= _SERIES.keys():
        raise AcquisitionError("FRED authorization must map supported native series IDs to permission policies")
    try:
        return {native: PermissionPolicy.from_json(json.dumps(policy)) for native, policy in scoped.items()}
    except ValueError:
        raise AcquisitionError("FRED native-series permission policy is invalid") from None


def _authorized_links(selected, policies, key, as_of):
    if any(key in policy.to_json() for policy in policies.values()):
        raise AcquisitionError("FRED permission evidence contains a credential")
    links = []
    for native in selected:
        policy = policies.get(native)
        if policy is None:
            raise AcquisitionSkipped(f"FRED {native} requires a native-series authorization policy")
        if (policy.terms_url != FRED_TERMS or not policy.license_reference or policy.reviewed_on is None
                or policy.reviewed_on > as_of or policy.reviewer is None):
            raise AcquisitionSkipped(f"FRED {native} policy must document applicable authorization, official terms and review")
        links.append(SourceSeries(_SOURCE.revision, native, policy))
    check_acquisition(_SOURCE, links, normalize=True)
    return links


def _request(transport, path, native, key, **options):
    label = f"FRED {native} {path}"
    query = urlencode({"series_id": native, "file_type": "json", **options})
    locator = f"{_API}{path}?{query}"
    plan = RequestPlan(label, locator, f"{locator}&{urlencode({'api_key': key})}")
    data = transport.fetch(plan)
    response = json_object(data, label, secret=key)
    if "error_code" in response or "error_message" in response:
        raise AcquisitionError(f"{label} returned a provider error")
    return response, data, locator


def _metadata(response, native, as_of):
    records = response.get("seriess")
    if not isinstance(records, list) or len(records) != 1 or not isinstance(records[0], dict):
        raise AcquisitionError("FRED returned an invalid series metadata response")
    item = records[0]
    if (item.get("id") != native or item.get("frequency_short") != "D" or item.get("units") != "Percent"
            or item.get("seasonal_adjustment_short") != "NSA"):
        raise AcquisitionError(f"FRED {native} metadata differs from the reviewed identity or conventions")
    first = iso_date(item.get("observation_start"), "FRED published start")
    last = iso_date(item.get("observation_end"), "FRED published end")
    updated = item.get("last_updated")
    if not isinstance(updated, str) or not re.fullmatch(
            r"[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2}[+-][0-9]{2}", updated):
        raise AcquisitionError(f"FRED {native} has an invalid source update date")
    vintage = iso_date(updated[:10], "FRED source update")
    if not first <= last <= as_of or vintage > as_of:
        raise AcquisitionError(f"FRED {native} has inconsistent published coverage or vintage")
    return first, last, vintage


def _page(response, native, first, last, as_of, offset, size, previous_count):
    count, rows = response.get("count"), response.get("observations")
    if (type(count) is not int or not 0 < count <= (last - first).days + 1
            or (previous_count is not None and count != previous_count)
            or type(response.get("offset")) is not int or response["offset"] != offset
            or type(response.get("limit")) is not int or response["limit"] != size
            or response.get("series_id", native) != native or response.get("units") != "lin"
            or response.get("sort_order") != "asc" or response.get("order_by") != "observation_date"
            or response.get("observation_start") != first.isoformat() or response.get("observation_end") != last.isoformat()
            or response.get("realtime_start") != as_of.isoformat() or response.get("realtime_end") != as_of.isoformat()
            or not isinstance(rows, list) or len(rows) != min(count - offset, size)):
        raise AcquisitionError(f"FRED {native} returned inconsistent or incomplete pagination")
    return count, rows


@dataclass(frozen=True, slots=True)
class FredAdapter:
    key: str | None = field(default=None, repr=False)
    policies: tuple[tuple[str, PermissionPolicy], ...] = field(default=(), repr=False)
    native_ids: tuple[str, ...] = ()
    page_size: int = _PAGE_SIZE
    policy_path: Path | None = None
    collection_id = _SOURCE.revision.id
    revision = Revision("fred-observations-adapter", "2")
    sources = (_SOURCE,)

    def acquire(self, transport, *, acquired_at, as_of):
        if not self.key or not self.native_ids or (not self.policies and self.policy_path is None):
            raise AcquisitionSkipped("FRED requires FRED_API_KEY, explicit series selection and native-series authorization")
        if not re.fullmatch(r"[a-z0-9]{32}", self.key):
            raise AcquisitionError("FRED_API_KEY must be a 32-character lowercase alphanumeric key")
        if (len(self.native_ids) != len(set(self.native_ids))
                or not set(self.native_ids) <= _SERIES.keys() or type(self.page_size) is not int
                or not 1 <= self.page_size <= _PAGE_SIZE):
            raise AcquisitionError("FRED acquisition requires a valid reviewed series selection and page size")
        policies = dict(self.policies)
        if (len(policies) != len(self.policies) or not policies.keys() <= _SERIES.keys()
                or (policies and self.policy_path is not None)):
            raise AcquisitionError("FRED authorization must use one policy per native series and a single configuration")
        if self.policy_path is not None:
            policies = _read_policies(self.policy_path, self.key)
        links = _authorized_links(self.native_ids, policies, self.key, as_of)
        series, payloads, windows = [], [], []
        for link in links:
            native = link.source_series_id
            response, data, locator = _request(transport, "series", native, self.key)
            first, last, vintage = _metadata(response, native, as_of)
            artifacts = [self._capture(data, locator, f"{native}-metadata.json", link, acquired_at, vintage)]
            previous_day, count = None, None
            observations = []
            for page in range(_MAX_PAGES):
                offset = page * self.page_size
                response, data, locator = _request(
                    transport, "series/observations", native, self.key, observation_start=first.isoformat(),
                    observation_end=last.isoformat(), realtime_start=as_of.isoformat(), realtime_end=as_of.isoformat(),
                    units="lin", output_type=1, order_by="observation_date", sort_order="asc",
                    limit=self.page_size, offset=offset,
                )
                count, rows = _page(response, native, first, last, as_of, offset, self.page_size, count)
                payload = self._capture(data, locator, f"{native}-{offset}.json", link, acquired_at, vintage)
                artifacts.append(payload)
                for row in rows:
                    if (not isinstance(row, dict) or row.get("realtime_start") != as_of.isoformat()
                            or row.get("realtime_end") != as_of.isoformat()):
                        raise AcquisitionError(f"FRED {native} returned an invalid observation record")
                    day = iso_date(row.get("date"), "FRED observation date")
                    if not first <= day <= last or (previous_day is not None and day <= previous_day):
                        raise AcquisitionError(f"FRED {native} returned an out-of-order, duplicate or out-of-range date")
                    raw = row.get("value")
                    value, missing = (None, MissingReason.SENTINEL) if raw == "." else (numeric_value(raw, percent=True), None)
                    observations.append(Observation(
                        f"fred-{native.lower()}", period_containing(day, Frequency.DAILY), value, missing, source_on=day,
                        artifact_content_id=payload.artifact.content_id,
                    ))
                    previous_day = day
                if len(observations) == count:
                    break
            if (len(observations) != count or not observations or observations[0].source_on != first
                    or previous_day != last or not any(item.value is not None for item in observations)):
                raise AcquisitionError(f"FRED {native} did not return the complete published date range")
            definition = SeriesDefinition(
                Revision(f"fred-{native.lower()}", "1"), _SERIES[native],
                "Published nominal annualized rate for the observation date.",
                Measurement.INTEREST_RATE, Unit.FRACTION, Frequency.DAILY, Timing.POINT_IN_TIME, (link,),
                "USD", Adjustments(Seasonality.UNADJUSTED, PriceBasis.NOMINAL), _SOURCE.methodology,
                "Source percent divided by 100. Source missing values and calendar gaps are preserved.",
            )
            series.append(NormalizedSeries(definition, tuple(observations), Normalization(_RATE_NORMALIZATION),
                                           tuple(item.artifact for item in artifacts)))
            payloads.extend(artifacts)
            windows.append(RecheckedWindow(definition.revision.id, first, last, authoritative_removals=True))
        units = tuple((item.definition.revision.id, Unit.PERCENT) for item in series)
        return Candidate(self.sources, tuple(series), tuple(payloads), tuple(windows), units)

    @staticmethod
    def _capture(data, locator, name, link, acquired_at, vintage):
        return capture_artifact(
            data, _SOURCE, (link,), name=name, format=ArtifactFormat.JSON, method=AcquisitionMethod.PUBLIC_API,
            acquired_at=acquired_at, locator=locator, vintage_on=vintage,
            notes="FRED series last-updated date. This does not date each original observation release.",
        )
