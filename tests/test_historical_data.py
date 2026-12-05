"""Reference examples for offline historical normalization, rights, and releases."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import FrozenInstanceError, replace
from datetime import date
from decimal import Decimal as D, localcontext
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from moneylab.domain.values import Revision
from moneylab.historical._records import HistoricalDataError
from moneylab.historical.coverage import SeriesRequirement, common_coverage, inspect_coverage, selection_mismatches
from moneylab.historical.imports import CSV_NORMALIZATION, INDEX_GROWTH, derive_index_changes, import_csv, import_csv_bytes
from moneylab.historical.provenance import (
    AcquisitionMethod, ArtifactFormat, DataUse, PermissionPolicy, PermissionStatus, RawArtifact, RawRetention,
    SourceDefinition, SourceSeries, UsagePermission,
)
from moneylab.historical.releases import DatasetRelease, assess_usage
from moneylab.historical.series import (
    Adjustments, CsvSpecification, DateAnchor, Distributions, Frequency, Measurement, MissingReason, Normalization,
    NormalizedSeries, Observation, Period, PriceBasis, Quality, Seasonality, SeriesDefinition, SeriesReference,
    Timing, Unit, period_containing,
)
from moneylab.historical.storage import HistoricalStore


ROOT = Path(__file__).resolve().parents[1]
VINTAGE = date(2020, 6, 15)
WHEN = "2020-06-16T12:00:00Z"
PERMITTED = PermissionStatus.PERMITTED
PROHIBITED = PermissionStatus.PROHIBITED
CONDITIONAL = PermissionStatus.CONDITIONAL
UNKNOWN = PermissionStatus.UNKNOWN
RESEARCH = DataUse.INTERNAL_RESEARCH
STORE = DataUse.ACQUIRE_AND_STORE
PUBLIC = DataUse.PUBLIC_COMPUTATION
REDISTRIBUTE = DataUse.RAW_REDISTRIBUTION


def policy(key, *rules):
    return PermissionPolicy(Revision(key, "1"), tuple(UsagePermission(*rule) for rule in rules),
                            terms_url="https://example.test/terms#research", license_reference="Synthetic terms",
                            reviewed_on=date(2020, 6, 1), reviewer=Revision("review-fixture", "1"),
                            attribution="Synthetic example publisher")


def source(key="publisher", *, permissions=None):
    return SourceDefinition(
        Revision(key, "1"), "Synthetic Publisher", f"Synthetic {key}",
        (AcquisitionMethod.LOCAL_FILE, AcquisitionMethod.MANUAL_DOWNLOAD, AcquisitionMethod.PUBLIC_API,
         AcquisitionMethod.PROGRAMMATIC_DOWNLOAD),
        official_url="https://example.test", documentation_url="https://example.test/docs",
        methodology=Revision("synthetic-publication", "2"), permissions=permissions,
    )


def definition(key="returns", *, measurement=Measurement.TOTAL_RETURN, unit=Unit.FRACTION,
               frequency=Frequency.MONTHLY, timing=Timing.CALENDAR_PERIOD, currency="USD", sources=None):
    if sources is None:
        sources = (SourceSeries(source().revision, "synthetic-series"),)
    return SeriesDefinition(Revision(key, "1"), key.title(), f"Synthetic {key} observations", measurement,
                            unit, frequency, timing, sources, currency)


def artifact(data, *, origin=None, retention=RawRetention.REFERENCE_ONLY, **changes):
    fields = {
        "source": (origin or source()).revision, "name": "fixture.csv", "format": ArtifactFormat.CSV,
        "acquisition_method": AcquisitionMethod.LOCAL_FILE, "retention": retention,
        "acquired_at": WHEN, "vintage_on": VINTAGE, "retrieval_url": "https://example.test/data?series_id=fixture",
    }
    fields.update(changes)
    return RawArtifact.from_bytes(data, **fields)


def layout(*, date_format="%Y-%m", anchor=DateAnchor.START, source_unit=Unit.PERCENT,
           target_unit=Unit.FRACTION, **changes):
    fields = {
        "date_column": "date", "value_column": "value", "header": True, "date_format": date_format,
        "date_anchor": anchor, "source_unit": source_unit, "target_unit": target_unit,
        "missing_tokens": ("NA", "-999"), "blank_is_missing": True,
    }
    fields.update(changes)
    return CsvSpecification(**fields)


def imported(data, *, series=None, spec=None, raw=None):
    return import_csv_bytes(data, series or definition(), raw or artifact(data), spec or layout())


def observation(series, day, amount, *, source_on=None):
    period = period_containing(day, series.frequency)
    return Observation(series.revision.id, period, None if amount is None else D(amount),
                       MissingReason.UNREPORTED if amount is None else None, source_on=source_on)


def normalized(series, points):
    return NormalizedSeries(series, tuple(observation(series, day, amount) for day, amount in points),
                            Normalization(Revision("synthetic-normalization", "1")))


def levels(measurement=Measurement.TOTAL_RETURN_INDEX, **kwargs):
    return definition("levels", measurement=measurement, unit=Unit.INDEX_POINTS, timing=Timing.PERIOD_END, **kwargs)


def changes(history):
    return derive_index_changes(history, Revision("changes", "1"), name="Index changes", meaning="Ratio of ending levels")


def release_for(*references, sources=None, revision=Revision("collection", "1")):
    return DatasetRelease(revision, WHEN, references, sources or (source(),), published_on=VINTAGE)


class HistoricalContractTests(unittest.TestCase):
    def test_measurements_units_currency_and_adjustments_are_explicit(self):
        types = [
            definition("total"), definition("price", measurement=Measurement.PRICE_RETURN),
            levels(), levels(Measurement.CONSUMER_PRICE_INDEX, currency=None),
            definition("yield", measurement=Measurement.INTEREST_RATE, unit=Unit.PERCENT, timing=Timing.PERIOD_AVERAGE),
            definition("unemployment", measurement=Measurement.RATIO, unit=Unit.PERCENT, currency=None),
            definition("jobs", measurement=Measurement.COUNT, unit=Unit.COUNT, currency=None),
            definition("term", measurement=Measurement.DURATION, unit=Unit.MONTHS, currency=None),
            definition("money", measurement=Measurement.MONETARY_AMOUNT, unit=Unit.CURRENCY, currency="CAD"),
        ]
        self.assertEqual(len({item.measurement for item in types}), len(types))
        for item in types:
            self.assertEqual(SeriesDefinition.from_json(item.to_json()), item)
        for edit, message in (({"unit": Unit.INDEX_POINTS}, "unit"), ({"currency": None}, "currency"),
                              ({"timing": Timing.PERIOD_END}, "calendar period"),
                              ({"adjustments": Adjustments(distributions=Distributions.EXCLUDED)}, "distribution")):
            with self.assertRaisesRegex(HistoricalDataError, message):
                replace(types[0], **edit)
        adjusted = replace(types[3], adjustments=Adjustments(Seasonality.ADJUSTED, PriceBasis.NOMINAL))
        self.assertNotEqual(types[3].content_id, adjusted.content_id)

    def test_measurement_specific_values_and_precision(self):
        start = date(2020, 1, 1)
        for series, valid, invalid in (
            (definition(), "-1", "-1.00000001"),
            (definition(unit=Unit.PERCENT), "-100", "-100.01"),
            (definition(measurement=Measurement.INFLATION), "-.04", "-1"),
            (levels(Measurement.PRICE_INDEX), "0.0001", "0"),
            (definition(measurement=Measurement.INTEREST_RATE), "-.01", "NaN"),
            (definition(measurement=Measurement.COUNT, unit=Unit.COUNT), "0", "2.5"),
            (definition(measurement=Measurement.DURATION, unit=Unit.MONTHS), ".25", "-1"),
        ):
            with self.subTest(kind=series.measurement):
                self.assertEqual(normalized(series, [(start, valid)]).observations[0].value, D(valid))
                with self.assertRaises(HistoricalDataError):
                    normalized(series, [(start, invalid)])
        fine = "0.123456789012345678901234"
        self.assertEqual(normalized(definition(), [(start, fine)]).observations[0].value, D(fine))
        with self.assertRaisesRegex(HistoricalDataError, "24 fractional"):
            normalized(definition(), [(start, "1e-25")])

    def test_normalized_identity_and_immutable_observations(self):
        series = definition()
        first = observation(series, date(2020, 1, 1), 0)
        second = observation(series, date(2020, 2, 1), None)
        data = [second, first]
        model = Normalization(Revision("synthetic", "1"))
        captured = NormalizedSeries(series, data, model)
        data.clear()
        restored = NormalizedSeries.from_json(captured.to_json())
        self.assertEqual(restored.observations, (first, second))
        self.assertEqual(restored.content_id, NormalizedSeries(series, [first, second], model).content_id)
        self.assertNotEqual(restored.content_id, replace(restored, observations=(replace(first, value=D(".05")), second)).content_id)
        self.assertNotEqual(restored.content_id, replace(restored, normalization=Normalization(Revision("synthetic", "2"))).content_id)
        with self.assertRaises(FrozenInstanceError):
            restored.observations[0].value = D(1)
        for invalid in ((first, first), (replace(first, series_id="other"),),
                        (replace(first, period=Period(date(2020, 1, 1), date(2020, 1, 31))),)):
            with self.assertRaises(ValueError):
                NormalizedSeries(series, invalid, model)

    def test_artifact_bytes_acquisition_provenance_and_safe_urls(self):
        data = b"date,value\n2020-01,5\n"
        first = artifact(data, acquired_at="2020-06-16T08:00:00-04:00")
        again = artifact(data, acquired_at=WHEN, acquisition_method=AcquisitionMethod.PUBLIC_API)
        self.assertEqual(first.acquired_at, WHEN)
        self.assertEqual(first.sha256, sha256(data).hexdigest())
        self.assertEqual(first.sha256, again.sha256)
        self.assertNotEqual(first.content_id, again.content_id)
        self.assertEqual(first.byte_size, len(data))
        self.assertNotEqual(first.sha256, artifact(data + b" ").sha256)
        self.assertEqual(first.name, artifact(data + b" ").name)
        self.assertEqual(again.retrieval_url, "https://example.test/data?series_id=fixture")
        self.assertEqual(RawArtifact.from_json(again.to_json()), again)
        for url in ("https://user:synthetic@example.test/file", "https://example.test?%61pi_key=synthetic",
                    "https://example.test/file#access_token=synthetic", "https://example.test?X-Amz-Signature=synthetic"):
            with self.subTest(url=url), self.assertRaisesRegex(HistoricalDataError, "free of credentials"):
                artifact(data, retrieval_url=url)
        with self.assertRaisesRegex(HistoricalDataError, "retrieval URL and acquisition timestamp"):
            artifact(data, acquisition_method=AcquisitionMethod.PROGRAMMATIC_DOWNLOAD, acquired_at=None)
        for name in ("../outside.csv", "folder\\outside.csv", "C:outside.csv", ".."):
            with self.assertRaisesRegex(HistoricalDataError, "without a path"):
                artifact(data, name=name)
        with self.assertRaisesRegex(HistoricalDataError, "timezone"):
            artifact(data, acquired_at="2020-06-16T12:00:00")


class CsvAndLineageTests(unittest.TestCase):
    def test_percent_normalization_preserves_zero_and_provenance(self):
        contents = b"date,value\n2020-03,0\n2020-01,5.25\n2020-02,-10\n"
        history = imported(contents)
        self.assertEqual([item.value for item in history.observations], [D(".0525"), D("-.1"), D(0)])
        first = history.observations[0]
        self.assertEqual(first.period, Period(date(2020, 1, 1), date(2020, 2, 1)))
        self.assertEqual((first.source_on, first.vintage_on), (date(2020, 1, 1), VINTAGE))
        self.assertIsNone(first.quality)
        self.assertEqual(history.normalization.methodology, CSV_NORMALIZATION)
        self.assertEqual(history.normalization.csv.source_unit, Unit.PERCENT)
        self.assertEqual(first.artifact_content_id, history.artifacts[0].content_id)
        self.assertEqual(NormalizedSeries.from_json(history.to_json()), history)
        with self.assertRaisesRegex(HistoricalDataError, "explicit source"):
            layout(source_unit=None)
        with self.assertRaisesRegex(HistoricalDataError, "unsupported CSV unit conversion"):
            layout(source_unit=Unit.PERCENTAGE_POINTS)

    def test_date_anchors_boundaries_and_original_frequencies(self):
        ending = b"date,value\n12/31/2019,1\n01/31/2020,2\n02/29/2020,3\n"
        series = imported(ending, spec=layout(date_format="%m/%d/%Y", anchor=DateAnchor.END))
        self.assertEqual([item.period for item in series.observations], [
            Period(date(2019, 12, 1), date(2020, 1, 1)), Period(date(2020, 1, 1), date(2020, 2, 1)),
            Period(date(2020, 2, 1), date(2020, 3, 1)),
        ])
        self.assertEqual(series.observations[-1].source_on, date(2020, 2, 29))
        for frequency, payload, fmt, anchor, expected in (
            (Frequency.DAILY, b"2020-02-29", "%Y-%m-%d", DateAnchor.WITHIN, date(2020, 3, 1)),
            (Frequency.QUARTERLY, b"2020-03-31", "%Y-%m-%d", DateAnchor.END, date(2020, 4, 1)),
            (Frequency.ANNUAL, b"2020", "%Y", DateAnchor.START, date(2021, 1, 1)),
            (Frequency.MONTHLY, b"202002", "%Y%m", DateAnchor.START, date(2020, 3, 1)),
        ):
            with self.subTest(frequency=frequency):
                record = imported(b"date,value\n" + payload + b",7\n",
                                  series=definition(frequency=frequency), spec=layout(date_format=fmt, anchor=anchor))
                self.assertEqual(record.observations[0].period.end_before, expected)

    def test_period_averages_and_point_in_time_keep_distinct_timing(self):
        definition_average = definition("index", measurement=Measurement.GENERAL_INDEX,
                                        unit=Unit.INDEX_POINTS, timing=Timing.PERIOD_AVERAGE)
        spec = layout(date_format="%Y-%m-%d", anchor=DateAnchor.WITHIN, source_unit=Unit.INDEX_POINTS,
                      target_unit=Unit.INDEX_POINTS)
        joined = b"date,value\n2020-03-15,95.0010000000001\n"
        average = imported(joined, series=definition_average, spec=spec)
        point = imported(joined, series=replace(definition_average, timing=Timing.POINT_IN_TIME), spec=spec)
        self.assertEqual(average.observations, point.observations)
        self.assertNotEqual(average.content_id, point.content_id)
        self.assertEqual(point.observations[0].source_on, date(2020, 3, 15))
        with self.assertRaisesRegex(HistoricalDataError, "point-in-time"):
            normalized(point.definition, [(date(2020, 3, 1), 27)])

    def test_missing_values_and_absent_months_are_distinct(self):
        history = imported(b"date,value\n2020-01,0\n2020-02,\n2020-04,NA\n2020-05,-999\n2020-06,.01\n")
        self.assertEqual([item.missing for item in history.observations],
                         [None, MissingReason.BLANK, MissingReason.SENTINEL, MissingReason.SENTINEL, None])
        self.assertEqual(history.observations[0].value, 0)
        self.assertEqual(history.observations[1].value, None)
        coverage = inspect_coverage(history)
        self.assertEqual((coverage.observation_count, coverage.explicit_missing_count), (5, 3))
        self.assertEqual(coverage.gaps, (Period(date(2020, 3, 1), date(2020, 4, 1)),))
        self.assertEqual(coverage.first_usable.start_on, date(2020, 1, 1))
        self.assertEqual(coverage.last_usable.start_on, date(2020, 6, 1))
        rejected = replace(history.observations[1], missing=MissingReason.REJECTED)
        self.assertIsNone(rejected.value)

    def test_csv_diagnostics_invalid_values_duplicate_periods_and_shape(self):
        rows = (
            (b"2020-02-29,5", "invalid date"),
            (b"2020-2,5", "invalid date"),
            (b"2020-13,5", "invalid calendar date"),
            (b"2020-02,text", "invalid numeric"),
            (b"2020-02,-101", "below -100%"),
            (b"2020-02,1e-23", "24 fractional"),
            (b"2020-02", "malformed CSV record"),
            (b'2020-02,"unclosed', "malformed CSV"),
            (b"2020-02,5\n2020-02,5", "duplicate observation"),
            (b"2020-02,5\n2020-02,6", "conflicting observation"),
        )
        for row, expected in rows:
            with self.subTest(row=row), self.assertRaisesRegex(HistoricalDataError, f"CSV row .*{expected}"):
                imported(b"date,value\n" + row + b"\n")
        with self.assertRaisesRegex(HistoricalDataError, "missing required CSV columns"):
            imported(b"date,other\n2020-02,7\n")
        with self.assertRaisesRegex(HistoricalDataError, "matching frequency"):
            imported(b"date,value\n2020-02,7\n", series=definition(frequency=Frequency.QUARTERLY))
        with self.assertRaisesRegex(HistoricalDataError, "period anchor"):
            imported(b"date,value\n2020-02-28,7\n", spec=layout(date_format="%Y-%m-%d", anchor=DateAnchor.END))
        with self.assertRaisesRegex(HistoricalDataError, "target unit"):
            imported(b"date,value\n2020-02,7\n", series=definition(unit=Unit.PERCENT))
        with self.assertRaisesRegex(HistoricalDataError, "size or hash"):
            imported(b"date,value\n2020-02,7\n", raw=artifact(b"other bytes"))

    def test_headerless_delimited_file_with_encoding_and_named_quality(self):
        raw = "\ufeff2020-01;1.125\n2020-02;0".encode("utf-16-le")
        spec = layout(source_unit=Unit.FRACTION, delimiter=";", encoding="utf-16",
                      header=False, date_column=0, value_column=1, quality=Quality.PROVISIONAL)
        with TemporaryDirectory(dir=ROOT) as scratch:
            local = Path(scratch, "source.csv")
            local.write_bytes(raw)
            result = import_csv(local, definition(), artifact(raw), spec)
        self.assertEqual([(item.value, item.quality) for item in result.observations],
                         [(D("1.125"), Quality.PROVISIONAL), (D(0), Quality.PROVISIONAL)])

    def test_index_growth_values_and_semantics_with_source_identity(self):
        points = [(date(2020, 1, 1), "100"), (date(2020, 2, 1), "105"), (date(2020, 3, 1), "102.9")]
        for source_type, target_type in ((Measurement.TOTAL_RETURN_INDEX, Measurement.TOTAL_RETURN),
                                         (Measurement.PRICE_INDEX, Measurement.PRICE_RETURN),
                                         (Measurement.CONSUMER_PRICE_INDEX, Measurement.INFLATION)):
            with self.subTest(source_type=source_type):
                before = normalized(levels(source_type), points)
                with localcontext(prec=4):
                    derived = changes(before)
                self.assertEqual([item.value for item in derived.observations], [None, D(".05"), D("-.02")])
                self.assertEqual(derived.observations[1].period, Period(date(2020, 2, 1), date(2020, 3, 1)))
                self.assertIs(derived.observations[1].quality, Quality.DERIVED)
                self.assertIs(derived.observations[0].missing, MissingReason.UNAVAILABLE)
                self.assertIs(derived.definition.measurement, target_type)
                self.assertEqual(derived.normalization.inputs, (before.reference,))
                self.assertEqual(derived.normalization.methodology, INDEX_GROWTH)
                self.assertEqual([item.value for item in before.observations], [100, 105, D("102.9")])
        with self.assertRaisesRegex(HistoricalDataError, "period-end"):
            changes(normalized(replace(levels(), timing=Timing.PERIOD_AVERAGE), points))
        with self.assertRaisesRegex(HistoricalDataError, "period-end"):
            changes(normalized(definition(measurement=Measurement.INTEREST_RATE), points))

    def test_missing_and_absent_prior_levels_prevent_fabricated_returns(self):
        values = [(1, "100"), (2, None), (3, "110"), (4, "112.2"), (6, "120"), (7, "122.4")]
        before = normalized(levels(), [(date(2020, month, 1), number) for month, number in values])
        derived = changes(before)
        self.assertEqual([item.value for item in derived.observations], [None, None, None, D(".02"), None, D(".02")])
        self.assertEqual(derived.observations[1].missing, MissingReason.UNREPORTED)
        self.assertEqual(derived.observations[4].missing, MissingReason.UNAVAILABLE)
        self.assertEqual(inspect_coverage(derived).gaps, (Period(date(2020, 5, 1), date(2020, 6, 1)),))


class PermissionTests(unittest.TestCase):
    def test_usage_states_and_independent_rights(self):
        rights = policy("test-terms", (RESEARCH, PERMITTED), (PUBLIC, CONDITIONAL, "Credit the source"),
                        (REDISTRIBUTE, PROHIBITED))
        origin = source(permissions=rights)
        history = imported(b"date,value\n2020-01,4\n")
        for use, expected in ((RESEARCH, PERMITTED), (PUBLIC, CONDITIONAL), (REDISTRIBUTE, PROHIBITED),
                              (DataUse.RAW_DISPLAY, UNKNOWN), (DataUse.DERIVED_OUTPUT_DISPLAY, UNKNOWN)):
            assessment = assess_usage([history], [origin], use)
            self.assertEqual(assessment.status, expected)
            self.assertEqual(assessment.explicitly_permitted, expected is PERMITTED)
        self.assertEqual(assess_usage([history], [origin], PUBLIC).findings[0].conditions, "Credit the source")
        self.assertEqual(PermissionPolicy.from_json(rights.to_json()), rights)
        self.assertIs(assess_usage([history], [source()], PUBLIC).status, UNKNOWN)
        with self.assertRaisesRegex(HistoricalDataError, "recorded conditions"):
            UsagePermission(PUBLIC, CONDITIONAL)

    def test_contributing_source_and_artifact_restrictions_survive_derivation(self):
        open_source = source("open", permissions=policy("grant", (PUBLIC, PERMITTED)))
        blocked = source("blocked", permissions=policy("deny", (PUBLIC, PROHIBITED)))
        definition_two = replace(levels(), sources=(SourceSeries(open_source.revision, "a"),
                                                     SourceSeries(blocked.revision, "b")))
        history = normalized(definition_two, [(date(2020, 1, 1), 100)])
        derived = changes(history)
        self.assertEqual(derived.definition.sources, history.definition.sources)
        result = assess_usage([derived], [open_source, blocked], PUBLIC, lineage=[history])
        self.assertIs(result.status, PROHIBITED)
        self.assertTrue(any("blocked" in finding.scope for finding in result.findings if finding.status is PROHIBITED))
        data = b"date,value\n2020-01,4\n"
        narrow = policy("artifact-terms", (PUBLIC, CONDITIONAL, "Review attribution"))
        rights = policy("grant", (PUBLIC, PERMITTED))
        asset = artifact(data, permissions=narrow)
        assessment = assess_usage([imported(data, raw=asset)], [source(permissions=rights)], PUBLIC)
        self.assertIs(assessment.status, CONDITIONAL)

    def test_narrow_permission_and_release_restriction_are_separate(self):
        own = policy("series-grant", (PUBLIC, PERMITTED))
        narrow = definition(sources=(SourceSeries(source().revision, "sample", own),))
        item = imported(b"date,value\n2020-01,4\n", series=narrow)
        self.assertTrue(assess_usage([item], [source()], PUBLIC).explicitly_permitted)
        blocker = policy("release-terms", (PUBLIC, PROHIBITED))
        self.assertIs(assess_usage([item], [source()], PUBLIC, release_permissions=blocker).status, PROHIBITED)
        explicit_unknown = source(permissions=policy("source-terms", (PUBLIC, UNKNOWN)))
        self.assertIs(assess_usage([item], [explicit_unknown], PUBLIC).status, UNKNOWN)

    def test_archive_metadata_can_contribute_rights_to_an_imported_member(self):
        data = b"date,value\n2020-01,4\n"
        archive = artifact(b"opaque synthetic archive bytes", format=ArtifactFormat.ZIP, name="fixture.zip",
                           acquisition_method=AcquisitionMethod.PROGRAMMATIC_DOWNLOAD,
                           permissions=policy("archive-restriction", (PUBLIC, PROHIBITED)))
        history = import_csv_bytes(data, definition(), artifact(data), layout(),
                                   contributing_artifacts=(archive,))
        self.assertEqual({item.format for item in history.artifacts}, {ArtifactFormat.ZIP, ArtifactFormat.CSV})
        registry = [source(permissions=policy("source-grant", (PUBLIC, PERMITTED)))]
        self.assertIs(assess_usage([history], registry, PUBLIC).status, PROHIBITED)


class HistoricalCoverageTests(unittest.TestCase):
    def test_common_complete_segments_and_nominal_overlap(self):
        a = normalized(definition("a"), [(date(2020, month, 1), ".02") for month in range(1, 13)])
        b = normalized(definition("b", measurement=Measurement.INFLATION),
                       [(date(2020, month, 1), None if month == 6 else ".01") for month in range(3, 11)])
        coverage = common_coverage([b, a])
        self.assertEqual(coverage.nominal_window, Period(date(2020, 3, 1), date(2020, 11, 1)))
        self.assertEqual(coverage.complete_segments, (
            Period(date(2020, 3, 1), date(2020, 6, 1)), Period(date(2020, 7, 1), date(2020, 11, 1)),
        ))
        self.assertEqual(coverage.usable_period_count, 7)
        gap = replace(b, observations=tuple(item for item in b.observations if item.period.start_on.month != 4))
        self.assertEqual(common_coverage([a, gap]).usable_period_count, 6)
        no_overlap = normalized(definition("c"), [(date(2019, 1, 1), 0)])
        self.assertIsNone(common_coverage([a, no_overlap]).nominal_window)
        self.assertEqual(common_coverage([a, no_overlap]).complete_segments, ())
        all_missing = replace(b, observations=(observation(b.definition, date(2020, 3, 1), None),))
        self.assertIsNotNone(common_coverage([a, all_missing]).nominal_window)
        self.assertEqual(common_coverage([a, all_missing]).usable_period_count, 0)

    def test_selection_compatibility_rejects_wrong_roles_and_frequencies(self):
        history = normalized(definition("yield", measurement=Measurement.INTEREST_RATE, unit=Unit.PERCENT,
                                        currency="CAD", timing=Timing.PERIOD_END),
                             [(date(2020, 1, 1), 3)])
        intended = SeriesRequirement("yield", Measurement.TOTAL_RETURN, Unit.FRACTION, Frequency.MONTHLY,
                                     Timing.CALENDAR_PERIOD, "USD")
        messages = selection_mismatches([history], [intended])
        self.assertEqual(len(messages), 4)
        self.assertTrue(any("measurement" in item for item in messages))
        self.assertTrue(any("currency" in item for item in messages))
        daily = normalized(definition("daily", frequency=Frequency.DAILY), [(date(2020, 1, 1), 0)])
        with self.assertRaisesRegex(HistoricalDataError, "shared historical frequency"):
            common_coverage([history, daily])


class HistoricalStorageTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory(dir=ROOT)
        self.addCleanup(temporary.cleanup)
        self.store = HistoricalStore(Path(temporary.name, "store"))
        self.origin = source(permissions=policy("offline-terms", (STORE, PERMITTED), (RESEARCH, PERMITTED)))

    def _write(self, data, *, retention=RawRetention.RETAINED, series=None, **provenance):
        item = artifact(data, origin=self.origin, retention=retention, **provenance)
        self.store.save_artifact(item, self.origin, data=data if retention is RawRetention.RETAINED else None)
        record = imported(data, series=series, raw=item)
        return self.store.save_series(record)

    def test_revised_observations_keep_exact_prior_releases(self):
        a = self._write(b"date,value\n2020-01,5.25\n")
        b = self._write(b"date,value\n2020-01,5.50\n", vintage_on=date(2020, 7, 15))
        base = release_for(a, sources=(self.origin,))
        first = self.store.save_release(base)
        second = self.store.save_release(release_for(b, sources=(self.origin,), revision=Revision("collection", "2")))
        self.assertEqual(self.store.list_releases(), (first, second))
        self.assertNotEqual(first.content_id, second.content_id)
        old = self.store.load_release(first.revision, expected_content_id=first.content_id)
        new = self.store.load_release(second.revision, expected_content_id=second.content_id)
        self.assertEqual((old.series[0].observations[0].value, new.series[0].observations[0].value),
                         (D(".0525"), D(".055")))
        self.assertEqual(old.release, DatasetRelease.from_json(old.release.to_json()))
        self.assertEqual(self.store.load_source(self.origin.revision), self.origin)
        self.assertTrue(old.assess_usage(RESEARCH).explicitly_permitted)
        self.assertFalse(old.assess_usage(PUBLIC).explicitly_permitted)
        with self.assertRaisesRegex(HistoricalDataError, "already exists with different content"):
            self.store.save_release(replace(base, series=(b,)))
        with self.assertRaisesRegex(HistoricalDataError, "requested content ID"):
            self.store.load_release(first.revision, expected_content_id=second.content_id)
        with self.assertRaisesRegex(HistoricalDataError, "missing"):
            self.store.load_release(Revision("collection", "3"))

    def test_raw_deduplication_and_reference_only_persistence(self):
        data = b"date,value\n2020-01,5.25\n"
        first = self._write(data)
        self._write(data, acquired_at="2020-06-20T12:00:00Z")
        ref = self._write(data, retention=RawRetention.REFERENCE_ONLY)
        recorded = self.store.load_series(first).artifacts[0]
        self.assertEqual(self.store.load_artifact(recorded.content_id), recorded)
        self.assertEqual(self.store.load_raw(recorded), data)
        self.assertEqual(len(tuple((self.store.root / "raw").glob("*.bin"))), 1)
        with self.assertRaisesRegex(HistoricalDataError, "not retained"):
            self.store.load_raw(self.store.load_series(ref).artifacts[0])
        restricted = source("restricted")
        restricted_raw = artifact(data, origin=restricted, retention=RawRetention.RETAINED)
        with self.assertRaisesRegex(HistoricalDataError, "requires explicit"):
            self.store.save_artifact(restricted_raw, restricted, data=data)
        with self.assertRaisesRegex(HistoricalDataError, "different content"):
            self.store.save_source(replace(self.origin, notes="changed in place"))

    def test_corrupt_and_missing_dependencies_are_exposed(self):
        data = b"date,value\n2020-01,5\n"
        selected = self._write(data)
        saved = self.store.save_release(release_for(selected, sources=(self.origin,)))
        raw = next((self.store.root / "raw").glob("*.bin"))
        raw.write_bytes(b"wrong content")
        with self.assertRaisesRegex(HistoricalDataError, "artifact size or hash"):
            self.store.load_release(saved.revision)
        raw.unlink()
        with self.assertRaisesRegex(HistoricalDataError, "missing or unreadable"):
            self.store.load_release(saved.revision)
        series_path = self.store.root / "series" / f"{selected.content_id}.json"
        series_path.write_bytes(b"{}")
        with self.assertRaisesRegex(HistoricalDataError, "NormalizedSeries content ID mismatch"):
            self.store.load_release(saved.revision)

    def test_invalid_manifest_and_failed_publication_never_look_complete(self):
        selected = self._write(b"date,value\n2020-01,5\n")
        pending = release_for(selected, sources=(self.origin,))
        with patch("moneylab.historical.storage.os.link", side_effect=OSError("interrupted publication")):
            with self.assertRaisesRegex(OSError, "interrupted publication"):
                self.store.save_release(pending)
        self.assertEqual(self.store.list_releases(), ())
        self.assertEqual(list((self.store.root / "releases").glob(".pending-*")), [])
        self.store.save_release(pending)
        manifest = next((self.store.root / "releases").glob("*.json"))
        fields = json.loads(manifest.read_bytes())
        fields["content_id_recorded"] = "0" * 64
        manifest.write_text(json.dumps(fields), encoding="utf-8")
        with self.assertRaisesRegex(HistoricalDataError, "manifest content ID"):
            self.store.load_release(pending.revision)

    def test_invalid_import_and_incomplete_release_do_not_publish(self):
        with self.assertRaisesRegex(HistoricalDataError, "conflicting"):
            imported(b"date,value\n2020-01,5\n2020-01,6\n")
        missing = SeriesReference(Revision("missing", "1"), "0" * 64)
        with self.assertRaisesRegex(HistoricalDataError, "missing or unreadable"):
            self.store.save_release(release_for(missing))
        self.assertEqual(self.store.list_releases(), ())

    def test_derived_source_records_and_permissions_must_remain_available(self):
        parent = normalized(levels(), [(date(2020, 1, 1), 100), (date(2020, 2, 1), 105)])
        child = changes(parent)
        with self.assertRaisesRegex(HistoricalDataError, "missing"):
            self.store.save_series(child)
        self.store.save_series(parent)
        stripped = replace(child, definition=replace(child.definition, sources=(SourceSeries(source("other").revision, "a"),)))
        with self.assertRaisesRegex(HistoricalDataError, "preserve all contributing"):
            self.store.save_series(stripped)
        ref = self.store.save_series(child)
        with self.assertRaisesRegex(HistoricalDataError, "absent from the release registry"):
            self.store.save_release(release_for(ref, sources=(source("other"),)))
        loaded = self.store.load_release(self.store.save_release(release_for(ref, sources=(self.origin,))).revision)
        self.assertTrue(loaded.assess_usage(RESEARCH).explicitly_permitted)
        self.assertIs(assess_usage([child], [self.origin], RESEARCH).status, UNKNOWN)
        self.assertEqual(loaded.series, (child,))
        with self.assertRaisesRegex(HistoricalDataError, "outside the exact"):
            loaded.assess_usage(RESEARCH, series_ids=["levels"])

    def test_untrusted_lookup_keys_are_never_used_as_paths(self):
        with self.assertRaisesRegex(HistoricalDataError, "versioned reference"):
            self.store.load_release("../outside")
        with self.assertRaisesRegex(HistoricalDataError, "SHA-256"):
            self.store.load_artifact("../outside.json")
        chosen = self._write(b"date,value\n2020-01,2\n")
        revision = Revision("../opaque-label", "..\\version")
        saved = self.store.save_release(release_for(chosen, sources=(self.origin,), revision=revision))
        self.assertEqual(self.store.load_release(revision).release.content_id, saved.content_id)
        self.assertEqual(len(tuple((self.store.root / "releases").glob("*.json"))), 1)

    def test_store_rejects_symlink_outside_root(self):
        outside = self.store.root.parent / "outside"
        outside.mkdir()
        try:
            (self.store.root / "sources").symlink_to(outside, target_is_directory=True)
        except OSError:
            self.skipTest("directory symlinks are unavailable on this host")
        with self.assertRaisesRegex(HistoricalDataError, "configured root"):
            self.store.save_source(self.origin)
        self.assertEqual(list(outside.iterdir()), [])

    def test_concurrent_release_labels_cannot_overwrite(self):
        refs = [self._write(b"date,value\n2020-01,1\n"), self._write(b"date,value\n2020-01,2\n")]

        def publish(reference):
            try:
                return self.store.save_release(release_for(reference, sources=(self.origin,)))
            except HistoricalDataError as err:
                self.assertIn("already exists with different content", str(err))
                return None

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(publish, refs))
        saved, = [result for result in results if result is not None]
        self.assertEqual(self.store.list_releases(), (saved,))
        self.assertIn(self.store.load_release(saved.revision).series[0].reference, refs)

    def test_offline_workflow_in_fresh_standard_library_process(self):
        code = """
import sys
sys.path.insert(0, "tests")
from test_historical_data import HistoricalStore, artifact, imported, release_for, source, RESEARCH
data = b"date,value\\n2020-01,5.25\\n"
history = imported(data)
repository = HistoricalStore(sys.argv[1])
repository.save_artifact(artifact(data), source())
release = release_for(repository.save_series(history))
ref = repository.save_release(release)
loaded = repository.load_release(ref.revision, expected_content_id=ref.content_id)
assert loaded.series == (history,)
assert not loaded.assess_usage(RESEARCH).explicitly_permitted
assert not any(item.split(".")[0] in {"numpy", "streamlit", "supabase", "suite"} for item in sys.modules)
"""
        subprocess.run([sys.executable, "-S", "-c", code, str(self.store.root)], cwd=ROOT, check=True)
