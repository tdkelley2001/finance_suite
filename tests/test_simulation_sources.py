"""Source boundaries for indexed execution, including canonical deserialization."""

from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from examples.calibration_research import fixture, report
from examples.simulation_workloads import workload
from moneylab.calibration.alternatives import ParameterSet
from moneylab.calibration.conversion import CONVERSION
from moneylab.calibration.research import realize, reopen
from moneylab.domain.values import Revision
from moneylab.economics.parameters import ConstantSeries, ParameterProvenance, ParameterSourceKind as Kind
from moneylab.economics.paths import AnnualRate, EconomicPath, constant_path
from moneylab.historical.provenance import PermissionStatus
from moneylab.historical.storage import HistoricalStore
from moneylab.replay.execution import replay
from moneylab.simulation.specification import Gaussian, Supplied

from test_replay_execution import MAR20, OMIT, cash_plan, rate_history


class ResearchSources(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.case, = workload(months=2).cases
        cls.parameters = cls.case.source.parameters
        evidence = fixture()
        study = report(evidence)
        cls.records = reopen(evidence, study.to_json(), study.content_id).parameter_sets

    def test_explicit_research_markers_require_records(self):
        for provenance in (
            ParameterProvenance(Kind.RESEARCH_CALIBRATION),
            ParameterProvenance(Kind.USER_HYPOTHESIS, calibration=Revision("fit", "1")),
            ParameterProvenance(Kind.SCENARIO_ALTERNATIVE, dataset=Revision("evidence", "1")),
            ParameterProvenance(Kind.SYNTHETIC_VALIDATION, source=CONVERSION),
            ParameterProvenance(Kind.USER_HYPOTHESIS, source=Revision("parameter-proposal", "1")),
        ):
            with self.subTest(provenance=provenance):
                with self.assertRaisesRegex(ValueError, "research parameter set"):
                    Gaussian(replace(self.parameters, provenance=provenance), 0)

    def test_series_lineage_includes_constants_and_mixed_origins(self):
        for provenance in (
            ParameterProvenance(Kind.RESEARCH_CALIBRATION),
            ParameterProvenance(Kind.SCENARIO_ALTERNATIVE, calibration=Revision("prior", "2")),
            ParameterProvenance(Kind.USER_HYPOTHESIS, dataset=Revision("evidence", "2")),
        ):
            series = self.parameters.series
            marked = replace(series[-1], provenance=provenance)
            constant = ConstantSeries(replace(marked.series, id="reserve"), Decimal(0), provenance)
            for items in ((*series[:-1], marked), (*series, constant)):
                with self.subTest(provenance=provenance, series=len(items)):
                    with self.assertRaisesRegex(ValueError, "research parameter set"):
                        Gaussian(replace(self.parameters, series=items), 1)

    def test_research_record_must_match_and_permit_private_simulation(self):
        root, child = self.records[:2]
        with self.assertRaisesRegex(ValueError, "do not match"):
            Gaussian(root.effective, 173, child)
        # EvidenceReference already rejects modified usage. Exercise this boundary
        # independently of which usage reviews the evidence layer currently admits.
        for status in (PermissionStatus.PROHIBITED, PermissionStatus.CONDITIONAL, PermissionStatus.UNKNOWN):
            restricted = replace(root.usage, private_simulation=status)
            with self.subTest(status=status), patch.object(ParameterSet, "usage", restricted):
                with self.assertRaises(PermissionError):
                    Gaussian(root.effective, 173, root)

    def test_other_series_evidence_is_not_covered_by_the_attached_record(self):
        root = self.records[0]
        p = root.effective
        for field in ("dataset", "calibration"):
            original = getattr(p.provenance, field)
            foreign = replace(p.provenance, **{field: replace(original, version="other")})
            series = (replace(p.series[0], provenance=foreign), *p.series[1:])
            conflicting = replace(p, series=series)
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "series lineage"):
                Gaussian(conflicting, 173, replace(root, effective=conflicting))

    def test_verified_research_roots_and_alternatives(self):
        for record in self.records:
            with self.subTest(revision=record.revision):
                with self.assertRaises(ValueError):
                    Gaussian(record.effective, 173)
                source = Gaussian(record.effective, 173, record)
                self.assertEqual(source, Gaussian.from_json(source.to_json()))
                start = self.case.strategy.start
                expected = realize(record, start, 2, seed=173, index=7)
                self.assertEqual(source.path(start, 2, 7).to_json(), expected.path.to_json())

    def test_independent_assumptions_keep_their_own_provenance(self):
        for kind in (Kind.SYNTHETIC_VALIDATION, Kind.USER_HYPOTHESIS, Kind.SCENARIO_ALTERNATIVE):
            provenance = ParameterProvenance(kind, source=Revision("illustration", "1"))
            p = replace(self.parameters, provenance=provenance,
                        series=tuple(replace(x, provenance=provenance) for x in self.parameters.series))
            source = Gaussian(p, 42)
            self.assertEqual(Gaussian.from_json(source.to_json()), source)
            self.assertEqual(source.path(self.case.strategy.start, 2, 0).horizon_months, 2)


class SuppliedSources(unittest.TestCase):
    def test_reconstruction_and_each_replay_marker_require_historical_replay(self):
        with TemporaryDirectory() as folder:
            history = rate_history(HistoricalStore(Path(folder)))
            plan = cash_plan(100, 2)
            window = history.window(MAR20, plan.start_on, plan.horizon)
            path = history.path(window)
            metadata = path.metadata
            for candidate in (
                EconomicPath.from_json(path.to_json()),
                path.subpath(path.start_on, path.months[0].end_before),
                replace(path, metadata=replace(metadata, source=None)),
                replace(path, metadata=replace(metadata, methodology=Revision("other", "1"))),
            ):
                with self.subTest(metadata=candidate.metadata):
                    with self.assertRaisesRegex(ValueError, "historical replay"):
                        Supplied(candidate)
            result = replay(plan, history, window, unknown_costs=OMIT)
            self.assertEqual(result.last.net_worth, 100)
            self.assertEqual(result.result.execution.path_content_id, path.content_id)

    def test_ordinary_sourced_path_round_trip(self):
        case, = workload(months=2).cases
        series = tuple(x.series for x in case.source.parameters.series)
        path = constant_path(case.strategy.start, 2, series,
                             tuple(AnnualRate(x.id, Decimal(0)) for x in series),
                             source=Revision("illustration", "1"))
        restored = Supplied.from_json(Supplied(path).to_json())
        self.assertEqual(restored.path(path.start_on, 2, 3).content_id, path.content_id)
