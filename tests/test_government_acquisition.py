"""Deterministic tests for government ingestion and local release decisions."""

from contextlib import redirect_stdout
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal
from email.message import Message
from io import BytesIO, StringIO
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

from moneylab.domain.values import Revision
from moneylab.historical.__main__ import main
from moneylab.historical.acquisition import (
    AcquisitionError, AcquisitionSkipped, Candidate, RecheckedWindow, RequestPlan, capture_artifact,
)
from moneylab.historical.bls import BlsAdapter, partition_years
from moneylab.historical.fred import FredAdapter
from moneylab.historical.government import BLS_SOURCE, FRED_TERMS, TREASURY_SOURCE
from moneylab.historical.provenance import (
    AcquisitionMethod, ArtifactFormat, DataUse, PermissionPolicy, PermissionStatus, RawRetention, SourceSeries,
    UsagePermission,
)
from moneylab.historical.refresh import RefreshReport, RefreshState, Status, refresh
from moneylab.historical.revisions import Change
from moneylab.historical.series import Measurement, MissingReason, Quality, Seasonality, Timing, Unit
from moneylab.historical.storage import HistoricalStore
from moneylab.historical.transport import HttpTransport
from moneylab.historical.treasury import TreasuryAdapter, _ARCHIVE_HEADERS, _parse_table


STAMP = "2026-12-04T12:00:00Z"
LATER = "2026-12-05T12:00:00Z"
TODAY = date(2026, 12, 5)
BLS_TODAY = date(2026, 7, 1)
SECRET = "sampletestcredentialxxxxxxxxxxxx"
UNADJUSTED = "CUUR0000SA0"
ADJUSTED = "CUSR0000SA0"


def _wire(value):
    return json.dumps(value).encode()


class StubTransport:
    def __init__(self, respond):
        self.respond = respond
        self.plans = []

    def fetch(self, plan):
        self.plans.append(plan)
        return self.respond(plan)


def _bls_response(plan, *, through=(2026, 4), february="110", change=None):
    request = json.loads(plan.body)
    records = []
    for native in request["seriesid"]:
        rows = []
        for year in range(int(request["startyear"]), int(request["endyear"]) + 1):
            for month in range(1, 14):
                if month != 13 and (year, month) > through:
                    continue
                value = {1: "100", 2: february, 3: "99"}.get(month, "101")
                notes = [{}]
                if (year, month) == (2025, 10) or (year, month) == (2026, 4):
                    value, notes = "-", [{"code": "X", "text": "Data unavailable"}]
                if (year, month) == (2026, 2):
                    notes = [{"code": "R", "text": "Revised"}]
                row = {"year": str(year), "period": f"M{month:02d}", "value": value, "footnotes": notes}
                if (year, month) == through:
                    row["latest"] = "true"
                rows.append(row)
        records.append({"seriesID": native, "data": list(reversed(rows))})
    if change:
        change(records)
    return _wire({"status": "REQUEST_SUCCEEDED", "message": [], "Results": {"series": records}})


def _treasury_file(start, end, *, archive=True, include_date=True):
    headers = (*_ARCHIVE_HEADERS, *(() if archive else ("1.5 Month",)))
    output = [",".join((("Date",) if include_date else ("Day",)) + headers)]
    day = start
    while day <= end:
        if day.weekday() < 5:
            values = ["N/A" if column == "30 Yr" and day.year == 2003 else "4.25" for column in headers]
            if day == date(2010, 10, 11):
                values = [""] * len(headers)
            output.append(",".join((day.strftime("%m/%d/%y" if archive else "%m/%d/%Y"), *values)))
        day += timedelta(days=1)
    return ("\n".join(output) + "\n").encode()


def _fred_policy():
    return replace(BLS_SOURCE.permissions, terms_url=FRED_TERMS,
                   license_reference="Synthetic provider authorization for offline tests only")


def _fred_adapter(*native_ids):
    return FredAdapter(SECRET, tuple((native, _fred_policy()) for native in native_ids), native_ids, page_size=2)


def _fred_response(plan):
    parsed = urlsplit(plan.locator)
    query = {name: values[0] for name, values in parse_qs(parsed.query).items()}
    native = query["series_id"]
    if parsed.path == "/fred/series":
        return _wire({"seriess": [{
            "id": native, "frequency_short": "D", "units": "Percent", "seasonal_adjustment_short": "NSA",
            "observation_start": "2026-12-01", "observation_end": "2026-12-03",
            "last_updated": "2026-12-04 16:15:00-06",
        }]})
    offset, size = map(int, (query["offset"], query["limit"]))
    scope = {key: query[key] for key in ("units", "sort_order", "order_by", "observation_start", "observation_end",
                                       "realtime_start", "realtime_end")}
    rows = [{"date": f"2026-12-0{i}", "value": value, "realtime_start": query["realtime_start"],
             "realtime_end": query["realtime_end"]} for i, value in enumerate(("4.25", ".", "4.30"), start=1)]
    return _wire({**scope, "count": len(rows), "limit": size, "offset": offset, "observations": rows[offset:offset + size]})


class BlsTests(unittest.TestCase):
    def test_partition_boundaries_quotas_and_exact_lineage(self):
        begins = {UNADJUSTED: 1913, ADJUSTED: 1947}
        for limit in (10, 20):
            ranges = tuple(partition_years(begins, 2026, limit))
            self.assertLess(len(ranges), 25)
            self.assertTrue(all(end - start < limit for start, end, _ in ranges))
            self.assertEqual(ranges[0][1], 2026)
            self.assertEqual(ranges[-1][0], 1913)
            self.assertTrue(all(left[0] - right[1] == 1 for left, right in zip(ranges, ranges[1:])))
        transport = StubTransport(_bls_response)
        candidate = BlsAdapter().acquire(transport, acquired_at=STAMP, as_of=BLS_TODAY)
        self.assertTrue(all("/v1/" in plan.url and plan.retries == 0 for plan in transport.plans))
        self.assertEqual(len(candidate.artifacts), len(transport.plans))
        self.assertEqual(candidate.series[0].observations[0].source_on, date(1913, 1, 1))
        self.assertEqual(candidate.series[2].observations[0].source_on, date(1947, 1, 1))
        for series in candidate.series:
            artifact_by_id = {artifact.content_id: artifact for artifact in series.artifacts}
            native = series.definition.sources[0]
            self.assertTrue(all(native in artifact_by_id[item.artifact_content_id].source_series
                                for item in series.observations))
        self.assertTrue(any(len(item.artifact.source_series) == 2 for item in candidate.artifacts))
        self.assertTrue(any(len(item.artifact.source_series) == 1 for item in candidate.artifacts))

    def test_reference_periods_exclusion_footnotes_and_cpi_math(self):
        candidate = BlsAdapter(start_year=2026).acquire(StubTransport(_bls_response), acquired_at=STAMP, as_of=BLS_TODAY)
        levels, inflation, adjusted, _ = candidate.series
        self.assertIs(levels.definition.timing, Timing.REFERENCE_PERIOD)
        self.assertIs(adjusted.definition.adjustments.seasonality, Seasonality.ADJUSTED)
        self.assertIs(inflation.definition.timing, Timing.CALENDAR_PERIOD)
        self.assertEqual(len(levels.observations), 4)
        self.assertIs(levels.observations[1].quality, Quality.REVISED)
        self.assertIn("BLS CUUR0000SA0 2026-02 [R] Revised", levels.limitations)
        self.assertIn("BLS CUUR0000SA0 2026-04 [X] Data unavailable", levels.limitations)
        self.assertEqual(inflation.limitations, levels.limitations)
        self.assertEqual(tuple(row.value for row in inflation.observations),
                         (None, Decimal("0.10"), Decimal("-0.10"), None))
        self.assertIs(levels.observations[-1].missing, MissingReason.UNAVAILABLE)
        self.assertEqual(inflation.normalization.inputs, (levels.reference,))

    def test_malformed_year_period_inventory_and_duplicate_are_rejected(self):
        corruptions = (
            lambda records: records[0].update(seriesID="unexpected"),
            lambda records: records[0]["data"][1].update(year=2026),
            lambda records: records[0]["data"][1].update(year="2030"),
            lambda records: records[0]["data"][1].update(period="M00"),
            lambda records: records[0]["data"].append(records[0]["data"][1]),
            lambda records: records[0]["data"].pop(1),
        )
        for mutate in corruptions:
            with self.subTest(mutate=mutate):
                transport = StubTransport(lambda plan: _bls_response(plan, change=mutate))
                with self.assertRaises(AcquisitionError):
                    BlsAdapter(start_year=2026).acquire(transport, acquired_at=STAMP, as_of=BLS_TODAY)
        for failure in (b"<html>unexpected</html>", _wire({"status": []}), _wire({"status": "REQUEST_NOT_PROCESSED"}),
                        _wire({"status": "REQUEST_SUCCEEDED", "message": ["example warning"]})):
            with self.assertRaises(AcquisitionError):
                BlsAdapter(start_year=2026).acquire(StubTransport(lambda plan: failure), acquired_at=STAMP, as_of=BLS_TODAY)

    def test_optional_key_and_echo(self):
        transport = StubTransport(_bls_response)
        candidate = BlsAdapter(key=SECRET, start_year=2026).acquire(transport, acquired_at=STAMP, as_of=BLS_TODAY)
        self.assertIn(SECRET, json.loads(transport.plans[0].body)["registrationkey"])
        self.assertIn("/v2/", transport.plans[0].url)
        for value in (*candidate.series, *candidate.sources, candidate.artifacts[0].artifact, transport.plans[0]):
            self.assertNotIn(SECRET, repr(value))
        with self.assertRaisesRegex(AcquisitionError, "credential-bearing") as context:
            BlsAdapter(key=SECRET, start_year=2026).acquire(
                StubTransport(lambda _plan: _wire({"echo": SECRET})), acquired_at=STAMP, as_of=BLS_TODAY,
            )
        self.assertNotIn(SECRET, str(context.exception))


class TreasuryTests(unittest.TestCase):
    def test_archive_and_current_downloads_preserve_every_column(self):
        def respond(plan):
            if "system/files" in plan.url:
                return _treasury_file(date(1990, 1, 1), date(2024, 12, 31))
            year = int(parse_qs(urlsplit(plan.url).query)["field_tdr_date_value"][0])
            return _treasury_file(date(year, 1, 1), min(date(year, 12, 31), TODAY), archive=False)

        transport = StubTransport(respond)
        candidate = TreasuryAdapter().acquire(transport, acquired_at=STAMP, as_of=TODAY)
        self.assertEqual(len(transport.plans), 3)
        self.assertEqual(len(candidate.series), 6)
        self.assertEqual(len(candidate.artifacts[-1].artifact.source_series), len(_ARCHIVE_HEADERS) + 1)
        for payload in candidate.artifacts:
            payload.artifact.verify(payload.data)
        any_rate = candidate.series[0]
        self.assertEqual(any_rate.observations[0].value, Decimal("0.0425"))
        self.assertIs(any_rate.definition.measurement, Measurement.INTEREST_RATE)
        self.assertIs(any_rate.definition.timing, Timing.POINT_IN_TIME)
        self.assertIs(any_rate.definition.unit, Unit.FRACTION)
        self.assertNotIn(date(1990, 1, 6), (row.source_on for row in any_rate.observations))
        self.assertIs(next(row for row in any_rate.observations if row.source_on == date(2010, 10, 11)).missing,
                      MissingReason.BLANK)
        thirty = candidate.series[-1]
        self.assertIs(next(row for row in thirty.observations if row.source_on == date(2003, 1, 1)).missing,
                      MissingReason.SENTINEL)

    def test_missing_columns_invalid_dates_and_duplicates(self):
        data = _treasury_file(date(2024, 12, 31), date(2024, 12, 31))
        for bad in (
            data.replace(b"Date", b"Day"), data.replace(b"3 Mo,", b"unknown,"),
            data.replace(b"12/31/24", b"12/32/24"), data + data.splitlines()[1] + b"\n",
            data.replace(b",4.25\n", b' ,"bad\n'), b"\xff",
        ):
            with self.subTest(bad=bad), self.assertRaises(AcquisitionError):
                _parse_table(bad, 1990, 2024, archive=True)
        adapter = TreasuryAdapter()
        with self.assertRaisesRegex(AcquisitionError, "incomplete"):
            adapter.acquire(StubTransport(lambda _plan: data), acquired_at=STAMP, as_of=TODAY)

    def test_ancillary_rights_apply_to_whole_file(self):
        policy = PermissionPolicy(Revision("ancillary", "1"),
                                  (UsagePermission(DataUse.RETAIN_RAW_BYTES, PermissionStatus.PROHIBITED),))
        native = (SourceSeries(TREASURY_SOURCE.revision, "10 Yr"),
                  SourceSeries(TREASURY_SOURCE.revision, "2 Mo", policy))
        artifact = capture_artifact(b"source bytes", TREASURY_SOURCE, native, name="test.csv",
                                    format=ArtifactFormat.CSV, method=AcquisitionMethod.PROGRAMMATIC_DOWNLOAD,
                                    acquired_at=STAMP, locator="https://example.test/test.csv")
        self.assertIs(artifact.artifact.retention, RawRetention.REFERENCE_ONLY)
        self.assertIsNone(artifact.data)
        self.assertEqual(len(artifact.artifact.source_series), 2)


class FredTests(unittest.TestCase):
    def test_key_and_explicit_rights_are_required_before_network(self):
        configured = _fred_adapter("DFF")
        for adapter in (FredAdapter(), replace(configured, policies=()), replace(configured, key=None),
                        replace(configured, native_ids=())):
            transport = StubTransport(_fred_response)
            with self.assertRaises(AcquisitionSkipped):
                adapter.acquire(transport, acquired_at=STAMP, as_of=TODAY)
            self.assertEqual(transport.plans, [])

    def test_dff_only_cli_uses_only_its_native_policy(self):
        with TemporaryDirectory() as directory:
            root = Path(directory) / "data"
            policy_path = Path(directory) / "authorization.json"
            policy_path.write_text(json.dumps({"DFF": json.loads(_fred_policy().to_json())}), encoding="utf-8")
            transport = StubTransport(_fred_response)
            output = StringIO()
            with (patch.dict(os.environ, {"FRED_API_KEY": SECRET}),
                  patch("moneylab.historical.__main__.HttpTransport", return_value=transport),
                  patch("moneylab.historical.__main__.refresh",
                        side_effect=lambda store, adapters, http: refresh(
                            store, adapters, http, acquired_at=LATER, as_of=TODAY,
                        )),
                  redirect_stdout(output)):
                status = main(["refresh", "--source", "fred", "--root", str(root),
                               "--fred-policy", str(policy_path), "--fred-series", "DFF"])
            self.assertEqual(status, 0)
            self.assertTrue(transport.plans)
            self.assertTrue(all(parse_qs(urlsplit(plan.locator).query)["series_id"] == ["DFF"]
                                for plan in transport.plans))
            dataset = RefreshState(HistoricalStore(root)).current(FredAdapter.collection_id)
            self.assertIsNone(dataset.release.sources[0].permissions)
            series, = dataset.series
            link, = series.definition.sources
            self.assertEqual((link.source_series_id, link.permissions), ("DFF", _fred_policy()))
            self.assertTrue(all(artifact.source_series == (link,) for artifact in series.artifacts))
            self.assertNotIn(SECRET, output.getvalue())

    def test_unlisted_or_ineligible_native_series_blocks_entire_request(self):
        configured = _fred_adapter("DFF", "DGS10")
        permitted = _fred_policy()
        for policy, diagnostic in (
            (None, "authorization policy"),
            (replace(permitted, rules=()), "unknown"),
            (replace(permitted, rules=(UsagePermission(DataUse.ACQUISITION, PermissionStatus.PROHIBITED),)),
             "prohibited"),
        ):
            policies = (("DFF", permitted),) if policy is None else (("DFF", permitted), ("DGS10", policy))
            transport = StubTransport(_fred_response)
            with self.subTest(diagnostic=diagnostic), self.assertRaisesRegex(AcquisitionSkipped, diagnostic) as failure:
                replace(configured, policies=policies).acquire(transport, acquired_at=LATER, as_of=TODAY)
            self.assertEqual(transport.plans, [])
            self.assertIn("DGS10", str(failure.exception))
            self.assertNotIn(SECRET, str(failure.exception))

    def test_multiple_series_publish_with_separate_policy_and_retention(self):
        dff = _fred_policy()
        treasury = replace(dff, license_reference="Synthetic Treasury-only authorization",
                           rules=tuple(rule for rule in dff.rules if rule.use is not DataUse.RETAIN_RAW_BYTES))
        adapter = replace(_fred_adapter("DFF", "DGS10"), policies=(("DFF", dff), ("DGS10", treasury)))
        with TemporaryDirectory() as directory:
            store = HistoricalStore(directory)
            transport = StubTransport(_fred_response)
            report, = refresh(store, (adapter,), transport, acquired_at=LATER, as_of=TODAY)
            self.assertIs(report.status, Status.UPDATED)
            self.assertEqual(len(transport.plans), 6)
            daily, yield_rate = RefreshState(store).current(adapter.collection_id).series
            self.assertEqual(daily.definition.sources[0].permissions, dff)
            self.assertEqual(yield_rate.definition.sources[0].permissions, treasury)
            self.assertTrue(all(item.retention is RawRetention.RETAINED for item in daily.artifacts))
            self.assertTrue(all(item.retention is RawRetention.REFERENCE_ONLY for item in yield_rate.artifacts))

    def test_flat_policy_duplicate_scope_and_credential_in_policy_fail_safely(self):
        payload = _fred_policy().to_json()
        encoded_secret = replace(_fred_policy(), license_reference=SECRET).to_json().replace("sample", "\\u0073ample")
        with TemporaryDirectory() as directory:
            path = Path(directory) / "authorization.json"
            adapter = FredAdapter(SECRET, native_ids=("DFF",), policy_path=path)
            for data in (payload, '{"DFF":' + payload + ',"DFF":' + payload + '}',
                         '{"DFF":' + encoded_secret + '}'):
                path.write_text(data, encoding="utf-8")
                transport = StubTransport(_fred_response)
                with self.assertRaises(AcquisitionError) as failure:
                    adapter.acquire(transport, acquired_at=LATER, as_of=TODAY)
                self.assertEqual(transport.plans, [])
                self.assertNotIn(SECRET, str(failure.exception))

    def test_pagination_date_units_missing_and_credential_hygiene(self):
        adapter = _fred_adapter("DGS10")
        transport = StubTransport(_fred_response)
        with TemporaryDirectory() as directory:
            store = HistoricalStore(directory)
            report, = refresh(store, (adapter,), transport, acquired_at=LATER, as_of=TODAY)
            self.assertIs(report.status, Status.UPDATED)
            series, = RefreshState(store).current(adapter.collection_id).series
            self.assertEqual(len(transport.plans), 3)
            self.assertEqual(series.definition.measurement, Measurement.INTEREST_RATE)
            self.assertEqual(series.observations[0].source_on, date(2026, 12, 1))
            self.assertEqual(series.observations[0].value, Decimal("0.0425"))
            self.assertIs(series.observations[1].missing, MissingReason.SENTINEL)
            self.assertEqual(report.coverage[0].vintage_dates, (date(2026, 12, 4),))
            for path in Path(directory).rglob("*"):
                if path.is_file():
                    self.assertNotIn(SECRET.encode(), path.read_bytes())
        for plan in transport.plans:
            self.assertIn(SECRET, plan.url)
            self.assertNotIn(SECRET, plan.locator + repr(plan))

    def test_bad_metadata_pagination_bad_dates_and_provider_errors(self):
        adapter = _fred_adapter("DGS10")
        corruptions = (
            (0, lambda payload: payload["seriess"][0].update(id="DGS2")),
            (0, lambda payload: payload["seriess"][0].update(units="Index")),
            (1, lambda payload: payload.update(count=900)),
            (1, lambda payload: payload.update(observations=[])),
            (2, lambda payload: payload.update(offset=0)),
            (2, lambda payload: payload["observations"][0].update(date="2026-12-02")),
            (2, lambda payload: payload.update(count=2)),
            (2, lambda payload: payload.update(error_code=429, error_message=SECRET)),
        )
        for index, corrupt in corruptions:
            def respond(plan):
                result = json.loads(_fred_response(plan))
                if len(transport.plans) == index + 1:
                    corrupt(result)
                return _wire(result)

            transport = StubTransport(respond)
            with self.subTest(corrupt=corrupt), self.assertRaises(AcquisitionError) as context:
                adapter.acquire(transport, acquired_at=LATER, as_of=TODAY)
            self.assertNotIn(SECRET, str(context.exception))


class TransportTests(unittest.TestCase):
    def test_failures_have_bounded_retries_and_safe_messages(self):
        class Response(BytesIO):
            def __init__(self, data, length=None):
                super().__init__(data)
                self.headers = Message()
                if length is not None:
                    self.headers["Content-Length"] = length

        def http_error(status, after=None):
            headers = Message()
            if after is not None:
                headers["Retry-After"] = after
            return HTTPError(f"https://example.test/?api_key={SECRET}", status, SECRET, headers, None)

        plan = RequestPlan("test data", "https://example.test", f"https://example.test/?api_key={SECRET}", retries=1)
        cases = (
            ([TimeoutError(), Response(b"ok", "2")], [1], b"ok"),
            ([http_error(503), Response(b"ok")], [1], b"ok"),
            ([http_error(429, "3"), Response(b"ok")], [3], b"ok"),
            ([http_error(429, "90")], [], "HTTP 429"),
            ([http_error(429)], [], "retry time"),
            ([http_error(403)], [], "HTTP 403"),
            ([http_error(302)], [], "HTTP 302"),
            ([TimeoutError(), TimeoutError()], [1], "timed out"),
            ([Response(b"too long")], [], "size limit"),
            ([Response(b"ok", "4")], [], "incomplete"),
            ([Response(b"ok", "-2")], [], "invalid content length"),
        )
        for effects, pauses, expected in cases:
            with self.subTest(expected=expected):
                waits = []
                transport = HttpTransport(max_bytes=5, pause=waits.append)
                with patch.object(transport.opener, "open", side_effect=effects) as opened:
                    if isinstance(expected, bytes):
                        self.assertEqual(transport.fetch(plan), expected)
                    else:
                        with self.assertRaisesRegex(AcquisitionError, expected) as context:
                            transport.fetch(plan)
                        self.assertNotIn(SECRET, str(context.exception))
                    self.assertEqual(opened.call_count, len(effects))
                    self.assertEqual(waits, pauses)


class RefreshTests(unittest.TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.store = HistoricalStore(self.directory.name)
        self.state = RefreshState(self.store)
        self.adapter = BlsAdapter(start_year=2026)

    def run_refresh(self, respond=_bls_response, stamp=STAMP, adapter=None):
        selected = adapter or self.adapter
        as_of = BLS_TODAY if selected.collection_id == self.adapter.collection_id else TODAY
        report, = refresh(self.store, (selected,), StubTransport(respond), acquired_at=stamp, as_of=as_of)
        self.assertEqual(RefreshReport.from_json(self.state.report_path(report.content_id).read_text()), report)
        return report

    def test_unchanged_event_keeps_exact_release_with_new_artifacts(self):
        initial = self.run_refresh()
        updated = self.run_refresh(stamp=LATER)
        self.assertIs(initial.status, Status.UPDATED)
        self.assertIs(updated.status, Status.UNCHANGED)
        self.assertEqual(initial.current, updated.current)
        self.assertNotEqual(initial.artifacts, updated.artifacts)
        self.assertEqual(tuple(item.reference for item in initial.coverage),
                         tuple(item.reference for item in updated.coverage))
        self.assertEqual(len(self.store.list_releases()), 1)
        self.assertTrue(all(item.categories == (Change.UNCHANGED,) for item in updated.changes))
        accepted = self.state.current(self.adapter.collection_id)
        self.assertEqual(accepted.release.series, self.store.load_release(initial.current.revision).release.series)

    def test_bls_annotation_equivalence_ignores_wire_format_and_order(self):
        def extra_notes(records):
            for record in records:
                row = next(row for row in record["data"] if row["period"] == "M02")
                row["footnotes"].append({"code": "S", "text": "Reference series note"})

        initial = self.run_refresh(lambda plan: _bls_response(plan, change=extra_notes))

        def reformat(plan):
            response = json.loads(_bls_response(plan, change=extra_notes))
            records = response["Results"]["series"]
            records.reverse()
            for record in records:
                record["data"].reverse()
                row = next(row for row in record["data"] if row["period"] == "M02")
                row["footnotes"].reverse()
                row["footnotes"].append({})
                row["footnotes"].append({"code": "s", "text": "  Reference  series\tnote  "})
            return json.dumps(response, sort_keys=True, indent=2).encode()

        later = self.run_refresh(reformat, LATER)
        self.assertIs(later.status, Status.UNCHANGED)
        self.assertEqual(later.current, initial.current)
        first_artifact, = initial.artifacts
        later_artifact, = later.artifacts
        self.assertNotEqual(self.store.load_artifact(first_artifact).sha256,
                            self.store.load_artifact(later_artifact).sha256)

    def test_bls_changed_wording_updates_only_its_native_series_and_derived_history(self):
        initial = self.run_refresh()

        def revise(records):
            record = next(record for record in records if record["seriesID"] == UNADJUSTED)
            row = next(row for row in record["data"] if row["period"] == "M02")
            row["footnotes"][0]["text"] = "Revised to correct the published reference index"

        updated = self.run_refresh(lambda plan: _bls_response(plan, change=revise), LATER)
        self.assertIs(updated.status, Status.UPDATED)
        self.assertEqual(updated.previous, initial.current)
        for index, item in enumerate(updated.changes):
            self.assertEqual(item.categories, (Change.METADATA,) if index < 2 else (Change.UNCHANGED,))
            self.assertTrue(item.semantics_compatible)
            self.assertEqual(item.observations, ())
        self.assertIn("BLS CUUR0000SA0 2026-02 [R] Revised to correct the published reference index",
                      updated.coverage[0].limitations)
        prior = self.store.load_release(initial.current.revision, expected_content_id=initial.current.content_id)
        before = next(item for item in prior.series if item.definition.revision.id == "bls-cuur0000sa0")
        self.assertIn("BLS CUUR0000SA0 2026-02 [R] Revised\n", before.limitations)
        self.assertNotIn("correct the published", before.limitations)

    def test_bls_added_and_removed_text_only_annotations_trigger_releases(self):
        def annotate(records):
            row = next(row for row in records[1]["data"] if row["period"] == "M01")
            row["footnotes"] = [{"text": "Reference sample differs from previous months"}]

        original = self.run_refresh()
        added = self.run_refresh(lambda plan: _bls_response(plan, change=annotate), LATER)
        removed = self.run_refresh(stamp=LATER)
        for report, expected_previous in ((added, original), (removed, added)):
            self.assertIs(report.status, Status.UPDATED)
            self.assertEqual(report.previous, expected_previous.current)
            self.assertEqual(report.changes[2].categories, (Change.METADATA,))
        annotation = "BLS CUSR0000SA0 2026-01 [no code] Reference sample differs from previous months"
        self.assertIn(annotation, added.coverage[2].limitations)
        self.assertNotIn(annotation, removed.coverage[2].limitations)
        self.assertEqual(len(self.store.list_releases()), 3)

    def test_new_and_revised_periods_preserve_prior_and_update_both_derived_months(self):
        initial = self.run_refresh()
        updated = self.run_refresh(lambda plan: _bls_response(plan, through=(2026, 5), february="120"), LATER)
        self.assertIs(updated.status, Status.UPDATED)
        self.assertEqual(initial.current, updated.previous)
        self.assertNotEqual(initial.current, updated.current)
        self.assertEqual(len(self.store.list_releases()), 2)
        levels, inflation = updated.changes[:2]
        level_revision, new_period = levels.observations
        self.assertEqual((level_revision.previous.value, level_revision.candidate.value, level_revision.difference),
                         (Decimal(110), Decimal(120), Decimal(10)))
        self.assertEqual(new_period.category, Change.NEW)
        self.assertEqual([item.period.start_on.month for item in inflation.observations if item.category is Change.REVISED],
                         [2, 3])
        self.assertEqual(self.state.current(self.adapter.collection_id).release.content_id, updated.current.content_id)
        prior = self.store.load_release(initial.current.revision, expected_content_id=initial.current.content_id)
        original = next(item for item in prior.series if item.definition.revision.id == "bls-cuur0000sa0")
        self.assertEqual(original.observations[1].value, Decimal("110"))

    def test_intermediate_failure_does_not_publish_and_other_sources_continue(self):
        self.adapter = BlsAdapter(start_year=2001, through=date(2026, 4, 1))
        initial = self.run_refresh()
        calls = 0

        def fail_second(plan):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise AcquisitionError("fixture partition unavailable")
            return _fred_response(plan) if "stlouisfed" in plan.url else _bls_response(plan)

        fred = _fred_adapter("DGS10")
        failed, success = refresh(self.store, (self.adapter, fred), StubTransport(fail_second),
                                  acquired_at=LATER, as_of=TODAY)
        self.assertIs(failed.status, Status.FAILED)
        self.assertEqual(failed.current, initial.current)
        self.assertIs(success.status, Status.UPDATED)
        self.assertEqual(len(self.store.list_releases()), 2)

    def test_validated_removal_and_both_missing_transitions(self):
        def response(plan, values):
            payload = json.loads(_fred_response(plan))
            if "count" in payload:
                query = parse_qs(urlsplit(plan.locator).query)
                offset, size = payload["offset"], payload["limit"]
                payload["count"] = len(values)
                payload["observations"] = [
                    {"date": f"2026-12-0{day}", "value": value, "realtime_start": query["realtime_start"][0],
                     "realtime_end": query["realtime_end"][0]}
                    for day, value in values[offset:offset + size]
                ]
            return _wire(payload)

        fred = _fred_adapter("DGS10")
        self.run_refresh(_fred_response, adapter=fred)
        second = self.run_refresh(lambda plan: response(plan, [(1, "."), (2, "4.25"), (3, "4.30")]), LATER, fred)
        self.assertEqual([item.category for item in second.changes[0].observations], [Change.MISSING, Change.RESOLVED])
        third = self.run_refresh(lambda plan: response(plan, [(1, "."), (3, "4.30")]), LATER, fred)
        self.assertEqual(third.changes[0].observations[0].category, Change.REMOVED)
        failed = self.run_refresh(lambda plan: response(plan, [(2, "4.30"), (3, "4.30")]), LATER, fred)
        self.assertIs(failed.status, Status.FAILED)
        self.assertEqual(failed.current, third.current)

    def test_permission_metadata_changes_and_incompatible_differences(self):
        base = _fred_adapter("DGS10")
        initial = self.run_refresh(_fred_response, adapter=base)
        policy = _fred_policy()
        new_policy = replace(policy, rules=policy.rules + (
            UsagePermission(DataUse.PUBLIC_COMPUTATION, PermissionStatus.PROHIBITED),
        ))
        eligible = self.run_refresh(_fred_response, LATER, replace(base, policies=(("DGS10", new_policy),)))
        self.assertIs(eligible.status, Status.UPDATED)
        self.assertIn(Change.PERMISSIONS, eligible.changes[0].categories)
        self.assertEqual(eligible.previous, initial.current)
        blocked = replace(new_policy, rules=tuple(rule for rule in new_policy.rules if rule.use is not DataUse.INTERNAL_RESEARCH))
        denied = self.run_refresh(_fred_response, LATER, replace(base, policies=(("DGS10", blocked),)))
        self.assertIs(denied.status, Status.SKIPPED)
        self.assertEqual(denied.current, eligible.current)

        class ChangedConvention:
            collection_id = base.collection_id
            revision = base.revision

            def acquire(self, transport, **options):
                candidate = replace(base, policies=(("DGS10", new_policy),)).acquire(transport, **options)
                original, = candidate.series
                definition = replace(original.definition, currency="CAD", unit=Unit.PERCENT,
                                     timing=Timing.PERIOD_AVERAGE,
                                     construction=Revision("revised-quotation", "1"))
                rows = (replace(original.observations[0], value=Decimal("4.26"), quality=Quality.REVISED),
                        *original.observations[1:])
                return replace(candidate, series=(replace(original, definition=definition, observations=rows),))

        changed = self.run_refresh(_fred_response, LATER, ChangedConvention())
        self.assertIs(changed.status, Status.UPDATED)
        self.assertIn(Change.METADATA, changed.changes[0].categories)
        self.assertFalse(changed.changes[0].semantics_compatible)
        self.assertIsNone(changed.changes[0].observations[0].difference)

    def test_fred_unauthorized_failure_and_narrower_selection_keep_release(self):
        base = _fred_adapter("DFF", "DGS10")
        initial = self.run_refresh(_fred_response, adapter=base)
        transport = StubTransport(_fred_response)
        reduced_scope = _fred_adapter("DFF")
        unauthorized = replace(reduced_scope, native_ids=base.native_ids)
        report, = refresh(self.store, (unauthorized,), transport, acquired_at=LATER, as_of=TODAY)
        self.assertIs(report.status, Status.SKIPPED)
        self.assertEqual(transport.plans, [])
        self.assertNotIn(SECRET, report.to_json())
        self.assertEqual(report.current, initial.current)
        failed = self.run_refresh(_fred_response, LATER, reduced_scope)
        self.assertIs(failed.status, Status.FAILED)
        self.assertEqual(failed.current, initial.current)
        self.assertEqual(self.store.list_releases(), (initial.current,))
        self.assertEqual(self.state.current(base.collection_id).release.content_id, initial.current.content_id)

    def test_corrupt_pointer_and_failed_atomic_replace_retain_exact_release(self):
        self.assertIsNone(self.state.current(self.adapter.collection_id))
        initial = self.run_refresh()
        with patch("moneylab.historical.refresh.os.replace", side_effect=OSError("interrupted")):
            failed = self.run_refresh(lambda plan: _bls_response(plan, february="120"), LATER)
        self.assertIs(failed.status, Status.FAILED)
        self.assertEqual(self.state.current(self.adapter.collection_id).release.content_id, initial.current.content_id)
        pointer, = (Path(self.directory.name) / "current").glob("*.json")
        pointer.write_text("{}", encoding="utf-8")
        bad = self.run_refresh(stamp=LATER)
        self.assertIs(bad.status, Status.FAILED)
        self.assertEqual(pointer.read_text(), "{}")
        self.store.load_release(initial.current.revision, expected_content_id=initial.current.content_id)

    def test_local_writer_lock_is_collection_scoped(self):
        with self.state.locked(self.adapter.collection_id):
            with self.assertRaisesRegex(AcquisitionError, "already being refreshed"):
                with RefreshState(self.store).locked(self.adapter.collection_id):
                    self.fail("second writer acquired the same collection")
            with RefreshState(self.store).locked("another-collection"):
                self.assertIsNone(self.state.current("another-collection"))
        with self.state.locked(self.adapter.collection_id):
            self.assertIsNone(self.state.current(self.adapter.collection_id))

    def test_quality_change_preserves_value_and_is_reported(self):
        initial = self.run_refresh()

        def revised(plan):
            def change(records):
                for record in records:
                    row = next(row for row in record["data"] if row["period"] == "M02")
                    row["footnotes"] = [{"code": "P", "text": "Preliminary"}]

            return _bls_response(plan, change=change)

        updated = self.run_refresh(revised, LATER)
        self.assertIs(updated.status, Status.UPDATED)
        self.assertEqual(updated.previous, initial.current)
        change, = updated.changes[0].observations
        self.assertEqual(change.previous.value, change.candidate.value)
        self.assertIs(change.previous.quality, Quality.REVISED)
        self.assertIs(change.candidate.quality, Quality.PROVISIONAL)
        self.assertIs(change.category, Change.METADATA)

    def test_candidate_cannot_shrink_validated_coverage(self):
        initial = self.run_refresh()
        delegate = self.adapter

        class Incomplete:
            collection_id = delegate.collection_id
            revision = delegate.revision

            def acquire(self, transport, **options):
                candidate = delegate.acquire(transport, **options)
                series = candidate.series[0]
                shortened = replace(series, observations=series.observations[1:])
                derived = replace(candidate.series[1], normalization=replace(candidate.series[1].normalization,
                                                                            inputs=(shortened.reference,)))
                return Candidate(candidate.sources, (shortened, derived, *candidate.series[2:]), candidate.artifacts,
                                 (RecheckedWindow(series.definition.revision.id, date(2026, 2, 1), date(2026, 4, 1)),
                                  *candidate.rechecked[1:]))

        failed = self.run_refresh(stamp=LATER, adapter=Incomplete())
        self.assertIs(failed.status, Status.FAILED)
        self.assertEqual(failed.current, initial.current)

    def test_offline_ordinary_historical_import_does_not_load_adapters(self):
        script = """
import sys
import moneylab.historical
from moneylab.historical.imports import derive_index_changes
from moneylab.historical.storage import HistoricalStore
for name in ('streamlit', 'supabase', 'moneylab.historical.transport', 'moneylab.historical.bls',
             'moneylab.historical.treasury', 'moneylab.historical.fred', 'moneylab.historical.refresh'):
    assert name not in sys.modules, name
"""
        process = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, check=False)
        self.assertEqual(process.returncode, 0, process.stderr)
