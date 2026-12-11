"""Offline Federal Reserve acquisition, publication, and historical selection."""

import csv
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal
from io import StringIO
from tempfile import TemporaryDirectory
import unittest

from moneylab.domain.values import Revision
from moneylab.fixed_income.curves import CurveModel, FixedIncomeError
from moneylab.historical._records import HistoricalDataError, digest
from moneylab.historical.acquisition import AcquisitionError, AcquisitionSkipped
from moneylab.historical.curve_history import CurveUnavailable, FedCurveHistory, SelectionStatus
from moneylab.historical.fed_curve_contract import COLUMNS, FED_COLLECTION, series_key
from moneylab.historical.fed_nominal import FedNominalAdapter, SOURCE, _CONVENTIONS
from moneylab.historical.provenance import DataUse, PermissionStatus, UsagePermission
from moneylab.historical.refresh import RefreshState, Status, refresh
from moneylab.historical.releases import DatasetRelease, LoadedDataset
from moneylab.historical.revisions import Change
from moneylab.historical.series import (
    CurveParameterObservation, Frequency, MissingReason, NormalizedSeries, Observation, Unit, period_containing,
)
from moneylab.historical.storage import HistoricalStore


BEGIN = date(1979, 12, 28)
END = date(1980, 1, 4)
AS_OF = date(1980, 1, 10)
STAMPS = ("1980-01-09T16:00:00Z", "1980-01-10T16:00:00Z", "1980-01-11T16:00:00Z")
ADAPTER = FedNominalAdapter(first_on=BEGIN)


def _wire(*, first=BEGIN, last=END, changes=(), reorder=False, note="Note: Example staff research.", excluded=None):
    output = StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow((note,))
    writer.writerow(())
    writer.writerows(_CONVENTIONS)
    header = tuple(reversed(COLUMNS)) if reorder else COLUMNS
    writer.writerow(("Date", *header))
    overrides = {day: values for day, values in changes}
    rows = []
    day = first
    while day <= last:
        if day.weekday() < 5 and day != excluded:
            values = dict.fromkeys(COLUMNS, "4.02")
            values.update(BETA0="2.24768985770033e-14", BETA1="4.03", BETA2="0.03", TAU1="1.9",
                          BETA3="0" if day.year < 1980 else "3.01", TAU2="-999.99" if day.year < 1980 else "4.25")
            # Simulate a publisher's explicit closures and a sparse historical maturity range.
            for key in header:
                if day == date(1980, 1, 1) or (key.startswith("SVENY") and int(key[-2:]) > 3):
                    values[key] = "NA"
            values.update(overrides.get(day, {}))
            rows.append((day.isoformat(), *(values[key] for key in header)))
        day += timedelta(days=1)
    writer.writerows(reversed(rows) if reorder else rows)
    return output.getvalue().encode("ascii")


class Transport:
    def __init__(self, data):
        self.data = data
        self.plans = []

    def fetch(self, plan):
        self.plans.append(plan)
        return self.data


def _candidate(data=None, adapter=ADAPTER):
    return adapter.acquire(Transport(data if data is not None else _wire()), acquired_at=STAMPS[0], as_of=AS_OF)


def _dataset(candidate, *, histories=None):
    histories = candidate.series if histories is None else histories
    release = DatasetRelease(Revision(FED_COLLECTION, "test"), STAMPS[0],
                             tuple(item.reference for item in histories), candidate.sources)
    return LoadedDataset(release, histories)


class BoardAdapterTests(unittest.TestCase):
    def test_csv_identity_complete_native_scope_and_exact_parameters(self):
        data = _wire()
        transport = Transport(data)
        candidate = ADAPTER.acquire(transport, acquired_at=STAMPS[0], as_of=AS_OF)
        self.assertEqual(transport.plans[0].max_bytes, 32 * 1024 * 1024)
        self.assertEqual(len(candidate.series), 99)
        payload, = candidate.artifacts
        self.assertEqual(payload.data, data)
        self.assertEqual(payload.artifact.sha256, digest(data))
        self.assertEqual({item.source_series_id for item in payload.artifact.source_series}, set(COLUMNS))
        self.assertIsNone(payload.artifact.vintage_on)
        beta, = (item for item in candidate.series if item.definition.revision.id == series_key("BETA0"))
        self.assertIsInstance(beta.observations[0], CurveParameterObservation)
        self.assertEqual(beta.observations[0].value, Decimal("2.24768985770033e-14"))
        self.assertEqual(beta.definition.unit, Unit.PERCENT)
        rate, = (item for item in candidate.series if item.definition.revision.id == series_key("SVENY01"))
        self.assertEqual(rate.observations[0].value, Decimal("4.02"))
        self.assertIs(rate.definition.unit, Unit.PERCENT)
        self.assertIs(dict(candidate.source_units)[rate.definition.revision.id], Unit.PERCENT)
        self.assertEqual(NormalizedSeries.from_json(beta.to_json()), beta)
        with self.assertRaisesRegex(HistoricalDataError, "24 fractional"):
            Observation("regular-precision", period_containing(BEGIN, Frequency.DAILY), beta.observations[0].value)
        tau, = (item for item in candidate.series if item.definition.revision.id == series_key("TAU2"))
        self.assertIs(tau.observations[0].missing, MissingReason.SENTINEL)
        self.assertEqual(tau.definition.unit, Unit.YEARS)

    def test_invalid_rows_dates_format_columns_and_staleness(self):
        data = _wire()
        first = next(line for line in data.splitlines() if line.startswith(b"1979-12-28,"))
        for bad, reason in (
            (data.replace(b",SVENY01,", b",EXTRA,", 1), "columns or quotation"),
            (data.replace(b"Coupon-Equivalent", b"Annual Effective", 1), "columns or quotation"),
            (data.replace(first, first + b"\r\n" + first, 1), "duplicate"),
            (data.replace(first, first.rsplit(b",", 1)[0], 1), "wrong width"),
            (data.replace(first, first.replace(b"1979-12-28", b"1979-13-28"), 1), "ISO calendar date"),
            (data.replace(first, first.replace(b"2.24768985770033e-14", b"NaN", 1), 1), "BETA0 on 1979-12-28"),
            (_wire(excluded=date(1980, 1, 2)), "omits an expected weekday"),
            (b"\xff", "UTF-8 CSV"),
        ):
            with self.subTest(reason=reason), self.assertRaisesRegex(AcquisitionError, reason):
                _candidate(bad)
        with self.assertRaisesRegex(AcquisitionError, "stale or truncated"):
            ADAPTER.acquire(Transport(data), acquired_at=STAMPS[0], as_of=date(1980, 2, 1))

    def test_permissions_checked_before_retrieval(self):
        policy = replace(SOURCE.permissions, rules=(UsagePermission(DataUse.ACQUISITION, PermissionStatus.PROHIBITED),))
        transport = Transport(_wire())
        with self.assertRaises(AcquisitionSkipped):
            replace(ADAPTER, source=replace(SOURCE, permissions=policy)).acquire(
                transport, acquired_at=STAMPS[0], as_of=AS_OF,
            )
        self.assertEqual(transport.plans, [])

    def test_refresh_equivalence_revision_and_incomplete_retention(self):
        with TemporaryDirectory() as root:
            store = HistoricalStore(root)
            first, = refresh(store, (ADAPTER,), Transport(_wire()), acquired_at=STAMPS[0], as_of=AS_OF)
            unchanged, = refresh(store, (ADAPTER,), Transport(_wire(reorder=True)), acquired_at=STAMPS[1], as_of=AS_OF)
            self.assertIs(unchanged.status, Status.UNCHANGED)
            self.assertEqual(unchanged.current, first.current)
            self.assertNotEqual(unchanged.artifacts, first.artifacts)
            revision = _wire(last=date(1980, 1, 7), changes=((BEGIN, {"BETA1": "5", "SVENY03": "NA"}),))
            changed, = refresh(store, (ADAPTER,), Transport(revision), acquired_at=STAMPS[2], as_of=AS_OF)
            self.assertIs(changed.status, Status.UPDATED)
            self.assertEqual(changed.previous, first.current)
            indexes = dict(zip(COLUMNS, changed.changes))
            self.assertIn(Change.REVISED, indexes["BETA1"].categories)
            self.assertIn(Change.MISSING, indexes["SVENY03"].categories)
            self.assertIn(Change.NEW, indexes["BETA1"].categories)
            failed, = refresh(store, (ADAPTER,), Transport(_wire(last=date(1980, 1, 3))),
                              acquired_at=STAMPS[2], as_of=AS_OF)
            self.assertIs(failed.status, Status.FAILED)
            self.assertEqual(failed.current, changed.current)
            original = FedCurveHistory.load(store, first.current)
            self.assertAlmostEqual(original.on(BEGIN).curve.parameters.beta1, Decimal(".0403"))
            self.assertEqual(RefreshState(store).current(FED_COLLECTION).release.content_id, changed.current.content_id)
            self.assertEqual(len(store.list_releases()), 2)

    def test_meaningful_source_annotation_and_reviewed_rights_trigger_revision(self):
        with TemporaryDirectory() as root:
            store = HistoricalStore(root)
            before, = refresh(store, (ADAPTER,), Transport(_wire()), acquired_at=STAMPS[0], as_of=AS_OF)
            status = UsagePermission(DataUse.PUBLIC_COMPUTATION, PermissionStatus.PROHIBITED)
            source = replace(SOURCE, revision=Revision(FED_COLLECTION, "test-policy-2"),
                             permissions=replace(SOURCE.permissions, rules=(*SOURCE.permissions.rules, status)))
            updated, = refresh(
                store, (replace(ADAPTER, source=source),), Transport(_wire(note="Note: New published caveat.")),
                acquired_at=STAMPS[1], as_of=AS_OF,
            )
            self.assertIs(updated.status, Status.UPDATED)
            self.assertEqual(updated.previous, before.current)
            self.assertTrue(all(Change.PERMISSIONS in item.categories and Change.METADATA in item.categories
                                for item in updated.changes))


class AssembledCurveTests(unittest.TestCase):
    def test_regimes_permissions_lineage_and_supported_maturity(self):
        dataset = _dataset(_candidate())
        history = FedCurveHistory(dataset)
        early = history.on(date(1979, 12, 31))
        modern = history.on(date(1980, 1, 2))
        self.assertIs(early.curve.parameters.model, CurveModel.NELSON_SIEGEL)
        self.assertIsNone(early.curve.parameters.tau2)
        self.assertIs(modern.curve.parameters.model, CurveModel.SVENSSON)
        self.assertEqual(modern.curve.parameters.tau2, Decimal("4.25"))
        self.assertEqual(modern.curve.parameters.beta0, Decimal("2.24768985770033e-16"))
        self.assertEqual(early.release.content_id, dataset.release.content_id)
        self.assertEqual(len(early.inputs), 36)
        self.assertTrue(early.research_usage.explicitly_permitted)
        self.assertTrue(all(row.observation.artifact_content_id == early.artifact.content_id for row in early.inputs))
        self.assertEqual(early.curve.supported_tenors, (1, 2, 3))
        with self.assertRaises(FixedIncomeError):
            early.curve.zero_yield(5)
        with self.assertRaisesRegex(CurveUnavailable, "required fitted coefficients"):
            history.on(date(1980, 1, 1))

    def test_incomplete_svensson_and_invalid_early_inactive_values_are_unusable(self):
        payload = _wire(changes=((BEGIN, {"TAU2": "5"}), (date(1980, 1, 2), {"TAU2": "NA"})))
        history = FedCurveHistory(_dataset(_candidate(payload)))
        for day in (BEGIN, date(1980, 1, 2)):
            with self.assertRaisesRegex(CurveUnavailable, "unusable fitted parameters"):
                history.on(day)

    def test_missing_or_mixed_artifact_and_observation_vintage_are_rejected(self):
        candidate = _candidate()
        first, *remainder = candidate.series
        day = first.observations[0].period.start_on
        raw, = first.artifacts
        other = replace(raw, acquired_at=STAMPS[1])
        changed = replace(first.observations[0], artifact_content_id=other.content_id)
        mixed = replace(first, artifacts=(raw, other), observations=(changed, *first.observations[1:]))
        absent = replace(first, observations=first.observations[1:])
        left = replace(first, observations=(replace(first.observations[0], vintage_on=date(1980, 1, 2)),
                                            *first.observations[1:]))
        right = replace(remainder[0], observations=(replace(remainder[0].observations[0], vintage_on=date(1980, 1, 3)),
                                                   *remainder[0].observations[1:]))
        for histories, expected in (((mixed, *remainder), "mixed curve"), ((absent, *remainder), "missing dated"),
                                     ((left, right, *remainder[1:]), "mixed curve")):
            with self.subTest(expected=expected), self.assertRaisesRegex(CurveUnavailable, expected):
                FedCurveHistory(_dataset(candidate, histories=histories)).on(day)

    def test_month_end_selection_freshness_and_no_lookahead(self):
        history = FedCurveHistory(_dataset(_candidate()))
        month = date(1979, 12, 1)
        self.assertIs(history.month_end(month, as_of=date(1979, 12, 31)).status, SelectionStatus.INCOMPLETE_MONTH)
        exact = history.month_end(month, as_of=AS_OF, required_maturities=(2.5,))
        self.assertEqual(exact.result.curve.as_of, date(1979, 12, 31))
        holiday = history.select(date(1980, 1, 1))
        self.assertEqual((holiday.result.curve.as_of, holiday.lag_days), (date(1979, 12, 31), 1))
        self.assertIs(history.select(date(1980, 1, 1), max_lag_days=0).status, SelectionStatus.UNAVAILABLE)
        self.assertIs(history.select(date(1980, 1, 15)).status, SelectionStatus.UNAVAILABLE)
        self.assertIs(history.select(date(1979, 12, 31), required_maturities=(5,)).status, SelectionStatus.UNAVAILABLE)
        may_start = date(2020, 5, 28)
        may = FedNominalAdapter(first_on=may_start)
        candidate = may.acquire(Transport(_wire(first=may_start, last=date(2020, 6, 2))),
                                acquired_at="2020-06-03T00:00:00Z", as_of=date(2020, 6, 3))
        weekend = FedCurveHistory(_dataset(candidate)).month_end(may_start, as_of=date(2020, 6, 3))
        self.assertEqual((weekend.result.curve.as_of, weekend.lag_days), (date(2020, 5, 29), 2))
