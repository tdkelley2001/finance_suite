"""Offline fixtures for the reviewed Fama/French archive layouts."""

from dataclasses import replace
from datetime import date
from decimal import Context, Decimal, localcontext
from hashlib import sha256
from io import BytesIO, StringIO
import csv
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

from moneylab._calendar import month_boundary
from moneylab.historical.acquisition import AcquisitionError, AcquisitionSkipped
from moneylab.historical.french import FRENCH_SOURCES
from moneylab.historical.provenance import DataUse, PermissionStatus, UsagePermission
from moneylab.historical.refresh import RefreshState, Status, refresh
from moneylab.historical.revisions import Change
from moneylab.historical.series import Frequency, Measurement, MissingReason, Unit
from moneylab.historical.storage import HistoricalStore


_AS_OF = date(1928, 2, 1)
_ACQUIRED = "1928-02-01T00:00:00+00:00"
_AGAIN = "1928-02-02T00:00:00+00:00"
_VINTAGE = date(1927, 12, 1)
_US = FRENCH_SOURCES["french-us"]


class _Transport:
    def __init__(self, data):
        self.data = data
        self.requests = []

    def fetch(self, request):
        self.requests.append(request)
        return self.data


def _zip(member, data, compression=ZIP_DEFLATED):
    result = BytesIO()
    with ZipFile(result, "w", compression=compression) as archive:
        archive.writestr(member, data)
    return result.getvalue()


def _render(adapter, *, vintage=_VINTAGE, overrides=None, reorder=False, notes="Published benchmark methodology."):
    result = StringIO()
    writer = csv.writer(result)
    writer.writerow((f"This file was created using the {vintage:%Y%m} {adapter.database} database.",))
    writer.writerow((notes,))
    for table in adapter.tables:
        writer.writerow(())
        if table.heading:
            writer.writerow((table.heading,))
        if table.annotation_title:
            writer.writerow((table.annotation_title + " for the portfolio formation date.",))
            writer.writerow(("Synthetic method detail.",))
        columns = tuple(reversed(table.columns)) if reorder else table.columns
        writer.writerow(("", *columns))
        annual = table.frequency is Frequency.ANNUAL
        last = date(vintage.year - (vintage.month != 12), 1, 1) if annual else vintage
        day = table.start_on
        rows = []
        while day <= last:
            data = {"Mkt-RF": "2.40", "SMB": "-130.05", "HML": "1.23", "RF": "0.30"}
            for position, column in enumerate(table.columns):
                data.setdefault(column, str(position + 1))
            data.update((overrides or {}).get((table.id, day), {}))
            rows.append((day.strftime("%Y" if annual else "%Y%m"), *(data[name] for name in columns)))
            day = month_boundary(day, 12 if annual else 1)
        writer.writerows(reversed(rows) if reorder else rows)
    writer.writerow(())
    writer.writerow(("Copyright 1928 Eugene F. Fama and Kenneth R. French",))
    return result.getvalue().encode()


def _items(candidate):
    return {item.definition.revision.id: item for item in candidate.series}


class FrenchParsingTests(unittest.TestCase):
    def acquire(self, member, *, adapter=_US):
        transport = _Transport(_zip(adapter.member, member))
        return adapter.acquire(transport, acquired_at=_ACQUIRED, as_of=_AS_OF)

    def test_published_scope_units_inventory_and_exact_market_lineage(self):
        month = date(1926, 8, 1)
        member = _render(_US, overrides={("monthly-factors", month): {"Mkt-RF": "-2.40"}})
        candidate = self.acquire(member)
        items = _items(candidate)
        self.assertEqual(set(items), {
            "french-us-market-excess-return", "french-us-risk-free-return", "french-us-smb", "french-us-hml",
            "french-us-market-total-return",
        })
        market = items["french-us-market-excess-return"]
        risk_free = items["french-us-risk-free-return"]
        smb = items["french-us-smb"]
        total = items["french-us-market-total-return"]
        self.assertIs(market.definition.measurement, Measurement.MARKET_EXCESS_RETURN)
        self.assertIs(risk_free.definition.measurement, Measurement.RISK_FREE_RETURN)
        self.assertIs(smb.definition.measurement, Measurement.FACTOR_PREMIUM)
        self.assertIs(total.definition.measurement, Measurement.TOTAL_RETURN)
        self.assertIs(total.definition.unit, Unit.FRACTION)
        self.assertIs(total.definition.frequency, Frequency.MONTHLY)
        self.assertEqual(total.definition.currency, "USD")
        self.assertEqual(market.observations[0].value, Decimal("0.024"))
        self.assertEqual(risk_free.observations[0].value, Decimal("0.003"))
        self.assertEqual(smb.observations[0].value, Decimal("-1.3005"))
        self.assertEqual([row.value for row in total.observations[:2]], [Decimal("0.027"), Decimal("-0.021")])
        self.assertEqual(set(total.normalization.inputs), {market.reference, risk_free.reference})
        self.assertEqual(len(market.observations), 18)
        payload, = candidate.artifacts
        self.assertEqual(payload.artifact.sha256, sha256(payload.data).hexdigest())
        self.assertIn(_US.member, payload.artifact.notes)
        self.assertIn(sha256(member).hexdigest(), payload.artifact.notes)
        self.assertEqual(total.artifacts, (payload.artifact,))
        self.assertEqual(payload.artifact.vintage_on, _VINTAGE)
        self.assertEqual(len(payload.artifact.source_series), 8)
        self.assertIn("annual-factors/RF", {link.source_series_id for link in payload.artifact.source_series})
        self.assertIn("Published benchmark methodology.", risk_free.limitations)

    def test_missing_tokens_and_exact_precision_under_reduced_context(self):
        overrides = {
            ("monthly-factors", date(1926, 7, 1)): {"Mkt-RF": "-99.9900"},
            ("monthly-factors", date(1926, 8, 1)): {"RF": "-999"},
            ("monthly-factors", date(1926, 9, 1)): {"Mkt-RF": "2.3456789012345678912345", "RF": "0.30000000001"},
        }
        with localcontext(Context(prec=4)):
            result = _items(self.acquire(_render(_US, overrides=overrides)))
        total = result["french-us-market-total-return"]
        self.assertEqual([row.missing for row in total.observations[:2]], [MissingReason.SENTINEL] * 2)
        self.assertEqual(total.observations[2].value, Decimal("0.026456789012445678912345"))

    def test_reject_malformed_headers_duplicate_periods_and_truncation(self):
        member = _render(_US)
        first = b"192607,2.40,-130.05,1.23,0.30\r\n"
        cases = (
            (member.replace(b",Mkt-RF,SMB,HML,RF", b",SMB,SMB,HML,RF", 1), "columns"),
            (member.replace(first, first + first, 1), "duplicate period"),
            (member.replace(first, b"", 1), "gap or truncated coverage"),
            (member.replace(first, b"192613,2.40,-130.05,1.23,0.30\r\n", 1), "invalid source period"),
            (member.replace(first, b"192607,NaN,-130.05,1.23,0.30\r\n", 1),
             "French monthly-factors 1926-07-01:.*invalid decimal"),
            (member.split(b"Annual Factors", 1)[0], "expected annual-factors section"),
            (member + b"Unexpected Table\r\n", "unexpected trailing tables"),
            (member.replace(b"192712 CRSP", b"192801 CRSP"), "gap or truncated coverage"),
        )
        for bad, pattern in cases:
            with self.subTest(pattern=pattern), self.assertRaisesRegex(AcquisitionError, pattern):
                self.acquire(bad)

    def test_normalized_decimal_limits_and_market_bounds_report_source_context(self):
        for raw, error in (
            ("123456789012345678901234567", "French monthly-factors/Mkt-RF:.*fractional places"),
            ("-105", "French market total return:.*return below"),
        ):
            member = _render(_US, overrides={("monthly-factors", date(1926, 7, 1)): {"Mkt-RF": raw}})
            with self.subTest(raw=raw), self.assertRaisesRegex(AcquisitionError, error):
                self.acquire(member)

    def test_archive_member_identity_distinguishes_developed_ex_us(self):
        adapter = FRENCH_SOURCES["french-developed-ex-us"]
        transport = _Transport(_zip("Developed_3_Factors.csv", b"synthetic data"))
        with self.assertRaises(AcquisitionError):
            adapter.acquire(transport, acquired_at=_ACQUIRED, as_of=_AS_OF)
        self.assertEqual(transport.requests[0].url.rsplit("/", 1)[-1], "Developed_ex_US_3_Factors_CSV.zip")

    def test_value_weighted_monthly_ports_exclude_other_identifiable_tables(self):
        configured = FRENCH_SOURCES["french-us-size-value"]
        tables = tuple(replace(table, start_on=date(1927, 1, 1) if table.frequency is Frequency.ANNUAL else date(1926, 7, 1))
                       for table in configured.tables)
        adapter = replace(configured, tables=tables)
        member = _render(adapter, overrides={
            ("value-weighted-monthly", date(1926, 7, 1)): {"SMALL LoBM": "1.0867"},
            ("equal-weighted-monthly", date(1926, 7, 1)): {"SMALL LoBM": "3.1445"},
        })
        candidate = self.acquire(member, adapter=adapter)
        self.assertEqual(len(candidate.series), 6)
        self.assertTrue(all(series.definition.measurement is Measurement.TOTAL_RETURN for series in candidate.series))
        self.assertEqual(candidate.series[0].observations[0].value, Decimal("0.010867"))
        self.assertEqual(len(candidate.artifacts[0].artifact.source_series), 60)
        self.assertIn("operating-profitability/SMALL LoBM",
                      {link.source_series_id for link in candidate.artifacts[0].artifact.source_series})
        malformed = member.replace(b"Value Weight Average of BE_FYt-1/ME_June t",
                                   b"Value Weight Average of BE/ME Calculated")
        with self.assertRaisesRegex(AcquisitionError, "unexpected annotation title"):
            self.acquire(malformed, adapter=adapter)


class FrenchRefreshTests(unittest.TestCase):
    def test_reordered_repackaged_archive_is_analytically_equivalent(self):
        first = _zip(_US.member, _render(_US))
        second = _zip(_US.member, _render(_US, reorder=True, notes="  Published  benchmark methodology. "),
                      ZIP_STORED)
        with TemporaryDirectory() as directory:
            store = HistoricalStore(directory)
            published, = refresh(store, (_US,), _Transport(first), acquired_at=_ACQUIRED, as_of=_AS_OF)
            replay, = refresh(store, (_US,), _Transport(second), acquired_at=_AGAIN, as_of=_AS_OF)
            self.assertIs(published.status, Status.UPDATED)
            self.assertIs(replay.status, Status.UNCHANGED)
            self.assertEqual(replay.current, published.current)
            self.assertNotEqual(replay.artifacts, published.artifacts)
            self.assertEqual(len(store.list_releases()), 1)
            current = RefreshState(store).current(_US.collection_id)
            self.assertIs(current.assess_usage(DataUse.INTERNAL_RESEARCH).status, PermissionStatus.PERMITTED)
            self.assertIs(current.assess_usage(DataUse.PUBLIC_COMPUTATION).status, PermissionStatus.UNKNOWN)

    def test_revised_input_updates_derived_history_and_prior_release_remains(self):
        first = _render(_US)
        second = _render(_US, overrides={("monthly-factors", date(1926, 7, 1)): {"RF": "0.42"}},
                         notes="Updated published benchmark methodology.")
        with TemporaryDirectory() as directory:
            store = HistoricalStore(directory)
            old, = refresh(store, (_US,), _Transport(_zip(_US.member, first)), acquired_at=_ACQUIRED, as_of=_AS_OF)
            new, = refresh(store, (_US,), _Transport(_zip(_US.member, second)), acquired_at=_AGAIN, as_of=_AS_OF)
            self.assertIs(new.status, Status.UPDATED)
            self.assertEqual(new.previous, old.current)
            changes = {item.candidate.revision.id: item for item in new.changes}
            affected = changes["french-us-market-total-return"]
            self.assertIn(Change.REVISED, affected.categories)
            self.assertIn(Change.METADATA, affected.categories)
            self.assertEqual(affected.observations[0].difference, Decimal("0.0012"))
            failed, = refresh(store, (_US,), _Transport(_zip(_US.member, b"not a complete CSV")),
                              acquired_at="1928-02-03T00:00:00+00:00", as_of=_AS_OF)
            self.assertIs(failed.status, Status.FAILED)
            self.assertEqual(failed.current, new.current)
            historical = store.load_release(old.current.revision, expected_content_id=old.current.content_id)
            self.assertEqual(_items(historical)["french-us-market-total-return"].observations[0].value, Decimal("0.027"))

    def test_acquisition_and_normalized_retention_preflight(self):
        for use in (DataUse.ACQUISITION, DataUse.RETAIN_NORMALIZED_OBSERVATIONS):
            policy = _US.source.permissions
            blocked = UsagePermission(use, PermissionStatus.PROHIBITED)
            policy = replace(policy, rules=tuple(blocked if rule.use is use else rule for rule in policy.rules))
            adapter = replace(_US, source=replace(_US.source, permissions=policy))
            transport = _Transport(b"this cannot be retrieved")
            with self.subTest(use=use), self.assertRaisesRegex(AcquisitionSkipped, "prohibited"):
                adapter.acquire(transport, acquired_at=_ACQUIRED, as_of=_AS_OF)
            self.assertEqual(transport.requests, [])
