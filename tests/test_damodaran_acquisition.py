"""Synthetic OOXML fixtures for the selected Damodaran workbook layout."""

from dataclasses import replace
from datetime import date
from decimal import Context, Decimal, localcontext
from hashlib import sha256
from io import BytesIO
from tempfile import TemporaryDirectory
import unittest
from xml.sax.saxutils import escape
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

from moneylab.historical.acquisition import AcquisitionError, AcquisitionSkipped
from moneylab.historical.damodaran import DamodaranAdapter, WORKBOOK_URL
from moneylab.historical.provenance import DataUse, PermissionStatus, RawRetention, UsagePermission
from moneylab.historical.refresh import RefreshState, Status, refresh
from moneylab.historical.revisions import Change
from moneylab.historical.series import Frequency, Measurement, MissingReason, PriceBasis, Quality, Timing, Unit
from moneylab.historical.storage import HistoricalStore

from test_french_acquisition import _US as FRENCH_US, _render as render_french, _zip as zip_french


_STAMPS = ("2026-12-11T01:00:00Z", "2026-12-11T02:00:00Z", "2026-12-11T03:00:00Z")
_AS_OF = date(2026, 12, 11)
_XMLNS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_OFFICE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_PACKAGE = "http://schemas.openxmlformats.org/package/2006"
_HISTORY = "xl/worksheets/sheet2.xml"
_COLUMNS = (
    "Year", "S&P 500 (includes dividends)", "US Small cap (bottom decile)", "3-month T.Bill",
    "US T. Bond (10-year)", "Baa Corporate Bond", "Real Estate", "Gold*", "S&P 500 (includes dividends)3",
)
_FAQ = (
    ("Stocks (Large Cap)", "Cash distributions and price change; pre-index large-cap backfill."),
    ("Stocks (Small Cap)", "The value-weighted bottom research size decile."),
    ("US T.Bill", "The calendar-year average of three-month bill quotations."),
    ("US T.Bond", "Prior coupon plus a constant-ten-year repricing change."),
)


def _text(address, value):
    return f'<c r="{address}" t="inlineStr"><is><t>{escape(value)}</t></is></c>'


def _number(address, value, expression=""):
    formula = f"<f>{escape(expression)}</f>" if expression else ""
    cached = f"<v>{value}</v>" if value is not None else ""
    return f'<c r="{address}">{formula}{cached}</c>'


def _row(number, cells):
    return f'<row r="{number}">{"".join(cells)}</row>'


def _worksheet(rows):
    return f'<worksheet xmlns="{_XMLNS}"><sheetData>{"".join(rows)}</sheetData></worksheet>'


def _parts(*, last_year=2025, equity="2.300000000000001E-1", blank=False, note=None):
    workbook = (
        f'<workbook xmlns="{_XMLNS}" xmlns:r="{_OFFICE}"><sheets>'
        '<sheet name="Explanations and FAQ" sheetId="1" r:id="rId1"/>'
        '<sheet name="Returns by year" sheetId="2" r:id="rId2"/></sheets></workbook>'
    )
    relationships = (
        f'<Relationships xmlns="{_PACKAGE}/relationships">'
        f'<Relationship Id="rId1" Type="{_OFFICE}/worksheet" Target="/xl/worksheets/sheet1.xml"/>'
        f'<Relationship Id="rId2" Type="{_OFFICE}/worksheet" Target="worksheets/sheet2.xml"/>'
        '</Relationships>'
    )
    content_types = (
        f'<Types xmlns="{_PACKAGE}/content-types"><Override PartName="/xl/workbook.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/></Types>'
    )
    rows = [
        _row(2, [_text("B2", "Annual Returns on Investments in")]),
        _row(3, [_text(f"{letter}3", label) for letter, label in zip("ABCDEFGHI", _COLUMNS)]),
    ]
    for row, year in enumerate(range(1928, last_year + 1), 4):
        cells = [
            _number(f"A{row}", year),
            _number(f"B{row}", equity if year == 1928 else "-0.31", "1+1"),
            _text(f"C{row}", "N/A") if blank and year == 1928 else _number(f"C{row}", "0.08"),
            _number(f"D{row}", None if blank and year == 1928 else "0.042"),
            _number(f"E{row}", "-0.021"),
            _number(f"I{row}", "999999"),
        ]
        rows.append(_row(row, cells))
    end = len(rows) + 3
    rows.append(_row(end, [_text(f"A{end}", "Arithmetic Average Historical Return")]))
    faq = [_row(row, [_text(f"A{row}", label), _text(f"B{row}", note if note and row == 1 else text)])
           for row, (label, text) in enumerate(_FAQ, 1)]
    return {
        "[Content_Types].xml": content_types, "xl/workbook.xml": workbook,
        "xl/_rels/workbook.xml.rels": relationships,
        "xl/worksheets/sheet1.xml": _worksheet(faq), _HISTORY: _worksheet(rows),
    }


def _zip(parts=None, *, repack=False):
    parts = _parts() if parts is None else parts
    out = BytesIO()
    with ZipFile(out, "w", compression=ZIP_STORED if repack else ZIP_DEFLATED) as archive:
        for name in reversed(parts) if repack else parts:
            archive.writestr(name, parts[name])
    return out.getvalue()


class _Transport:
    def __init__(self, data):
        self.data = data
        self.requests = []

    def fetch(self, request):
        self.requests.append(request)
        return self.data


class DamodaranWorkbookTests(unittest.TestCase):
    def _acquire(self, parts):
        return DamodaranAdapter().acquire(_Transport(_zip(parts)), acquired_at=_STAMPS[0], as_of=_AS_OF)

    def test_selected_nominal_annual_columns_preserve_exact_numeric_caches(self):
        parts = _parts(blank=True)
        archive = _zip(parts)
        transport = _Transport(archive)
        candidate = DamodaranAdapter().acquire(transport, acquired_at=_STAMPS[0], as_of=_AS_OF)
        self.assertEqual([call.url for call in transport.requests], [WORKBOOK_URL])
        stock, small_cap, bill, bond = candidate.series
        self.assertEqual(stock.observations[0].value, Decimal("0.2300000000000001"))
        self.assertEqual(stock.observations[1].value, Decimal("-0.31"))
        self.assertEqual(stock.observations[0].period.start_on, date(1928, 1, 1))
        self.assertEqual(stock.observations[0].period.end_before, date(1929, 1, 1))
        self.assertEqual(len(stock.observations), 98)
        self.assertIs(stock.observations[0].quality, Quality.RECONSTRUCTED)
        self.assertIs(small_cap.observations[0].missing, MissingReason.UNAVAILABLE)
        self.assertIs(bill.observations[0].missing, MissingReason.BLANK)
        self.assertIs(bill.definition.timing, Timing.PERIOD_AVERAGE)
        self.assertIs(bill.definition.measurement, Measurement.INTEREST_RATE)
        self.assertIs(bond.definition.measurement, Measurement.TOTAL_RETURN)
        self.assertIs(bond.observations[0].quality, Quality.RECONSTRUCTED)
        for series in candidate.series:
            self.assertIs(series.definition.frequency, Frequency.ANNUAL)
            self.assertIs(series.definition.unit, Unit.FRACTION)
            self.assertEqual(series.definition.currency, "USD")
            self.assertIs(series.definition.adjustments.price_basis, PriceBasis.NOMINAL)
        payload, = candidate.artifacts
        self.assertIsNone(payload.data)
        self.assertIs(payload.artifact.retention, RawRetention.REFERENCE_ONLY)
        self.assertEqual(payload.artifact.sha256, sha256(archive).hexdigest())
        self.assertIn(sha256(parts[_HISTORY].encode()).hexdigest(), payload.artifact.notes)
        self.assertEqual(stock.observations[0].artifact_content_id, payload.artifact.content_id)
        inventory = {item.source_series_id for item in payload.artifact.source_series}
        self.assertIn("Returns by year!I", inventory)
        self.assertIn("upstream:Moody's BAA", inventory)

    def test_rejects_missing_ambiguous_or_invalid_worksheet_structure(self):
        cases = (
            ("xl/workbook.xml", 'name="Returns by year"', 'name="Unknown"', "expected named worksheets"),
            ("xl/workbook.xml", 'name="Explanations and FAQ"', 'name="returns by YEAR"', "ambiguous worksheet"),
            ("xl/workbook.xml", 'r:id="rId2"', 'r:id="rId1"', "duplicate worksheet bindings"),
            ("xl/_rels/workbook.xml.rels", 'Target="worksheets/sheet2.xml"',
             'Target="https://invalid.example/data" TargetMode="External"', "unsupported relationship"),
            (_HISTORY, "3-month T.Bill", "Cumulative value", "nominal annual columns"),
            (_HISTORY, 'r="D4"', 'r="B4"', "duplicate cell address"),
            (_HISTORY, "Arithmetic Average Historical Return", "Missing end", "no unique end marker"),
            (_HISTORY, ">1929<", ">1928<", "duplicated or noncontiguous"),
        )
        for name, original, replacement, expected in cases:
            with self.subTest(original=original):
                parts = _parts()
                self.assertIn(original, parts[name])
                parts[name] = parts[name].replace(original, replacement, 1)
                with self.assertRaisesRegex(AcquisitionError, expected):
                    self._acquire(parts)
        with self.assertRaisesRegex(AcquisitionError, "annual history is incomplete"):
            self._acquire(_parts(last_year=2024))

    def test_rejects_unavailable_numeric_formula_caches_and_unsafe_workbook_parts(self):
        for cache in ("", "<v> </v>", "<v>NaN</v>"):
            with self.subTest(cache=cache):
                parts = _parts()
                parts[_HISTORY] = parts[_HISTORY].replace("<v>2.300000000000001E-1</v>", cache)
                with self.assertRaises(AcquisitionError):
                    self._acquire(parts)
        parts = _parts()
        parts["xl/vbaProject.bin"] = "synthetic unavailable opaque bytes"
        with self.assertRaisesRegex(AcquisitionError, "unsupported or executable parts"):
            self._acquire(parts)
        parts = _parts()
        parts[_HISTORY] = "<!DOCTYPE worksheet>" + parts[_HISTORY]
        with self.assertRaisesRegex(AcquisitionError, "unsupported declarations"):
            self._acquire(parts)

    def test_malformed_or_out_of_range_annual_cell_has_safe_source_diagnostic(self):
        for raw, message in (
            ("NaN-fixture-private-value", "not a numeric fraction"),
            ("1e100", "not a numeric fraction"),
            ("1e99", "exceeds supported precision or range"),
            ("1e-99", "exceeds supported precision or range"),
            ("-1.01", "return below"),
        ):
            with self.subTest(raw=raw), self.assertRaisesRegex(AcquisitionError, f"Damodaran .*: .*{message}") as error:
                self._acquire(_parts(equity=raw))
            self.assertNotIn(raw, str(error.exception))

    def test_exact_bounded_decimal_conversion_ignores_ambient_context(self):
        with localcontext(Context(prec=3, Emin=-2, Emax=2)):
            candidate = self._acquire(_parts(equity="+7.125E-21"))
        self.assertEqual(candidate.series[0].observations[0].value, Decimal("0.000000000000000000007125"))

    def test_malformed_or_non_utf8_worksheet_has_controlled_failure(self):
        for broken in ("<unclosed", b"\xff"):
            with self.subTest(broken=broken), self.assertRaisesRegex(AcquisitionError, "malformed required XML part"):
                parts = _parts()
                parts[_HISTORY] = broken
                self._acquire(parts)

    def test_acquisition_and_normalized_retention_checked_before_transport(self):
        adapter = DamodaranAdapter()
        for use in (DataUse.ACQUISITION, DataUse.RETAIN_NORMALIZED_OBSERVATIONS):
            adapter.source = replace(
                adapter.source,
                permissions=replace(adapter.source.permissions, rules=(UsagePermission(use, PermissionStatus.PROHIBITED),)),
            )
            # Maintain acquisition permission in the retention case so the intended gate is reached.
            if use is DataUse.RETAIN_NORMALIZED_OBSERVATIONS:
                adapter.source = replace(
                    adapter.source,
                    permissions=replace(adapter.source.permissions, rules=(*adapter.source.permissions.rules,
                        UsagePermission(DataUse.ACQUISITION, PermissionStatus.PERMITTED))),
                )
            transport = _Transport(_zip())
            with self.assertRaisesRegex(AcquisitionSkipped, use.value):
                adapter.acquire(transport, acquired_at=_STAMPS[0], as_of=_AS_OF)
            self.assertEqual(transport.requests, [])

    def test_repacking_keeps_release_and_meaningful_annotation_change_publishes(self):
        adapter = DamodaranAdapter()
        with TemporaryDirectory() as directory:
            store = HistoricalStore(directory)
            initial, = refresh(store, (adapter,), _Transport(_zip()), acquired_at=_STAMPS[0], as_of=_AS_OF)
            same, = refresh(store, (adapter,), _Transport(_zip(repack=True)), acquired_at=_STAMPS[1], as_of=_AS_OF)
            notes = _parts(note="Publisher changed its documented stock-return convention.")
            changed, = refresh(store, (adapter,), _Transport(_zip(notes)), acquired_at=_STAMPS[2], as_of=_AS_OF)
            self.assertIs(initial.status, Status.UPDATED)
            self.assertIs(same.status, Status.UNCHANGED)
            self.assertEqual(same.current, initial.current)
            self.assertNotEqual(same.artifacts, initial.artifacts)
            self.assertIs(changed.status, Status.UPDATED)
            self.assertEqual(changed.changes[0].categories, (Change.METADATA,))
            self.assertNotEqual(changed.current, initial.current)
            dataset = RefreshState(store).current(adapter.collection_id)
            self.assertIs(dataset.assess_usage(DataUse.INTERNAL_RESEARCH).status, PermissionStatus.PERMITTED)
            self.assertIs(dataset.assess_usage(DataUse.PUBLIC_COMPUTATION).status, PermissionStatus.UNKNOWN)
            self.assertEqual(
                store.load_release(initial.current.revision, expected_content_id=initial.current.content_id).release.content_id,
                initial.current.content_id,
            )

    def test_truncated_refresh_retains_accepted_release(self):
        adapter = DamodaranAdapter()
        with TemporaryDirectory() as directory:
            store = HistoricalStore(directory)
            before, = refresh(store, (adapter,), _Transport(_zip()), acquired_at=_STAMPS[0], as_of=_AS_OF)
            truncated = _zip(_parts(last_year=2024))
            after, = refresh(store, (adapter,), _Transport(truncated), acquired_at=_STAMPS[1], as_of=_AS_OF)
            self.assertIs(before.status, Status.UPDATED)
            self.assertIs(after.status, Status.FAILED)
            self.assertEqual(after.current, before.current)

    def test_malformed_workbook_preserves_accepted_release_and_french_refresh_succeeds(self):
        damodaran = DamodaranAdapter()
        french = FRENCH_US
        malformed = _zip(_parts(equity="1e99"))
        valid = zip_french(french.member, render_french(french))

        class RoutedTransport:
            def fetch(self, request):
                return {WORKBOOK_URL: malformed, french.url: valid}[request.locator]

        with TemporaryDirectory() as directory:
            store = HistoricalStore(directory)
            accepted, = refresh(store, (damodaran,), _Transport(_zip()), acquired_at=_STAMPS[0], as_of=_AS_OF)
            failed, updated = refresh(store, (damodaran, french), RoutedTransport(),
                                      acquired_at=_STAMPS[1], as_of=_AS_OF)
            self.assertIs(failed.status, Status.FAILED)
            self.assertIn("Damodaran B, 1928", failed.message)
            self.assertEqual(failed.current, accepted.current)
            self.assertIs(updated.status, Status.UPDATED)
            self.assertEqual(set(store.list_releases()), {accepted.current, updated.current})
            state = RefreshState(store)
            self.assertEqual(state.current(damodaran.collection_id).release.content_id, accepted.current.content_id)
            self.assertEqual(state.current(french.collection_id).release.content_id, updated.current.content_id)

if __name__ == "__main__":
    unittest.main()
