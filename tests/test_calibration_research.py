from dataclasses import replace
from decimal import Decimal as D
import math
import unittest

import numpy as np

from examples.calibration_research import execute, fixture, report
from examples.historical_replay import START, US
from moneylab.calibration.alternatives import (
    Edit, Origin, ParameterSet, Proposal, calibrated, derive, resolve_tree,
)
from moneylab.calibration.evidence import synthetic
from moneylab.calibration.estimates import fit
from moneylab.calibration.research import (
    Investigation, Realization, Status, investigate, realize, reopen, reopen_realization, same_draw_addresses, study,
)
from moneylab.calibration.samples import Interval, Method, Specification
from moneylab.domain.values import Revision
from moneylab.economics.parameters import AnnualExpectation, LogCorrelation, ParameterSourceKind
from moneylab.economics.statistics import monthly_log_parameters
from moneylab.historical.provenance import PermissionStatus
from moneylab.historical.research_catalog import CANDIDATES, PINS, CollectionDefinition, Selection, Universe
from moneylab.historical.series import Period, SeriesReference
from moneylab.historical.storage import ReleaseReference


GEO = AnnualExpectation.GEOMETRIC_GROWTH
SIMPLE = AnnualExpectation.EXPECTED_SIMPLE_RETURN
SOURCE = Revision("synthetic-research", "1")


def proposal(root, name, *edits, origin=Origin.CUSTOM, matrix=None):
    return Proposal(root.content_id, Revision(name, "1"), origin, SOURCE, "Example sensitivity", edits, matrix)


def stock(parameters):
    return next(x for x in parameters.effective.series if x.series.id == US)


class ResolutionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.e = fixture()
        cls.spec = Specification(cls.e.reference, Method.COMMON)
        cls.root = calibrated(cls.e, fit(cls.e, cls.spec))

    def test_convention_and_volatility_semantics(self):
        root = self.root
        original = root.to_json()
        for convention in (SIMPLE, GEO):
            first = derive(root, proposal(root, "first", Edit(US, D(".08"), convention), origin=Origin.FORWARD))
            child = derive(first, proposal(first, "second", Edit(US, annual_log_sd=D(".30"))))
            final = stock(child)
            self.assertEqual(final.expectation_convention, convention)
            mu = math.log1p(.08) - (.3**2/2 if convention is SIMPLE else 0)
            self.assertAlmostEqual(float(monthly_log_parameters(final).mean), mu/12)
            self.assertEqual(child.changes[0].before, stock(first))
            self.assertEqual(child.changes[0].after, final)
            self.assertEqual(child.ancestors[-1].identity, first.content_id)
            self.assertEqual(child.ancestors[0].identity, root.content_id)
            self.assertEqual(child.effective.provenance.kind, ParameterSourceKind.USER_HYPOTHESIS)
            self.assertEqual(child, ParameterSet.from_json(child.to_json()))
            self.assertEqual(resolve_tree(root, (child.proposal, first.proposal)), (root, first, child))
        self.assertEqual(root.to_json(), original)
        self.assertEqual(root.origin, Origin.SYNTHETIC)

    def test_active_set_requires_explicit_matrix(self):
        parent = self.root
        request = proposal(parent, "constant", Edit(US, annual_log_sd=D(0)))
        with self.assertRaises(ValueError):
            derive(parent, request)
        ids = tuple(k for k in parent.effective.correlation.series_ids if k != US)
        matrix = LogCorrelation(ids, ((D(1), D(0)), (D(0), D(1))))
        child = derive(parent, replace(request, correlation=matrix))
        self.assertEqual(child.original_correlation, parent.effective.correlation)
        self.assertNotIn(US, child.effective.correlation.series_ids)
        with self.assertRaises(ValueError):
            derive(child, proposal(child, "reactivate", Edit(US, annual_log_sd=D(".1"))))
        self.assertFalse(same_draw_addresses(realize(parent, START, 6, seed=3, index=1),
                                             realize(child, START, 6, seed=3, index=1)))

    def test_conflicts_unknown_roles_and_invalid_parameters(self):
        root = self.root
        edit = Edit(US, D(".05"), GEO)
        with self.assertRaises(ValueError):
            Edit(US, D(".05"))
        with self.assertRaises(ValueError):
            proposal(root, "duplicate", edit, edit)
        with self.assertRaises(ValueError):
            proposal(root, "false-source", edit, origin=Origin.EMPIRICAL)
        for invalid in (Edit("unknown", D(".05"), GEO), Edit(US, D(-1), SIMPLE),
                        Edit(US, annual_log_sd=D(11))):
            with self.assertRaises(ValueError):
                derive(root, proposal(root, "bad", invalid))
        with self.assertRaises(ValueError):
            derive(root, proposal(root, "wrong-dependence", matrix=LogCorrelation((), ())))
        with self.assertRaises(ValueError):
            LogCorrelation(("a", "b", "c"), ((D(1), D(1), D(1)), (D(1), D(1), D(0)), (D(1), D(0), D(1))))

    def test_cycles_and_wrong_parent(self):
        first = proposal(self.root, "a", Edit(US, D(".05"), GEO))
        child = derive(self.root, first)
        repeated = proposal(child, "a", Edit(US, D(".07"), GEO))
        for action in (lambda: derive(child, first), lambda: derive(child, repeated),
                       lambda: resolve_tree(self.root, (repeated,)),
                       lambda: resolve_tree(self.root, (first, repeated))):
            with self.assertRaises(ValueError):
                action()

    def test_same_seed_different_rank_and_index(self):
        root = self.root
        ids = root.effective.correlation.series_ids
        ones = LogCorrelation(ids, ((D(1),)*3,)*3)
        singular = derive(root, proposal(root, "singular", matrix=ones))
        a = realize(root, START, 12, seed=42, index=3)
        b = realize(singular, START, 12, seed=42, index=3)
        self.assertEqual(len(b.innovation_roles), 1)
        self.assertFalse(same_draw_addresses(a, b))
        self.assertFalse(same_draw_addresses(a, realize(root, START, 12, seed=42, index=4)))
        self.assertEqual(a, Realization.from_json(a.to_json()))
        self.assertEqual(a, reopen_realization(root, a.to_json(), a.content_id))
        with self.assertRaises(ValueError):
            reopen_realization(root, b.to_json(), b.content_id)
        with self.assertRaises(PermissionError):
            replace(a, usage=replace(a.usage, public_deployment=PermissionStatus.PERMITTED))

    def test_study_integrity_and_new_vintage(self):
        s = study(self.e, self.spec)
        retained = s.to_json()
        changed = {k: dict(c) for k, c in zip(self.e.reference.roles, self.e.columns)}
        changed[US][max(changed[US])] += D(".01")
        new = synthetic(changed)
        revised = study(new, Specification(new.reference, Method.COMMON))
        self.assertNotEqual(s.content_id, revised.content_id)
        self.assertNotEqual(s.parameter_sets[0].content_id, revised.parameter_sets[0].content_id)
        self.assertEqual(reopen(self.e, retained, s.content_id), s)
        with self.assertRaises(ValueError):
            reopen(new, retained, s.content_id)
        altered = replace(s, diagnostics=None)
        with self.assertRaises(ValueError):
            reopen(self.e, altered.to_json(), altered.content_id)
        with self.assertRaises(PermissionError):
            replace(self.e.reference, usage=replace(self.e.reference.usage,
                                                    commercial_use=PermissionStatus.PERMITTED))

    def test_unavailable_and_blocked_studies(self):
        short = Interval(Period(self.e.columns[0][0][0], self.e.columns[0][12][0]))
        s = study(self.e, replace(self.spec, interval=short))
        self.assertIs(s.primary.status, Status.UNAVAILABLE)
        self.assertEqual(s.parameter_sets, ())
        self.assertIsNone(s.diagnostics)
        m = CANDIDATES["bls-cpi-inflation-adjusted"]
        for pin, status in (("0"*64, Status.BLOCKED), (PINS[m.release_id], Status.INVALID)):
            member = Selection(m, ReleaseReference(Revision(m.release_id, "1"), pin),
                               SeriesReference(Revision(m.series_id, "1"), "1"*64))
            definition = CollectionDefinition(SOURCE, "preflight", Universe.REPLAY, (member,))
            outcome = investigate((), definition, Method.COMMON)
            self.assertIs(outcome.status, status)
            self.assertEqual(outcome, Investigation.from_json(outcome.to_json()))

    def test_full_synthetic_validation(self):
        s = report(self.e)
        self.assertEqual(len(s.parameter_sets), 7)
        self.assertEqual(s, reopen(self.e, s.to_json(), s.content_id))
        self.assertIs(s.primary.status, Status.READY)
        self.assertIn(Status.UNAVAILABLE, {a.status for a in s.comparisons})
        self.assertFalse(s.holdout.folds[0].failures)
        a = s.parameter_sets[0]
        b = next(p for p in s.parameter_sets if p.revision.id == "lower-growth")
        base, portfolio = execute(a)
        other, alternative = execute(b)
        self.assertTrue(same_draw_addresses(base, other))
        self.assertEqual(base.usage.public_deployment, PermissionStatus.UNKNOWN)
        self.assertEqual(portfolio.execution.path_content_id, base.path.content_id)
        self.assertEqual(60, portfolio.projection.completed_months)
        self.assertEqual(execute(b)[1].to_json(), alternative.to_json())
        self.assertLess(alternative.projection.months[-1].closing.net_worth,
                        portfolio.projection.months[-1].closing.net_worth)
        # Independent reconstruction of the full-rank, indexed innovations.
        rng = np.random.Generator(np.random.PCG64(np.random.SeedSequence(173, spawn_key=(7, 0))))
        z = rng.standard_normal((60, 3))
        for parameters, realization in ((a, base), (b, other)):
            p = parameters.effective
            L = np.linalg.cholesky(np.array(p.correlation.rows, dtype=float))
            scales = np.array([float(x.annual_log_volatility) for x in p.series])/np.sqrt(12)
            location = np.log1p([float(x.annual_expectation) for x in p.series])/12
            expected = np.expm1(location + (z @ L.T)*scales)
            rates = [[float(o.monthly_rate) for o in m.observations] for m in realization.path.months]
            np.testing.assert_allclose(rates, expected, rtol=1e-12, atol=1e-15)
