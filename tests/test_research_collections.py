"""Synthetic releases and independently specified complete-case calendars."""

from dataclasses import FrozenInstanceError, replace
from datetime import date
from decimal import Decimal as D
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from moneylab.domain.values import Revision
from moneylab.historical._records import HistoricalDataError
from moneylab.historical.french import FRENCH_SOURCES
from moneylab.historical.funds import BY_TICKER, COLLECTION, SOURCE_REVISION
from moneylab.historical.imports import derive_index_changes
from moneylab.historical.nport import normalize_fund, quarter_fields
from moneylab.historical.provenance import DataUse, PermissionStatus, SourceSeries
from moneylab.historical.refresh import Status, refresh
from moneylab.historical.releases import DatasetRelease
from moneylab.historical.research import describe
from moneylab.historical.research_catalog import (
    CANDIDATES, FRENCH_RF, RECIPES, CollectionDefinition, Recipe, Universe, Valuation,
)
from moneylab.historical.research_collections import ResolvedCollection, bind, months, publish, reopen, resolve_all
from moneylab.historical.series import (
    Adjustments, CostBasis, Frequency, Measurement, MissingReason, Normalization, NormalizedSeries, Observation,
    Period, PriceBasis, Quality, Seasonality, SeriesDefinition, Timing, Unit, period_containing,
)
from moneylab.historical.storage import HistoricalStore

from test_french_acquisition import _Transport, _render, _zip
from test_fund_research import synthetic_releases
from test_historical_data import artifact, policy, source
from test_nport import STAMP, TODAY, fixture


PERMIT = PermissionStatus.PERMITTED
DENY = PermissionStatus.PROHIBITED
RESEARCH = DataUse.INTERNAL_RESEARCH
PUBLIC = DataUse.PUBLIC_COMPUTATION
ALLOW = policy("allow", (RESEARCH, PERMIT), (DataUse.RETAIN_NORMALIZED_OBSERVATIONS, PERMIT))
BIL = BY_TICKER["BIL"]
CASH = Recipe(Universe.CASH, "Synthetic RF and ETF timing check.", (FRENCH_RF, BIL.key))
DATES = [date(y, m, 1) for y in range(2020, 2025) for m in range(1, 13)]


def save(store, family, publisher, histories, *, version="1", permissions=None):
    for item in {a for history in histories for a in history.artifacts}:
        store.save_artifact(item, publisher)
    release = DatasetRelease(Revision(family, version), STAMP, tuple(s.reference for s in histories),
                             (publisher,), permissions=permissions)
    return store.save_release(release, series=histories)


def save_fund(store):
    publisher = source(SOURCE_REVISION.id, permissions=ALLOW)
    files, records = [], {}
    for index in range(20):
        quarter = f"{2020 + (index + 1) // 4}q{(index + 1) % 4 + 1}"
        header, rows = fixture(BIL, quarter)
        for row in rows:
            row["total_return_pct"] = None if row["month_end"] == date(2021, 3, 31) else 0.5
        names = [f"{quarter}-{kind}.parquet" for kind in ("filings", "returns")]
        files.extend(artifact(name.encode(), origin=publisher, name=name, acquired_at=STAMP) for name in names)
        for _, end, field in quarter_fields([header], rows, quarter, TODAY, *names):
            records[end] = [field]
    history = normalize_fund(BIL, SourceSeries(publisher.revision, BIL.native_id), records, files)
    return save(store, COLLECTION, publisher, (history,))


def save_rf(store, *, version="1", value=".001", release_policy=None, artifact_policy=None,
            native_policy=None, publisher_policy=ALLOW, **overrides):
    publisher = source("french-us", permissions=publisher_policy)
    link = SourceSeries(publisher.revision, "monthly-factors/RF", native_policy)
    evidence = artifact(b"RF", origin=publisher, permissions=artifact_policy, source_series=(link,), acquired_at=STAMP)
    rule = CANDIDATES[FRENCH_RF]
    d = SeriesDefinition(Revision(FRENCH_RF, "1"), "RF", "Synthetic holding return", rule.measurement,
                         Unit.FRACTION, Frequency.MONTHLY, Timing.CALENDAR_PERIOD, (link,), "USD",
                         rule.adjustments, rule.construction)
    d = replace(d, **overrides)
    rows = []
    for day in DATES if d.frequency is Frequency.MONTHLY else DATES[:1]:
        if day == date(2021, 2, 1):
            continue
        missing = day == date(2022, 6, 1)
        x = D(0) if day == date(2020, 1, 1) else D(value)
        rows.append(Observation(FRENCH_RF, period_containing(day, d.frequency), None if missing else x,
                                MissingReason.BLANK if missing else None, None if missing else Quality.OBSERVED,
                                artifact_content_id=evidence.content_id))
    series = NormalizedSeries(d, tuple(rows), Normalization(rule.normalization), (evidence,))
    return save(store, "french-us", publisher, (series,), version=version, permissions=release_policy)


class CollectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        directory = TemporaryDirectory()
        cls.addClassCleanup(directory.cleanup)
        cls.fund = HistoricalStore(Path(directory.name) / "class")
        cls.fund_ref = save_fund(cls.fund)

    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.rf = HistoricalStore(Path(directory.name) / "rf")
        self.output = HistoricalStore(Path(directory.name) / "out")
        self.stores = (self.rf, self.fund)

    def define(self, **opts):
        ref = save_rf(self.rf, **opts)
        pins = {"french-us": ref.content_id, COLLECTION: self.fund_ref.content_id}
        return bind(self.stores, "sample", recipe=CASH, pins=pins)

    def test_missing_absent_and_zero_are_distinct(self):
        panel, = resolve_all(self.stores, [self.define()])
        m = panel.manifest
        self.assertEqual(panel.columns, (FRENCH_RF, BIL.key))
        self.assertEqual(m.nominal, Period(date(2020, 1, 1), date(2025, 1, 1)))
        self.assertEqual(m.count, 57)
        rf, fund = m.histories
        self.assertEqual([g.reason for g in rf.gaps], ["absent", "explicit/blank"])
        self.assertEqual((rf.explicit_missing, fund.explicit_missing), (1, 1))
        self.assertEqual(fund.gaps[0].reason, "explicit/unreported")
        self.assertEqual(panel.blocks[0][0].values, (D(0), D(".005")))
        self.assertEqual(panel.blocks[1][0].values, (D(".001"), D(".005")))
        self.assertEqual([row.month for block in panel.blocks for row in block],
                         [d for d in DATES if d not in (date(2021, 2, 1), date(2021, 3, 1), date(2022, 6, 1))])

    def test_contiguity_and_overlapping_horizons(self):
        panel, = resolve_all(self.stores, [self.define()])
        m = panel.manifest
        self.assertEqual(m.segments, (Period(date(2020, 1, 1), date(2021, 2, 1)),
                                      Period(date(2021, 4, 1), date(2022, 6, 1)),
                                      Period(date(2022, 7, 1), date(2025, 1, 1))))
        self.assertEqual([len(b) for b in panel.blocks], [13, 14, 30])
        self.assertEqual(months(m.longest), 30)
        self.assertEqual([m.windows(y) for y in (1, 2, 3, 5, 10, 20, 30)], [24, 7, 0, 0, 0, 0, 0])
        for invalid in (True, 0, -1, 2.5):
            with self.assertRaises(HistoricalDataError):
                m.windows(invalid)
        report = describe(panel)
        self.assertAlmostEqual(report["complete_case_statistics"][FRENCH_RF]["mean_monthly"], .001 * 56/57)
        self.assertIsNone(report["monthly_correlations"][0][1])

    def test_definition_and_manifest_are_canonical_and_location_independent(self):
        d = self.define()
        self.assertEqual(d, CollectionDefinition.from_json(d.to_json()))
        self.assertEqual(d.content_id, replace(d, members=d.members[::-1]).content_id)
        with self.assertRaises(FrozenInstanceError):
            d.currency = "EUR"
        original, = publish(self.stores, self.output, [d])
        m = original.manifest
        self.assertEqual(ResolvedCollection.from_json(m.to_json()), m)
        self.assertNotIn("observations", json.loads(m.to_json()))
        self.assertNotIn(str(self.rf.root), m.to_json())
        with TemporaryDirectory() as relocated:
            other = HistoricalStore(shutil.copytree(self.rf.root, Path(relocated) / "copy"))
            self.assertEqual(reopen([self.fund, other], self.output, [m.content_id]), (original,))

    def test_later_release_cannot_replace_the_selected_vintage(self):
        first = self.define()
        old, = publish(self.stores, self.output, [first])
        second = self.define(version="2", value=".007")
        new, = publish(self.stores, self.output, [second])
        self.assertNotEqual(old.manifest.content_id, new.manifest.content_id)
        self.assertEqual(old.blocks[0][1].values[0], D(".001"))
        self.assertEqual(new.blocks[0][1].values[0], D(".007"))
        self.assertEqual(reopen(self.stores, self.output, [old.manifest.content_id]), (old,))
        self.assertEqual(len(list((self.output.root / "collections").glob("*.json"))), 2)

    def test_wrong_series_release_and_missing_store_cannot_publish(self):
        d = self.define()
        a, b = d.members
        for changed in (replace(a, series=replace(a.series, content_id="0"*64)),
                        replace(a, release=replace(a.release, content_id="1"*64))):
            with self.assertRaises(HistoricalDataError):
                publish(self.stores, self.output, [d, replace(d, members=(changed, b))])
        self.assertFalse((self.output.root / "collections").exists())
        with self.assertRaisesRegex(HistoricalDataError, "missing cash"):
            resolve_all([self.rf], [d])
        with self.assertRaisesRegex(HistoricalDataError, "missing inflation"):
            bind(self.stores, "core", pins={})

    def test_rejects_relabeling_unsupported_mappings_and_policies(self):
        d = self.define()
        a, b = d.members
        for changes in (dict(exposure="us-equity-broad"), dict(exposure=None),
                        dict(measurement=Measurement.TOTAL_RETURN), dict(valuation=Valuation.NAV)):
            with self.assertRaises(HistoricalDataError):
                replace(a, mapping=replace(a.mapping, **changes))
        for changes in (dict(currency="GBP"), dict(timing=Timing.REFERENCE_PERIOD), dict(usage=PUBLIC),
                        dict(costs=Revision("deduct-fund-costs", "1")), dict(alignment=Revision("forward-fill", "1")),
                        dict(universe=Universe.TREASURY), dict(members=(a,)), dict(members=(a, b, b))):
            with self.assertRaises(ValueError):
                replace(d, **changes)

    def test_semantics_checked_on_the_actual_stored_definition(self):
        rule = CANDIDATES[FRENCH_RF]
        bad = [dict(currency="EUR"), dict(unit=Unit.PERCENT), dict(frequency=Frequency.DAILY),
               dict(frequency=Frequency.ANNUAL), dict(construction=Revision("other", "1")),
               dict(adjustments=replace(rule.adjustments, price_basis=PriceBasis.REAL)),
               dict(adjustments=replace(rule.adjustments, cost_basis=CostBasis.GROSS))]
        bad.extend(dict(measurement=m) for m in (Measurement.INTEREST_RATE, Measurement.PRICE_RETURN,
                   Measurement.TOTAL_RETURN, Measurement.FACTOR_PREMIUM, Measurement.MARKET_EXCESS_RETURN,
                   Measurement.INFLATION, Measurement.BILL_BANK_DISCOUNT_RATE))
        for i, changes in enumerate(bad):
            with self.subTest(changes=changes):
                d = self.define(version=str(i), **changes)
                with self.assertRaises(HistoricalDataError):
                    resolve_all(self.stores, [d])

    def test_restrictions_survive_release_source_and_artifact_resolution(self):
        restricted = policy("deny", (RESEARCH, DENY))
        for field in ("release_policy", "native_policy", "artifact_policy", "publisher_policy"):
            with self.subTest(field=field), TemporaryDirectory() as root:
                origin = HistoricalStore(root)
                rule = policy("publish", (DataUse.RETAIN_NORMALIZED_OBSERVATIONS, PERMIT), (RESEARCH, DENY))
                ref = save_rf(origin, **{field: rule if field == "publisher_policy" else restricted})
                stores = [self.fund, origin]
                d = bind(stores, "restricted", recipe=CASH,
                         pins={"french-us": ref.content_id, COLLECTION: self.fund_ref.content_id})
                with self.assertRaisesRegex(HistoricalDataError, "internal research"):
                    resolve_all(stores, [d])
        d = self.define(release_policy=policy("private", (PUBLIC, DENY)))
        panel, = resolve_all(self.stores, [d])
        statuses = {u.use: u.status for u in panel.manifest.permissions}
        self.assertIs(statuses[PUBLIC], DENY)
        self.assertIs(statuses[DataUse.DERIVED_OUTPUT_DISPLAY], PermissionStatus.UNKNOWN)
        self.assertIs(statuses[RESEARCH], PERMIT)

    def test_unresolved_internal_use_cannot_be_overridden_by_another_member(self):
        retention_only = policy("retention", (DataUse.RETAIN_NORMALIZED_OBSERVATIONS, PERMIT))
        d = self.define(publisher_policy=retention_only)
        with self.assertRaisesRegex(HistoricalDataError, "internal research"):
            resolve_all(self.stores, [d])

    def test_distinct_vintage_changes_identity_without_a_return_revision(self):
        a, b = resolve_all(self.stores, [self.define(), self.define(version="2")])
        self.assertEqual(a.blocks, b.blocks)
        self.assertEqual(a.manifest.definition.members[0].series, b.manifest.definition.members[0].series)
        self.assertNotEqual(a.manifest.content_id, b.manifest.content_id)

    def test_offline_command_reopens_exact_inputs_and_reports_lost_evidence(self):
        m = publish(self.stores, self.output, [self.define()])[0].manifest
        code = """
import sys
def audit(name, args):
    if name.startswith("socket."):
        raise AssertionError("network is disabled")
sys.addaudithook(audit)
from moneylab.historical.research import main
result = main()
assert not {'streamlit', 'supabase', 'pyarrow', 'moneylab.historical.transport',
            'moneylab.historical.acquisition', 'moneylab.historical.nport_publication'} & set(sys.modules)
raise SystemExit(result)
"""
        args = [sys.executable, "-c", code, "--store", str(self.rf.root), "--store", str(self.fund.root),
                "--collection-store", str(self.output.root), "--load", m.content_id, "--json"]
        result = subprocess.run(args, text=True, capture_output=True, timeout=40)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)[0]["complete_months"], 57)
        next((self.rf.root / "artifacts").glob("*.json")).write_bytes(b"invalid")
        failed = subprocess.run(args, text=True, capture_output=True, timeout=40)
        self.assertEqual(failed.returncode, 1)
        self.assertIn("mismatch", failed.stderr)

    def test_manifest_cannot_lie_about_coverage_even_with_a_new_hash(self):
        m = publish(self.stores, self.output, [self.define()])[0].manifest
        changed = replace(m, segments=(m.nominal,))
        path = self.output.root / "collections" / (changed.content_id + ".json")
        path.write_bytes(changed.to_json().encode())
        with self.assertRaisesRegex(HistoricalDataError, "verified dependencies"):
            reopen(self.stores, self.output, [changed.content_id])
        self.assertEqual(reopen(self.stores, self.output, [m.content_id])[0].manifest, m)


def save_cpi(store, *, values=None):
    publisher = source("bls-cpi", permissions=ALLOW)
    native = SourceSeries(publisher.revision, "CUUR0000SA0")
    evidence = artifact(b"CPI", origin=publisher, source_series=(native,), acquired_at=STAMP)
    definition = SeriesDefinition(
        Revision("bls-cuur0000sa0", "1"), "CPI-U", "Synthetic index", Measurement.CONSUMER_PRICE_INDEX,
        Unit.INDEX_POINTS, Frequency.MONTHLY, Timing.REFERENCE_PERIOD, (native,), "USD",
        Adjustments(Seasonality.UNADJUSTED, PriceBasis.NOMINAL),
    )
    observations = tuple(Observation(definition.revision.id, period_containing(day, Frequency.MONTHLY),
                                     D(100 + i if values is None else values[i]), quality=Quality.OBSERVED,
                                     artifact_content_id=evidence.content_id)
                         for i, day in enumerate(DATES[:12]))
    levels = NormalizedSeries(definition, observations, Normalization(Revision("test", "1")), (evidence,))
    inflation = derive_index_changes(levels, Revision("bls-cpi-inflation-unadjusted", "1"),
                                     name="Inflation", meaning="Synthetic change")
    return save(store, "bls-cpi", publisher, (levels, inflation))


class ReviewedPanelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        directory = TemporaryDirectory()
        cls.addClassCleanup(directory.cleanup)
        market = HistoricalStore(Path(directory.name) / "markets")
        prices = HistoricalStore(Path(directory.name) / "prices")
        cls.stores = (market, prices)
        refs = synthetic_releases(market)
        pins = {ref.revision.id: ref.content_id for ref in refs.values()}
        pins["bls-cpi"] = save_cpi(prices).content_id
        for family in ("french-developed-ex-us", "french-emerging"):
            adapter = FRENCH_SOURCES[family]
            monthly, annual = adapter.tables
            local = replace(adapter, tables=(replace(monthly, start_on=date(2019, 7, 1)),
                                              replace(annual, start_on=date(2020, 1, 1))))
            payload = _Transport(_zip(local.member, _render(local, vintage=date(2020, 12, 1))))
            report, = refresh(market, (local,), payload, acquired_at="2021-02-02T15:00:00Z", as_of=date(2021, 2, 2))
            if report.status is not Status.UPDATED:
                raise AssertionError(report.message)
            pins[family] = report.current.content_id
        definitions = [bind(cls.stores, key, pins=pins) for key in RECIPES]
        other = replace(RECIPES["core"], keys=tuple(BY_TICKER["LQD"].key if k == BY_TICKER["USIG"].key else k
                                                   for k in RECIPES["core"].keys))
        definitions.append(bind(cls.stores, "core", recipe=other, pins=pins))
        cls.panels = dict(zip((*RECIPES, "alternative"), resolve_all(cls.stores, definitions), strict=True))

    def test_nine_role_panel_keeps_mixed_basis_and_timing(self):
        p = self.panels["core"]
        self.assertEqual(len(p.columns), 9)
        self.assertEqual([row.month for row in p.blocks[0]], [date(2020, 3, 1), date(2020, 4, 1)])
        columns = {m.mapping.exposure: m.mapping for m in p.manifest.definition.members}
        self.assertEqual(len(columns), 9)
        self.assertIs(columns[None].measurement, Measurement.INFLATION)
        self.assertIs(columns["cash"].measurement, Measurement.RISK_FREE_RETURN)
        self.assertIs(columns["cash"].adjustments.cost_basis, CostBasis.UNKNOWN)
        self.assertIs(columns["us-treasury-short"].adjustments.cost_basis, CostBasis.GROSS)
        self.assertIs(columns["us-bond-aggregate"].adjustments.cost_basis, CostBasis.NET)
        self.assertEqual({s.valuation for s in columns.values()},
                         {Valuation.CPI, Valuation.MARKET, Valuation.RF, Valuation.CURVE, Valuation.NAV})
        first = dict(zip(p.columns, p.blocks[0][0].values))
        self.assertEqual(first["french-us-market-total-return"], D(".027"))
        self.assertEqual(first[BY_TICKER["USIG"].key], D("-.0175"))
        self.assertAlmostEqual(float(first[columns[None].series_id]), 1/101)
        self.assertEqual(self.panels["long"].manifest.count, 3)
        self.assertEqual(len(self.panels["long"].columns), 5)

    def test_duplicate_exposures_and_incomplete_core_are_rejected(self):
        d = self.panels["core"].manifest.definition
        other = self.panels["alternative"].manifest.definition
        alternate = next(m for m in other.members if m.mapping.series_id == BY_TICKER["LQD"].key)
        with self.assertRaisesRegex(HistoricalDataError, "duplicate"):
            replace(d, members=(*d.members, alternate))
        with self.assertRaisesRegex(HistoricalDataError, "missing.*us-bond-aggregate"):
            replace(d, members=tuple(m for m in d.members if m.mapping.exposure != "us-bond-aggregate"))
        with self.assertRaisesRegex(HistoricalDataError, "missing.*inflation"):
            replace(d, members=tuple(m for m in d.members if m.mapping.exposure is not None))

    def test_alternative_mapping_changes_identity_even_with_equal_returns(self):
        core, altered = (self.panels[k] for k in ("core", "alternative"))
        self.assertEqual(core.blocks, altered.blocks)
        self.assertNotEqual(core.manifest.content_id, altered.manifest.content_id)
        observed = self.panels["observed"].manifest
        self.assertEqual(sum(m.mapping.valuation is Valuation.NAV for m in observed.definition.members), 5)
        self.assertNotIn(Valuation.CURVE, [m.mapping.valuation for m in observed.definition.members])

    def test_unreviewed_parent_cannot_be_substituted_across_releases(self):
        prices = self.stores[1]
        d = self.panels["long"].manifest.definition
        cpi = next(m for m in d.members if m.mapping.exposure is None)
        data = prices.load_release(cpi.release.revision, expected_content_id=cpi.release.content_id)
        orphan_release = replace(data.release, revision=Revision("bls-cpi", "missing-level"), series=(cpi.series,))
        # The level still exists on disk. This vintage does not attest to it.
        orphan = prices.save_release(orphan_release)
        mixed = replace(d, members=tuple(replace(m, release=orphan) if m == cpi else m for m in d.members))
        with self.assertRaisesRegex(HistoricalDataError, "parent outside"):
            resolve_all(self.stores, [mixed])

    def test_comparison_membership_and_nonoverlapping_sources(self):
        treasury = self.panels["treasury-intermediate"]
        self.assertIn("treasury-par-5y", treasury.columns)
        self.assertIn("treasury-zero-10y", treasury.columns)
        self.assertIn("treasury-portfolio-extended-intermediate", treasury.columns)
        self.assertIn(BY_TICKER["VGIT"].key, treasury.columns)
        cash = self.panels["cash"]
        self.assertIsNone(cash.manifest.nominal)
        self.assertEqual(cash.blocks, ())
        self.assertEqual(cash.manifest.windows(1), 0)
        self.assertEqual(describe(cash)["complete_case_statistics"], {})
        self.assertEqual({m.mapping.valuation for m in cash.manifest.definition.members},
                         {Valuation.NAV, Valuation.CARRY, Valuation.ACCRUAL, Valuation.RF})
        bills = [h for h in cash.manifest.histories if h.series_id.startswith("treasury-bill-")]
        self.assertEqual(len(bills), 6)
        for item in bills:
            self.assertEqual(item.source_release.revision.id, "us-treasury-bill-quotes")
            self.assertTrue(item.gaps[0].reason.startswith("explicit/unavailable/"))
