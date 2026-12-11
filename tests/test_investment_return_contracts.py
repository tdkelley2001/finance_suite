"""Archive boundaries and the published market return identity."""

from dataclasses import replace
from datetime import date
from decimal import Decimal, localcontext
from io import BytesIO
import stat
import subprocess
import sys
import unittest
import warnings
from zipfile import ZIP_BZIP2, ZIP_DEFLATED, ZipFile, ZipInfo

from moneylab.domain.values import Revision
from moneylab.historical._records import HistoricalDataError, digest
from moneylab.historical.acquisition import AcquisitionError
from moneylab.historical.archives import read_zip_members
from moneylab.historical.investment_returns import MARKET_TOTAL_RETURN, derive_market_total_return
from moneylab.historical.provenance import (
    AcquisitionMethod, ArtifactFormat, DataUse, PermissionPolicy, PermissionStatus, RawRetention, ScopedRawArtifact,
    SourceDefinition, SourceSeries, UsagePermission,
)
from moneylab.historical.releases import assess_usage
from moneylab.historical.series import (
    Adjustments, Distributions, Frequency, Measurement, MissingReason, Normalization, NormalizedSeries, Observation,
    PriceBasis, Quality, Seasonality, SeriesDefinition, Timing, Unit, period_containing,
)


_JAN = date(2001, 1, 1)
_FEB = date(2001, 2, 1)
_MAR = date(2001, 3, 1)
_APR = date(2001, 4, 1)
_SOURCE = Revision("example-research-dataset", "1")


def _publication(data=b"date,Market-RF,RF\n2001-01,.04,.01\n", *, vintage=None, risk_free_policy=None):
    return ScopedRawArtifact.from_bytes(
        data, source=_SOURCE, name="published-returns.csv", format=ArtifactFormat.CSV,
        acquisition_method=AcquisitionMethod.LOCAL_FILE, retention=RawRetention.REFERENCE_ONLY, vintage_on=vintage,
        source_series=(SourceSeries(_SOURCE, "Market-RF"), SourceSeries(_SOURCE, "RF", risk_free_policy)),
    )


_PUBLICATION = _publication()


def _archive(*members, compression=ZIP_DEFLATED):
    output = BytesIO()
    with ZipFile(output, "w", compression=compression) as archive:
        for name, content in members:
            archive.writestr(name, content)
    return output.getvalue()


def _series(measurement, rows, *, source=_SOURCE, frequency=Frequency.MONTHLY, unit=Unit.FRACTION, currency="USD",
            artifacts=None, policy=None):
    native, distributions = {
        Measurement.MARKET_EXCESS_RETURN: ("Market-RF", Distributions.INCLUDED),
        Measurement.RISK_FREE_RETURN: ("RF", Distributions.UNKNOWN),
        Measurement.TOTAL_RETURN: ("Market", Distributions.INCLUDED),
        Measurement.FACTOR_PREMIUM: ("Factor", Distributions.UNKNOWN),
        Measurement.INTEREST_RATE: ("Yield", Distributions.UNKNOWN),
    }[measurement]
    definition = SeriesDefinition(
        Revision(native, "1"), native, "Synthetic published return observation.", measurement, unit, frequency,
        Timing.CALENDAR_PERIOD, (SourceSeries(source, native, policy),), currency,
        Adjustments(Seasonality.UNADJUSTED, PriceBasis.NOMINAL, distributions=distributions),
    )
    if artifacts is None:
        artifacts = (_PUBLICATION,) if native in {"Market-RF", "RF"} and source == _SOURCE else ()
    artifact_id = artifacts[0].content_id if artifacts else None
    observations = tuple(
        Observation(native, period_containing(day, frequency), Decimal(value) if value is not None else None,
                    MissingReason.SENTINEL if value is None else None, artifact_content_id=artifact_id)
        for day, value in rows
    )
    return NormalizedSeries(definition, observations, Normalization(Revision("test-source-normalization", "1")), artifacts)


def _market(excess, cash):
    return derive_market_total_return(excess, cash, Revision("market-total", "1"), name="Market", meaning="Total return")


class ArchiveTests(unittest.TestCase):
    def test_archive_and_extracted_member_have_distinct_byte_identities(self):
        content = b"year,return\n2025,2.03\n"
        path = "data/monthly.csv"
        compressed = _archive((path, content))
        stored = _archive((path, content), compression=0)
        self.assertNotEqual(digest(compressed), digest(stored))
        self.assertEqual(read_zip_members(compressed, label="fixture", expected_names=(path,)), {path: content})
        self.assertEqual(read_zip_members(stored, label="fixture", expected_names=(path,)), {path: content})

    def test_rejects_unsafe_names_and_nonregular_members(self):
        link = ZipInfo("data.csv")
        link.create_system = 3
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        for name in ("../escape.csv", "/absolute.csv", "C:/absolute.csv", "a/./b.csv", link):
            with self.subTest(name=name), self.assertRaisesRegex(AcquisitionError, "unsafe"):
                read_zip_members(_archive((name, b"contents")), label="fixture")
        # The Windows ZIP writer converts backslashes on output. Change the
        # wire names to exercise a malformed archive on both host platforms.
        backslash = _archive(("data/escape.csv", b"x")).replace(b"data/escape.csv", b"data\\escape.csv")
        with self.assertRaisesRegex(AcquisitionError, "unsafe"):
            read_zip_members(backslash, label="fixture")

    def test_rejects_duplicate_ambiguous_and_unexpected_names(self):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", UserWarning)
            duplicate = _archive(("data.csv", b"x"), ("data.csv", b"x"))
        ambiguous = _archive(("Data.csv", b"3"), ("data.csv", b"4"))
        for data in (duplicate, ambiguous):
            with self.assertRaisesRegex(AcquisitionError, "duplicate or ambiguous"):
                read_zip_members(data, label="fixture")
        with self.assertRaisesRegex(AcquisitionError, "inventory"):
            read_zip_members(_archive(("data.csv", b"x"), ("unexpected.exe", b"MZ")), label="fixture",
                             expected_names=("data.csv",))

    def test_rejects_malformed_oversized_prefixed_and_unsupported_archives(self):
        valid = _archive(("data.csv", b"12345"))
        for data, error in ((valid[:-10], "malformed"), (b"<html>", "not a supported"), (b"MZ" + valid, "not a supported"),
                            (_archive(("data.csv", b"123"), compression=ZIP_BZIP2), "unsupported")):
            with self.subTest(error=error), self.assertRaisesRegex(AcquisitionError, error):
                read_zip_members(data, label="fixture")
        with self.assertRaisesRegex(AcquisitionError, "extraction limit"):
            read_zip_members(valid, label="fixture", max_total_bytes=4)

    def test_rejects_inconsistent_directory_offset_before_opening_member(self):
        archive = bytearray(_archive(("data.csv", b"contents")))
        end_record = archive.index(b"PK\x05\x06")
        offset = end_record + 16
        # Changing only the directory offset makes zipfile infer a negative
        # local file offset even though the directory itself remains readable.
        central = int.from_bytes(archive[offset:offset + 4], "little")
        archive[offset:offset + 4] = (central + 1).to_bytes(4, "little")
        with self.assertRaisesRegex(AcquisitionError, "fixture contains an invalid archive member offset"):
            read_zip_members(bytes(archive), label="fixture", expected_names=("data.csv",))


class PublishedReturnTests(unittest.TestCase):
    def test_ordinary_analytical_imports_leave_acquisition_modules_unloaded(self):
        program = """
import sys
from moneylab.historical.storage import HistoricalStore
from moneylab.historical.coverage import inspect_coverage
from moneylab.engine import calculations
from moneylab.projection import project_monthly, project_portfolio
from moneylab.economics import stochastic
for name in ('acquisition', 'archives', 'damodaran', 'french', 'transport'):
    assert f'moneylab.historical.{name}' not in sys.modules, name
for name in ('streamlit', 'supabase'):
    assert name not in sys.modules, name
"""
        result = subprocess.run([sys.executable, "-c", program], capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_exact_consecutive_and_missing_observations(self):
        publication = _publication(
            b"date,Market-RF,RF\n2001-01,.024123456789012345678901,.003\n2001-02,-.04,.000001\n"
            b"2001-03,,.001\n2001-04,,.001\n"
        )
        excess = _series(Measurement.MARKET_EXCESS_RETURN, (
            (_JAN, ".024123456789012345678901"), (_FEB, "-.04"), (_MAR, None),
        ), artifacts=(publication,))
        rf = _series(Measurement.RISK_FREE_RETURN, (
            (_JAN, ".003"), (_FEB, ".000001"), (_MAR, ".001"), (_APR, ".001"),
        ), artifacts=(publication,))
        with localcontext() as context:
            context.prec = 3
            resumed = _market(excess, rf)
        self.assertEqual([row.value for row in resumed.observations],
                         [Decimal(".027123456789012345678901"), Decimal("-.039999"), None, None])
        self.assertIs(resumed.observations[0].quality, Quality.DERIVED)
        self.assertIs(resumed.observations[2].missing, MissingReason.SENTINEL)
        self.assertIs(resumed.observations[3].missing, MissingReason.UNREPORTED)
        self.assertEqual(resumed.definition.construction, MARKET_TOTAL_RETURN)
        self.assertEqual(set(resumed.normalization.inputs), {excess.reference, rf.reference})
        self.assertEqual(resumed.artifacts, (publication,))
        self.assertEqual(NormalizedSeries.from_json(resumed.to_json()), resumed)
        publication = _publication(b"date,Market-RF,RF\n2001-01,.04,\n")
        available_excess = _series(Measurement.MARKET_EXCESS_RETURN, ((_JAN, ".04"),), artifacts=(publication,))
        missing_rf = _series(Measurement.RISK_FREE_RETURN, ((_JAN, None),), artifacts=(publication,))
        self.assertIs(_market(available_excess, missing_rf).observations[0].missing, MissingReason.SENTINEL)

    def test_market_rejects_distinct_vintages_of_the_same_source_revision(self):
        earlier = _publication(vintage=_FEB)
        later = _publication(vintage=_MAR)
        excess = _series(Measurement.MARKET_EXCESS_RETURN, ((_JAN, ".04"),), artifacts=(earlier,))
        cash = _series(Measurement.RISK_FREE_RETURN, ((_JAN, ".01"),), artifacts=(later,))
        self.assertEqual(earlier.source, later.source)
        self.assertEqual(earlier.sha256, later.sha256)
        with self.assertRaisesRegex(HistoricalDataError, "shared publication artifact evidence"):
            _market(excess, cash)

    def test_market_rejects_different_publications_even_with_a_shared_inventory(self):
        first = _publication(vintage=_FEB)
        different = _publication(b"date,Market-RF,RF\n2001-01,.05,.01\n", vintage=_FEB)
        excess = _series(Measurement.MARKET_EXCESS_RETURN, ((_JAN, ".04"),), artifacts=(first, different))
        cash = _series(Measurement.RISK_FREE_RETURN, ((_JAN, ".01"),), artifacts=(different, first))
        self.assertEqual(excess.artifacts, cash.artifacts)
        with self.assertRaisesRegex(HistoricalDataError, "conflicting publication evidence for 2001-01-01"):
            _market(excess, cash)

    def test_market_rejects_missing_publication_or_observation_links(self):
        excess = _series(Measurement.MARKET_EXCESS_RETURN, ((_JAN, ".04"),))
        cash = _series(Measurement.RISK_FREE_RETURN, ((_JAN, ".01"),))
        uncited = replace(cash, observations=(replace(cash.observations[0], artifact_content_id=None),))
        unscoped_cash = replace(cash, artifacts=(), observations=uncited.observations)
        for invalid in (uncited, unscoped_cash):
            with self.subTest(artifacts=invalid.artifacts), self.assertRaisesRegex(
                HistoricalDataError, "shared publication artifact evidence",
            ):
                _market(excess, invalid)

    def test_market_rejects_conflicting_reported_observation_vintages(self):
        excess = _series(Measurement.MARKET_EXCESS_RETURN, ((_JAN, ".04"),))
        cash = _series(Measurement.RISK_FREE_RETURN, ((_JAN, ".01"),))
        with self.assertRaisesRegex(HistoricalDataError, "conflicting publication evidence"):
            _market(replace(excess, observations=(replace(excess.observations[0], vintage_on=_FEB),)),
                    replace(cash, observations=(replace(cash.observations[0], vintage_on=_MAR),)))

    def test_measurements_retain_separate_validation_bounds_and_timing(self):
        for measurement in (Measurement.MARKET_EXCESS_RETURN, Measurement.FACTOR_PREMIUM):
            series = _series(measurement, ((_JAN, "-1.3"),))
            self.assertEqual(series.observations[0].value, Decimal("-1.3"))
            with self.assertRaisesRegex(HistoricalDataError, "calendar period"):
                replace(series.definition, timing=Timing.POINT_IN_TIME)
        for measurement in (Measurement.TOTAL_RETURN, Measurement.RISK_FREE_RETURN):
            with self.assertRaisesRegex(HistoricalDataError, "below -100%"):
                _series(measurement, ((_JAN, "-1.01"),))
        self.assertIsNot(Measurement.RISK_FREE_RETURN, Measurement.INTEREST_RATE)
        with self.assertRaisesRegex(HistoricalDataError, "below -100%"):
            _market(_series(Measurement.MARKET_EXCESS_RETURN, ((_JAN, "-1.3"),)),
                    _series(Measurement.RISK_FREE_RETURN, ((_JAN, ".1"),)))

    def test_market_requires_compatible_measurement_dataset_currency_and_frequency(self):
        excess = _series(Measurement.MARKET_EXCESS_RETURN, ((_JAN, ".04"),))
        for cash in (
            _series(Measurement.INTEREST_RATE, ((_JAN, ".1"),)),
            _series(Measurement.RISK_FREE_RETURN, ((_JAN, ".1"),), currency="CAD"),
            _series(Measurement.RISK_FREE_RETURN, ((_JAN, ".1"),), frequency=Frequency.ANNUAL),
            _series(Measurement.RISK_FREE_RETURN, ((_JAN, ".1"),), unit=Unit.PERCENT),
            _series(Measurement.RISK_FREE_RETURN, ((_JAN, ".1"),), source=Revision("other-dataset", "1")),
        ):
            with self.subTest(definition=cash.definition), self.assertRaises(HistoricalDataError):
                _market(excess, cash)

    def test_market_inherits_both_artifacts_and_permission_restrictions(self):
        source = SourceDefinition(_SOURCE, "Publisher", "Synthetic research", (AcquisitionMethod.LOCAL_FILE,),
                                  permissions=PermissionPolicy(Revision("source-research", "1"), (
                                      UsagePermission(DataUse.INTERNAL_RESEARCH, PermissionStatus.PERMITTED),
                                      UsagePermission(DataUse.PUBLIC_COMPUTATION, PermissionStatus.PERMITTED),
                                  )))
        restriction = PermissionPolicy(Revision("rf-restriction", "1"), (
            UsagePermission(DataUse.PUBLIC_COMPUTATION, PermissionStatus.PROHIBITED),
        ))

        def artifact(native, policy=None):
            return ScopedRawArtifact.from_bytes(
                native.encode(), source=_SOURCE, name=f"{native}.csv", format=ArtifactFormat.CSV,
                acquisition_method=AcquisitionMethod.LOCAL_FILE, retention=RawRetention.REFERENCE_ONLY,
                source_series=(SourceSeries(_SOURCE, native, policy),),
            )

        publication = _publication(risk_free_policy=restriction)
        market = _series(Measurement.MARKET_EXCESS_RETURN, ((_JAN, ".04"),),
                         artifacts=(publication, artifact("Market-RF")))
        cash = _series(Measurement.RISK_FREE_RETURN, ((_JAN, ".01"),),
                       artifacts=(publication, artifact("RF", restriction)), policy=restriction)
        derived = _market(market, cash)
        self.assertEqual(set(derived.artifacts), set(market.artifacts + cash.artifacts))
        self.assertEqual(set(derived.definition.sources), set(market.definition.sources + cash.definition.sources))
        original = (market, cash)
        self.assertTrue(assess_usage((derived,), (source,), DataUse.INTERNAL_RESEARCH, lineage=original).explicitly_permitted)
        self.assertIs(assess_usage((derived,), (source,), DataUse.PUBLIC_COMPUTATION, lineage=original).status,
                      PermissionStatus.PROHIBITED)
