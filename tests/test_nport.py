"""Small synthetic SEC fields and licensed-publication layout. No provider calls."""

from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
import tempfile
import unittest
from urllib.request import Request

import pyarrow as pa
import pyarrow.parquet as pq

from moneylab.historical._records import HistoricalDataError
from moneylab.historical.acquisition import AcquisitionError, AcquisitionSkipped, ArtifactPayload
from moneylab.historical.funds import BY_TICKER, FUNDS, select_evidence
from moneylab.historical.nport import quarter_fields
from moneylab.historical.nport_publication import (
    API, HUB, REVIEWED_REVISION, SLUG, SOURCE, NPortAdapter, _PartitionRedirect, _file_list, _read_fields,
)
from moneylab.historical.provenance import DataUse, PermissionStatus, RawRetention, ScopedRawArtifact
from moneylab.historical.refresh import RefreshState, Status, refresh
from moneylab.historical.revisions import Change, compare
from moneylab.historical.series import (
    CostBasis, Distributions, FiledReturnObservation, Measurement, MissingReason, Quality, Unit,
)
from moneylab.historical.storage import HistoricalStore


TODAY = date(2026, 12, 12)
STAMP = "2026-12-12T01:00:00Z"
LATER = "2026-12-12T01:10:00Z"
DAY = timedelta(days=1)
BND = BY_TICKER["BND"]


def fixture(fund=BND, quarter="2020q2", number=1):
    year, first = int(quarter[:4]), int(quarter[-1]) * 3 - 2
    filing = date(year, first, 1) + timedelta(days=45)
    end = date(year, first, 1) - DAY
    acc = f"0000000001-{year % 100:02d}-{int(quarter[-1]) * 100 + number:06d}"
    header = dict(accession_number=acc, registrant_cik=fund.cik, series_id=fund.series, series_name=fund.names[0],
                  form_type="NPORT-P", is_amendment=False, report_date=end, filed_date=filing, source_quarter=quarter)
    rows = []
    for index, value in enumerate((2.5, None, -1.75), 1):
        start = date(end.year, end.month + index - 3, 1)
        month_end = (start.replace(day=28) + timedelta(days=4)).replace(day=1) - DAY
        rows.append(dict(accession_number=acc, series_id=fund.series, class_id=fund.share_class, filed_date=filing,
                         month_end=month_end, source_quarter=quarter, month_index=index, total_return_pct=value))
    return header, rows


def encode(records):
    types = {str: pa.large_string(), float: pa.float64(), date: pa.date32(), bool: pa.bool_(), int: pa.int32()}
    schema = pa.schema([(key, types[type(value)]) for key, value in records[0].items()])
    stream = pa.BufferOutputStream()
    pq.write_table(pa.Table.from_pylist(records, schema=schema), stream)
    return stream.getvalue().to_pybytes()


class Publication:
    def __init__(self):
        self.files = {}
        self.requests = []
        self.inventory = dict(id=SLUG, sha=REVIEWED_REVISION, gated=False, private=False,
                              cardData={"license": "apache-2.0"}, lastModified="2026-12-07T00:00:00Z", siblings=[])
        for year in range(2019, 2027):
            for q in range(1, 5):
                quarter = f"{year}q{q}"
                if not "2019q4" <= quarter <= "2026q3":
                    continue
                headers, results = [], []
                for i, fund in enumerate(FUNDS):
                    header, rows = fixture(fund, quarter, i)
                    if fund.first_full_month and header["report_date"] < date(2020, 5, 1):
                        continue
                    headers.append(header)
                    results.extend(rows)
                # A different share class of the same fund cannot supply the selected class's return.
                other = next(row for row in results if row["class_id"] == BND.share_class)
                results.append(dict(other, class_id="C000007063", total_return_pct=99.))
                for kind, table in (("filings", headers), ("returns", results)):
                    path = f"data/{kind}/kind={quarter}/part-00000.parquet"
                    data = encode(table)
                    self.files[path] = data
                    self.inventory["siblings"].append(dict(rfilename=path, size=len(data),
                                                           lfs=dict(size=len(data), sha256=sha256(data).hexdigest())))

    def fetch(self, plan):
        self.requests.append(plan)
        if plan.url == API + REVIEWED_REVISION + "?blobs=true":
            return json.dumps(self.inventory).encode()
        return self.files[plan.url.split("/" + REVIEWED_REVISION + "/")[1]]


class NPortEvidenceTests(unittest.TestCase):
    def read(self, header, rows):
        return quarter_fields([header], rows, "2020q2", TODAY, "meta.parquet", "returns.parquet")

    def test_identifiers_and_month_positions_do_not_follow_the_submission_date(self):
        header, rows = fixture()
        fields = self.read(header, rows[::-1])
        self.assertEqual(BND.native_id, "0000794105/S000002564/C000046844/B.5.a")
        self.assertEqual([end for _, end, _ in fields], [date(2020, 3, 31), date(2020, 2, 29), date(2020, 1, 31)])
        self.assertEqual(fields[0][2].reported_percent, Decimal("-1.75"))
        self.assertEqual(fields[0][2].filed_on, date(2020, 5, 16))
        self.assertEqual(fields[0][2].report_on, date(2020, 3, 31))

    def test_late_quarter_publication_does_not_shift_returns(self):
        header, rows = fixture(quarter="2023q2")
        # 2023-12-31 was Sunday. Friday's late filings can land in 2024Q1.
        def posted(day):
            changes = dict(filed_date=day, source_quarter="2024q1")
            return quarter_fields([dict(header, **changes)], [dict(row, **changes) for row in rows],
                                  "2024q1", TODAY, "2024q1-filings.parquet", "2024q1-returns.parquet")

        self.assertEqual(posted(date(2023, 12, 29))[-1][1], date(2023, 3, 31))
        with self.assertRaises(AcquisitionError):
            posted(date(2023, 12, 28))

    def test_unreviewed_identity_schema_and_malformed_filing_dates_fail(self):
        header, rows = fixture()
        for key, value in (("registrant_cik", "0001100663"), ("series_id", "S000000000"),
                           ("series_name", "Different objective"), ("accession_number", None),
                           ("form_type", "N-MFP"), ("is_amendment", True), ("filed_date", date(2019, 5, 1)),
                           ("report_date", date(2020, 3, 17)), ("report_date", None)):
            with self.subTest(key=key), self.assertRaises(AcquisitionError):
                self.read(dict(header, **{key: value}), rows)
        for key, value in (("month_index", 3), ("month_end", date(2020, 3, 31)),
                           ("class_id", "C000007063"), ("series_id", "S000004361"),
                           ("source_quarter", "2019q3"), ("filed_date", TODAY), ("accession_number", "wrong")):
            with self.subTest(key=key), self.assertRaises(AcquisitionError):
                self.read(header, [dict(rows[0], **{key: value}), *rows[1:]])

    def test_required_fields_and_numeric_limits(self):
        header, rows = fixture()
        for value in (float("nan"), float("inf"), -101., 1e-14, "4.0", True):
            with self.subTest(value=value), self.assertRaises(AcquisitionError):
                self.read(header, [dict(rows[0], total_return_pct=value), *rows[1:]])
        for bad in (rows[:2], rows + [rows[0]], []):
            with self.assertRaises(AcquisitionError):
                self.read(header, bad)
        with self.assertRaises(AcquisitionError):
            self.read(header, [dict(row, class_id=None) for row in rows])
        self.assertIsNone(self.read(header, rows)[1][2].reported_percent)

    def test_explicit_amendment_and_corroboration_preserve_all_accessions(self):
        original = self.read(*fixture())[0][2]
        second = replace(original, accession="0000000001-20-000901", filed_on=original.filed_on + DAY)
        self.assertEqual(select_evidence([second, original]), (original, second))
        amendment = replace(second, form="NPORT-P/A", reported_percent=Decimal("4"))
        self.assertEqual(select_evidence([original, amendment]), (amendment, original))
        corrected = replace(amendment, accession="0000000001-20-000902", reported_percent=None,
                            filed_on=second.filed_on + DAY)
        self.assertEqual(select_evidence([amendment, corrected, original])[0], corrected)
        self.assertEqual(select_evidence([original, amendment]), select_evidence([amendment, original]))

    def test_conflicting_or_ambiguous_reports_stop_publication(self):
        original = self.read(*fixture())[0][2]
        other = replace(original, accession="0000000001-20-000900", reported_percent=Decimal("0"))
        amended = replace(other, form="NPORT-P/A", filed_on=TODAY)
        for fields in ([original, original], [original, other], [original, replace(other, report_on=date(2020, 2, 29))],
                       [original, amended, replace(amended, accession="another", reported_percent=None)],
                       [amended, replace(original, report_on=date(2020, 2, 29))]):
            with self.assertRaises(HistoricalDataError):
                select_evidence(fields)

    def test_reviewed_bill_fund_alias_retains_its_class_and_exact_label(self):
        fund = BY_TICKER["BIL"]
        header, rows = fixture(fund)
        for name in fund.names:
            item, _, field = self.read(dict(header, series_name=name), rows)[0]
            self.assertEqual(item.share_class, "C000047963")
            self.assertEqual(field.reported_name, name)


class PublicationTests(unittest.TestCase):
    def test_recheck_detects_new_filing_even_when_dates_and_values_match(self):
        from moneylab.domain.values import Revision
        from moneylab.historical.releases import DatasetRelease, LoadedDataset

        candidate = NPortAdapter().acquire(Publication(), acquired_at=STAMP, as_of=TODAY)
        series = next(item for item in candidate.series if item.definition.revision.id == BND.key)
        release = DatasetRelease(Revision("test", "1"), STAMP, (series.reference,), candidate.sources)
        original = LoadedDataset(release, (series,))
        first, *others = series.observations
        updated = replace(first, filings=(replace(first.filings[0], accession="0000000002-19-000123"),))
        changed = replace(series, observations=(updated, *others))
        diff, = compare(original, replace(candidate, series=(changed,)))
        self.assertEqual(diff.categories, (Change.METADATA,))
        self.assertEqual(len(diff.observations), 1)
        self.assertEqual(diff.observations[0].previous, diff.observations[0].candidate)
        for change in (dict(reported_name="Wrong class"), dict(month_index=2), dict(form="NPORT-OTHER")):
            row = replace(first, filings=(replace(first.filings[0], **change),))
            with self.assertRaises(HistoricalDataError):
                BND.require_series(replace(series, observations=(row, *others)))

    def test_rejects_malformed_and_unsupported_parquet_before_use(self):
        header, rows = fixture()
        for bad in (b"ordinary text", b"PAR1" + b"x" * 100 + b"PAR1", encode([header]),
                    encode([dict(rows[0], total_return_pct="2.5")]),
                    encode([{k: v for k, v in rows[0].items() if k != "class_id"}])):
            with self.assertRaises(AcquisitionError):
                _read_fields(bad, "returns")

    def test_only_pinned_file_to_anonymous_cdn_redirect_is_permitted(self):
        source = f"{HUB}/resolve/{REVIEWED_REVISION}/data/returns/kind=2020q1/part-00000.parquet"
        target = "https://us.aws.cdn.hf.co/part?signature=private"
        handler = _PartitionRedirect()
        def redirect(start, end):
            return handler.redirect_request(Request(start), None, 302, "found", {}, end)

        self.assertEqual(redirect(source, target).full_url, target)
        for a, b in ((source, "http://us.aws.cdn.hf.co/"), (source, target.replace(".co/", ".co.example/")),
                     (target, target), (API + REVIEWED_REVISION, target), ("https://example.org", target)):
            self.assertIsNone(redirect(a, b))

    def test_permissions_preflight_and_published_manifest_fail_closed(self):
        transport = Publication()
        denied = replace(SOURCE, permissions=None)
        with self.assertRaises(AcquisitionSkipped):
            NPortAdapter(source=denied).acquire(transport, as_of=TODAY, acquired_at=STAMP)
        with self.assertRaises(AcquisitionError):
            NPortAdapter("main").acquire(transport, as_of=TODAY, acquired_at=STAMP)
        self.assertEqual(transport.requests, [])
        inventory = transport.inventory
        for change in (dict(gated=True), dict(cardData={}), dict(id="other"), dict(sha="0"*40),
                       dict(siblings=inventory["siblings"][1:]), dict(siblings=inventory["siblings"]*2),
                       dict(siblings=inventory["siblings"][:-2]), dict(lastModified="2026-06-01T00:00:00Z")):
            with self.assertRaises(AcquisitionError):
                _file_list(json.dumps({**inventory, **change}).encode(), REVIEWED_REVISION, TODAY)

    def test_exact_release_repeat_failed_refresh_and_reference_only_inventory(self):
        transport, adapter = Publication(), NPortAdapter()
        with tempfile.TemporaryDirectory() as root:
            store = HistoricalStore(root)
            first, = refresh(store, (adapter,), transport, acquired_at=STAMP, as_of=TODAY)
            self.assertIs(first.status, Status.UPDATED, first.message)
            self.assertEqual(len(transport.requests), 57)
            self.assertEqual(len(first.artifacts), 57)
            self.assertFalse((Path(root)/"raw").exists())
            data = store.load_release(first.current.revision, expected_content_id=first.current.content_id)
            self.assertEqual(len(data.series), 10)
            catalog = {item.definition.revision.id: item for item in data.series}
            series = catalog[BND.key]
            BND.require_series(series)
            self.assertIs(series.definition.measurement, Measurement.TOTAL_RETURN)
            self.assertIs(series.definition.unit, Unit.FRACTION)
            self.assertIs(series.definition.adjustments.cost_basis, CostBasis.NET)
            self.assertIs(series.definition.adjustments.distributions, Distributions.INCLUDED)
            sample = [o for o in series.observations if o.period.start_on.year == 2020][:3]
            self.assertEqual([o.value for o in sample], [Decimal(".025"), None, Decimal("-.0175")])
            self.assertIs(sample[1].missing, MissingReason.UNREPORTED)
            self.assertIs(sample[2].quality, Quality.OBSERVED)
            self.assertEqual(sample[0].source_on, date(2020, 1, 31))
            self.assertEqual(sample[0].vintage_on, date(2020, 5, 16))
            self.assertIsInstance(sample[0], FiledReturnObservation)
            self.assertEqual(sample[0].filings[0].month_index, 1)
            self.assertEqual(sample[0].filings[0].metadata_file, "2020q2-filings.parquet")
            self.assertTrue(data.assess_usage(DataUse.INTERNAL_RESEARCH).explicitly_permitted)
            self.assertIs(data.assess_usage(DataUse.PUBLIC_COMPUTATION).status, PermissionStatus.UNKNOWN)
            self.assertFalse(data.assess_usage(DataUse.RETAIN_RAW_BYTES).explicitly_permitted)
            self.assertFalse(any(isinstance(item, ScopedRawArtifact) for item in series.artifacts))
            self.assertTrue(all(item.retention is RawRetention.REFERENCE_ONLY for item in series.artifacts))
            with self.assertRaises(AcquisitionError):
                ArtifactPayload(series.artifacts[0], b"mixed")
            with self.assertRaises(HistoricalDataError):
                replace(series, artifacts=())
            with self.assertRaises(HistoricalDataError):
                replace(sample[0], value=Decimal(".01"))
            g = catalog[BY_TICKER["SGOV"].key].observations
            self.assertEqual((g[0].missing, g[1].missing), (MissingReason.UNAVAILABLE, MissingReason.UNAVAILABLE))
            repeat, = refresh(store, (adapter,), transport, acquired_at=LATER, as_of=TODAY)
            self.assertEqual((repeat.status, repeat.current), (Status.UNCHANGED, first.current))
            self.assertTrue(all(diff.categories == (Change.UNCHANGED,) for diff in repeat.changes))
            transport.files[next(iter(transport.files))] = b"truncated"
            failed, = refresh(store, (adapter,), transport, acquired_at=LATER, as_of=TODAY)
            self.assertEqual((failed.status, failed.current), (Status.FAILED, first.current))
            self.assertEqual(store.list_releases(), (first.current,))
            self.assertEqual(RefreshState(store).current(adapter.collection_id), data)
