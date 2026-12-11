"""Independent pricing, calendar, acquisition, and lineage checks for bill research."""

import csv
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal, localcontext
from io import StringIO
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from moneylab.domain.values import Revision
from moneylab.fixed_income.bills import Bill, price_bill
from moneylab.fixed_income.curves import FixedIncomeError
from moneylab.historical._records import HistoricalDataError
from moneylab.historical.acquisition import AcquisitionError, AcquisitionSkipped
from moneylab.historical.bill_quotes import DISCOUNT, WEEKS, native_discount, quote_key
from moneylab.historical.bill_reconstruction import (
    BillFamily, BillPlan, DEFAULT_STRATEGIES, EventKind, MonthIssue, Reinvestment, accrue_months, held_months,
    load_bill_reconstruction, publish_bill_reconstruction,
)
from moneylab.historical.bill_research import monthly_comparison
from moneylab.historical.provenance import DataUse, PermissionPolicy, PermissionStatus, UsagePermission
from moneylab.historical.refresh import RefreshState, Status, refresh
from moneylab.historical.releases import DatasetRelease
from moneylab.historical.series import Measurement, MissingReason, Quality, Unit
from moneylab.historical.storage import HistoricalStore
from moneylab.historical.treasury_bills import ARCHIVE, ARCHIVE_START, SOURCE, TreasuryBillAdapter, _columns, _read_table

from test_french_acquisition import _Transport as FrenchTransport, _US as FRENCH, _render, _zip


DAY = timedelta(days=1)
STAMP = "2002-04-01T20:00:00Z"
END = date(2002, 3, 29)


def dates(start, end):
    return tuple(start + timedelta(days=i) for i in range((end - start).days + 1))


def csv_fixture(end=END, *, changes=(), excluded=()):
    table = StringIO(newline="")
    writer = csv.writer(table)
    columns = _columns(week for week in WEEKS if week != 6)
    writer.writerow(("Date", *columns))
    overrides = dict(changes)
    for day in dates(ARCHIVE_START, end):
        if day.weekday() >= 5 or day in excluded:
            continue
        cells = dict.fromkeys(columns, "4.25")
        cells.update(overrides.get(day, {}))
        writer.writerow((day.strftime("%m/%d/%y"), *(cells[name] for name in columns)))
    return table.getvalue().encode("ascii")


class ArchiveTransport:
    def __init__(self, data=None):
        self.data = data if data is not None else csv_fixture()
        self.plans = []

    def fetch(self, plan):
        self.plans.append(plan)
        if plan.url != ARCHIVE:
            raise AcquisitionError("synthetic annual response missing")
        return self.data


def rates(start, end, term, discount, *, skip=()):
    return {day: (price_bill(Bill.for_term("USD", 1., day, term, discount(day) if callable(discount) else discount)), "a"*64)
            for day in dates(start, end) if day not in skip}


class AcquisitionTests(unittest.TestCase):
    def test_annual_inventory_validates_the_new_six_week_columns(self):
        columns = _columns(WEEKS)
        result = StringIO(newline="")
        rows = csv.writer(result)
        rows.writerow(("Date", *columns))
        rows.writerow(("01/02/2025", *("" if key.startswith("6 WEEKS") else "4.25" for key in columns)))
        rows.writerow(("02/18/2025", *("4.25" for _ in columns)))
        names, observations = _read_table(result.getvalue().encode("ascii"), 2025, 2025, archive=False)
        self.assertEqual(set(names), set(columns))
        self.assertEqual(observations[date(2025, 1, 2)]["6 WEEKS BANK DISCOUNT"], (None, MissingReason.BLANK))
        self.assertEqual(observations[date(2025, 2, 18)]["6 WEEKS COUPON EQUIVALENT"], (Decimal(".0425"), None))

    def test_entire_native_inventory_and_percent_values(self):
        data = csv_fixture(changes=((date(2002, 2, 1), {native_discount(28): ""}),))
        result = TreasuryBillAdapter(END).acquire(ArchiveTransport(data), acquired_at=STAMP, as_of=date(2002, 4, 1))
        payload, = result.artifacts
        self.assertEqual(payload.data, data)
        self.assertEqual(len(payload.artifact.source_series), 12)
        self.assertEqual(len(result.series), 12)
        normalized = {item.definition.revision.id: item for item in result.series}
        disc = normalized[quote_key(native_discount(28))]
        equivalent = normalized["treasury-bill-4w-coupon-equivalent"]
        self.assertEqual(disc.observations[0].value, Decimal("0.0425"))
        self.assertIs(disc.definition.measurement, DISCOUNT)
        self.assertIs(equivalent.definition.measurement, Measurement.BILL_COUPON_EQUIVALENT_YIELD)
        self.assertIs(dict(result.source_units)[disc.definition.revision.id], Unit.PERCENT)
        missing, = [row for row in disc.observations if row.value is None]
        self.assertEqual((missing.source_on, missing.missing), (date(2002, 2, 1), MissingReason.BLANK))
        self.assertTrue(all(row.source_on.weekday() < 5 for row in disc.observations))

    def test_rejects_bad_headers_dates_numeric_duplicates_and_archive_truncation(self):
        data = csv_fixture()
        line = data.splitlines(keepends=True)[1]
        for wire, message in (
            (data.replace(b"4 WEEKS BANK DISCOUNT", b"MISSING", 1), "inventory"),
            (data.replace(b"01/02/02", b"02/30/02", 1), "date"),
            (data.replace(b"4.25", b"NaN", 1), "invalid decimal"),
            (data + line, "duplicate"),
            (data.replace(line, line.rsplit(b",", 1)[0] + b"\n", 1), "malformed row"),
        ):
            with self.subTest(message=message), self.assertRaisesRegex(AcquisitionError, message):
                _read_table(wire, 2002, 2024, archive=True)
        with self.assertRaisesRegex(AcquisitionError, "boundary coverage"):
            TreasuryBillAdapter(END).acquire(ArchiveTransport(csv_fixture(end=date(2002, 2, 15))),
                                            acquired_at=STAMP, as_of=date(2002, 4, 1))
        with self.assertRaisesRegex(AcquisitionError, "missing"):
            TreasuryBillAdapter().acquire(ArchiveTransport(csv_fixture(end=date(2024, 12, 31))),
                                          acquired_at="2025-01-08T20:00:00Z", as_of=date(2025, 1, 8))

    def test_permission_preflight_and_failed_refresh_preserve_exact_release(self):
        blocked = replace(SOURCE, permissions=PermissionPolicy(
            Revision("test-denied", "1"), (UsagePermission(DataUse.ACQUISITION, PermissionStatus.PROHIBITED),),
        ))
        transport = ArchiveTransport()
        with self.assertRaises(AcquisitionSkipped):
            TreasuryBillAdapter(END, blocked).acquire(transport, acquired_at=STAMP, as_of=date(2002, 4, 1))
        self.assertEqual(transport.plans, [])
        with TemporaryDirectory() as root:
            store = HistoricalStore(root)
            adapter = TreasuryBillAdapter(END)
            first, = refresh(store, (adapter,), transport, acquired_at=STAMP, as_of=date(2002, 4, 1))
            failed, = refresh(store, (adapter,), ArchiveTransport(csv_fixture(end=date(2002, 2, 15))),
                              acquired_at="2002-04-02T20:00:00Z", as_of=date(2002, 4, 2))
            self.assertIs(first.status, Status.UPDATED)
            self.assertIs(failed.status, Status.FAILED)
            self.assertEqual(first.current, failed.current)
            self.assertEqual(RefreshState(store).current(adapter.collection_id).release.content_id, first.current.content_id)


class BillPricingTests(unittest.TestCase):
    def test_price_rate_conversions_and_carrying_endpoints(self):
        start = date(2024, 2, 1)
        for term in (28, 91, 182):
            for rate in (-.003, 0., .0425):
                with self.subTest(term=term, rate=rate), localcontext() as context:
                    context.prec = 2
                    quote = price_bill(Bill.for_term("USD", 1000, start, term, Decimal(str(rate))))
                    expected = 1000 * (1 - rate * term / 360)
                    self.assertAlmostEqual(quote.purchase_price, expected, delta=1e-12)
                    self.assertAlmostEqual(quote.maturity_return, 1000/expected - 1, delta=1e-14)
                    self.assertAlmostEqual(quote.daily_return, (1000/expected)**(1/term) - 1, delta=1e-14)
                    self.assertAlmostEqual(quote.annual_return_365, (1000/expected)**(365/term) - 1, delta=1e-13)
                    halfway = quote.carrying_value(start + timedelta(days=term//2))
                    self.assertAlmostEqual(halfway, expected * (1000/expected)**((term//2)/term), delta=1e-11)
                    self.assertEqual(quote.carrying_value(start), quote.purchase_price)
                    self.assertEqual(quote.carrying_value(start + timedelta(days=term)), 1000)
                    self.assertEqual(quote.bill.days, term)
        self.assertEqual(Bill.for_term("USD", 1, start, 28, 0).matures_on, date(2024, 2, 29))

    def test_invalid_contracts_and_nonpositive_price(self):
        start = date(2024, 1, 1)
        for face, term, rate in [(0, 28, .04), (1, 0, .04), (1, True, .04), (1, 91, float("inf")),
                                 (1, 180, 2), (1, 180, 3), (float("nan"), 28, .04)]:
            with self.subTest(face=face, term=term, rate=rate), self.assertRaises(FixedIncomeError):
                price_bill(Bill.for_term("USD", face, start, term, rate))
        with self.assertRaises(FixedIncomeError):
            Bill("USD", 1, start, start - DAY, .01)
        with self.assertRaises(FixedIncomeError):
            Bill("USD", 1, start, start + DAY, .01, "coupon_equivalent")
        with self.assertRaises(FixedIncomeError):
            price_bill(Bill.for_term("USD", 1, start, 28, 0)).carrying_value(start - DAY)


class CashPathTests(unittest.TestCase):
    def test_constant_quote_agrees_at_immediate_roll_and_matches_elapsed_days(self):
        start, end = date(2024, 1, 1), date(2024, 4, 1)
        for term in (28, 91, 182):
            quote_map = rates(start, end, term, .0425)
            cash = tuple(accrue_months(quote_map, start, end, 7))
            held, events, diagnostics = held_months(quote_map, start, end, 7, Reinvestment.ALLOW_SAME_DAY)
            for a, b, days in zip(cash, held, (31, 29, 31), strict=True):
                expected = (1 - .0425 * term/360)**(-days/term) - 1
                self.assertAlmostEqual(float(a.value), expected, delta=1e-14)
                self.assertAlmostEqual(float(b.value), expected, delta=1e-14)
            self.assertEqual(diagnostics.cash_days, 0)
            self.assertEqual(held[0].closing, held[1].opening)
            if term == 28:
                self.assertGreaterEqual(len(events), 5)

    def test_hold_preserves_original_rate_while_benchmark_updates(self):
        start, end = date(2024, 1, 1), date(2024, 4, 1)
        term = 91
        quote_map = rates(start, end, term, lambda day: -.01 if day == start else .09)
        accrued = tuple(accrue_months(quote_map, start, end, 7))
        held, events, _ = held_months(quote_map, start, end, 7, Reinvestment.ALLOW_SAME_DAY)
        original = events[0].investment
        self.assertAlmostEqual(original.face, 1/(1 + .01 * 91/360), delta=1e-14)
        for row in held:
            self.assertEqual(row.opening.invested_on, start)
            self.assertLess(row.value, 0)
        self.assertGreater(accrued[0].value, 0)
        self.assertEqual(events[-2].kind, EventKind.MATURITY)
        self.assertEqual(events[-2].amount, original.face)
        self.assertEqual(held[-1].closing.value, original.face)
        wealth = 1.
        for row in held:
            wealth *= 1 + float(row.value)
        self.assertAlmostEqual(wealth, original.face, delta=1e-14)

    def test_delay_settles_once_on_boundary_and_holds_known_cash(self):
        start, end = date(2023, 2, 1), date(2023, 4, 1)
        withheld = (date(2023, 3, 1), date(2023, 3, 2))
        quote_map = rates(start, end, 28, .05, skip=withheld)
        held, events, details = held_months(quote_map, start, end, 7, Reinvestment.ALLOW_SAME_DAY)
        principal = 1/(1 - .05 * 28/360)
        self.assertEqual(held[0].closing, held[1].opening)
        self.assertAlmostEqual(held[0].closing.cash, principal)
        self.assertEqual(held[0].closing.carrying, 0.)
        self.assertEqual(held[1].cash_days, 2)
        self.assertEqual((events[1].day, events[1].kind), (withheld[0], EventKind.MATURITY))
        self.assertEqual((events[2].day, events[2].idle_days), (date(2023, 3, 3), 2))
        self.assertEqual(details.longest_delay_days, 2)
        self.assertIsNone(held[1].issue)
        # The next bill matures on 3/31. The closing wealth also includes one day of the third bill.
        self.assertAlmostEqual(held[1].closing.value, principal ** (2 + 1/28), delta=1e-14)
        complete = rates(start, end, 28, .05)
        _, alternate, _ = held_months(complete, start, end, 7, Reinvestment.NEXT_QUOTATION_DAY)
        self.assertEqual((alternate[2].day, alternate[2].idle_days), (date(2023, 3, 2), 1))

    def test_freshness_holiday_gap_and_restart_require_no_future_observation(self):
        start, end = date(2024, 2, 1), date(2024, 5, 1)
        ignored = set(dates(date(2024, 2, 22), date(2024, 3, 3))) | {start}
        quote_map = rates(start, end, 91, .03, skip=ignored)
        rows = tuple(accrue_months(quote_map, start, end, 7))
        self.assertEqual([row.issue for row in rows], [MonthIssue.NO_QUOTE, MonthIssue.STALE, None])
        self.assertIsNone(rows[0].quote_intervals[0].quote_on)
        self.assertEqual(rows[1].quote_intervals[0].quote_on, date(2024, 2, 21))
        self.assertEqual(rows[1].quote_intervals[0].end_before, date(2024, 3, 4))
        held, _, _ = held_months(quote_map, start, end, 7, Reinvestment.ALLOW_SAME_DAY)
        self.assertEqual([row.issue for row in held], [MonthIssue.NOT_INITIALIZED, MonthIssue.STALE, None])
        self.assertEqual(held[1].opening.invested_on, date(2024, 2, 2))
        weekend = rates(date(2024, 3, 1), date(2024, 4, 1), 28, .03,
                        skip=tuple(d for d in dates(date(2024, 3, 1), date(2024, 4, 1)) if d.weekday() >= 5))
        result, = accrue_months(weekend, date(2024, 3, 1), date(2024, 4, 1), 7)
        self.assertEqual(result.quote_intervals[0].end_before, date(2024, 3, 4))
        strict, = accrue_months(weekend, date(2024, 3, 1), date(2024, 4, 1), 0)
        self.assertIs(strict.issue, MonthIssue.STALE)


class BillReleaseTests(unittest.TestCase):
    def test_exact_releases_and_source_changes_preserve_warm_up_and_permissions(self):
        adapter = TreasuryBillAdapter(END)
        original = adapter.acquire(ArchiveTransport(), acquired_at=STAMP, as_of=date(2002, 4, 1))
        policy = PermissionPolicy(Revision("test-private", "1"),
                                  (UsagePermission(DataUse.PUBLIC_COMPUTATION, PermissionStatus.PROHIBITED),))
        with TemporaryDirectory() as directory:
            store = HistoricalStore(directory)

            def publish_source(candidate, version):
                item, = candidate.artifacts
                store.save_artifact(item.artifact, SOURCE, data=item.data)
                return store.save_release(DatasetRelease(
                    Revision(adapter.collection_id, version), STAMP, tuple(s.reference for s in candidate.series),
                    candidate.sources, permissions=policy,
                ), series=candidate.series)

            old_source = publish_source(original, "original")
            old, evidence = publish_bill_reconstruction(store, old_source)
            again, repeat = publish_bill_reconstruction(store, old_source)
            self.assertEqual((again, repeat), (old, evidence))
            self.assertEqual(len(evidence.strategies), 6)
            read, decoded = load_bill_reconstruction(store, old)
            self.assertEqual(decoded, evidence)
            self.assertIs(read.assess_usage(DataUse.PUBLIC_COMPUTATION).status, PermissionStatus.PROHIBITED)
            self.assertIs(read.assess_usage(DataUse.RAW_DISPLAY).status, PermissionStatus.UNKNOWN)
            self.assertIs(read.series[0].observations[-1].quality, Quality.RECONSTRUCTED)
            held = evidence.strategies[-1]
            self.assertEqual(held.events[0].invested_on, ARCHIVE_START)
            self.assertEqual(held.events[0].quote_artifact, evidence.artifact_ids[0])
            self.assertEqual(held.months[-1].closing.on, date(2002, 4, 1))
            self.assertIs(held.strategy.family, BillFamily.HELD_ROLL)
            partial, subset = publish_bill_reconstruction(
                store, old_source, BillPlan((held.strategy,), first_month=date(2002, 3, 1)),
            )
            self.assertNotEqual(partial, old)
            self.assertEqual(subset.strategies[0].months[0], held.months[-1])
            renamed = replace(held.strategy, revision=Revision(held.strategy.revision.id, "2"))
            modified, _ = publish_bill_reconstruction(
                store, old_source, BillPlan((renamed,), first_month=date(2002, 3, 1)),
            )
            self.assertNotEqual(modified, partial)
            convention = replace(evidence, return_representation=Revision(evidence.return_representation.id, "2"))
            self.assertNotEqual(convention.content_id, evidence.content_id)
            with self.assertRaisesRegex(HistoricalDataError, "completed"):
                publish_bill_reconstruction(store, old_source, BillPlan(last_month=date(2002, 4, 1)))

            revised = adapter.acquire(ArchiveTransport(csv_fixture(changes=((ARCHIVE_START, {native_discount(182): "6"}),))),
                                      acquired_at=STAMP, as_of=date(2002, 4, 1))
            new_source = publish_source(revised, "revised")
            new, changed = publish_bill_reconstruction(store, new_source)
            self.assertNotEqual(new, old)
            by_term = lambda record: next(item for item in record.strategies
                                         if item.strategy.family is BillFamily.HELD_ROLL and item.strategy.days == 182)
            self.assertNotEqual(by_term(changed).months[-1].value, by_term(evidence).months[-1].value)
            self.assertEqual(load_bill_reconstruction(store, old)[1], evidence)

    def test_offline_workflow_without_acquisition_imports(self):
        adapter = TreasuryBillAdapter(END)
        with TemporaryDirectory() as directory:
            store = HistoricalStore(directory)
            original, = refresh(store, (adapter,), ArchiveTransport(), acquired_at=STAMP, as_of=date(2002, 4, 1))
            benchmark = FrenchTransport(_zip(FRENCH.member, _render(FRENCH, vintage=date(2002, 3, 1))))
            french, = refresh(store, (FRENCH,), benchmark, acquired_at=STAMP, as_of=date(2002, 4, 1))
            code = """
import socket, sys
def deny(*args, **kwargs):
    raise AssertionError('network blocked')
socket.socket = deny
from moneylab.historical.reconstruct_bills import main
assert main(sys.argv[1:]) == 0
assert not {'moneylab.historical.treasury_bills', 'moneylab.historical.french', 'moneylab.historical.transport',
            'streamlit', 'supabase'} & set(sys.modules)
"""
            test = subprocess.run([sys.executable, "-c", code, "--root", directory, "--source-release",
                                   original.current.content_id, "--strategy", DEFAULT_STRATEGIES[0].revision.id,
                                   "--benchmark-root", directory, "--benchmark-release", french.current.content_id],
                                  capture_output=True, text=True)
        self.assertEqual(test.returncode, 0, test.stderr)
        self.assertIn("2/3", test.stdout)
        self.assertIn('"count": 2', test.stdout)

    def test_monthly_benchmark_alignment_and_defined_statistics(self):
        jan, feb, mar = (date(2024, month, 1) for month in (1, 2, 3))
        pairs = monthly_comparison({jan: .01, feb: .02, mar: .03}, {jan: .005, feb: .01}, (mar, feb, jan))
        common = monthly_comparison({jan: .01, feb: .02, mar: .03}, {jan: .005, feb: .01}, (mar, feb))
        self.assertEqual((pairs["count"], common["count"]), (2, 1))
        self.assertAlmostEqual(pairs["correlation"], 1.)
        self.assertAlmostEqual(pairs["mean_absolute_difference"], .0075)
        self.assertEqual(pairs["largest"][0]["month"], feb.isoformat())
        self.assertAlmostEqual(pairs["strategy"]["geometric_annualized"], (1.01 * 1.02)**6 - 1)
        self.assertIsNone(common["correlation"])
