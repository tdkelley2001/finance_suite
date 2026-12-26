from dataclasses import replace
from decimal import Decimal as D
import unittest
from unittest.mock import patch

import numpy as np

from examples.simulation_workloads import workload
from moneylab.economics.parameters import LogCorrelation
from moneylab.simulation.comparisons import Joint, Mode, compare
from moneylab.simulation.execution import Outcome, Status, fixed
from moneylab.simulation.outcomes import Report, Reporting, distribution, report
from moneylab.simulation.retention import Mode as Storage, Representative, Retention, collect, reconstruct
from moneylab.simulation.specification import Gaussian


class OutcomeTests(unittest.TestCase):
    def test_statistics_and_fractional_tail(self):
        x = [-7, -3, 0, 1, 12]
        stats = distribution(x, Reporting(tail=D(".3")))
        self.assertAlmostEqual(float(stats.lower_tail_mean), -8.5/1.5)
        self.assertEqual(stats.iqr, 4)
        self.assertAlmostEqual(float(stats.sd), np.std(x, ddof=1))
        for p, v in stats.percentiles:
            self.assertAlmostEqual(float(v), np.quantile(x, float(p)))
        self.assertIsNone(distribution([None]).median)
        self.assertIsNone(distribution([0]).sd)

    def test_eligibility_and_observed_goal(self):
        a = fixed(workload(months=12, points=(0, 12)), 4)
        trials = list(a.trials)
        for i, status in enumerate([Status.ERROR, Status.STOPPED, Status.SHORTFALL]):
            trials[i] = replace(trials[i], outcomes=(Outcome("saving-0", status, 0),))
        r = report(replace(a, trials=tuple(trials)), Reporting(goal=D(100000)))
        self.assertEqual(Report.from_json(r.to_json()), r)
        c, = r.strategies
        self.assertEqual((c.errors, c.other_stops, c.completed.eligible, c.completed.events), (1, 1, 3, 1))
        self.assertEqual(c.first_shortfall_month.mean, 1)
        self.assertEqual(c.first_deficit.n, 0)
        self.assertEqual(c.by_month[-1].real.n, 1)
        self.assertEqual(c.terminal_nominal_completed.n, 1)
        self.assertEqual(c.goal.first_observed_month.minimum, 0)

    def test_details_reconstructed_and_checked(self):
        spec = workload(months=6)
        a = collect(spec, 7, Retention(Storage.SUMMARY))
        b = collect(spec, 7, Retention(designated=(4,), rules=tuple(Representative)))
        full = collect(spec, 7, Retention(Storage.FULL))
        self.assertFalse(any(t.details for t in a.trials))
        self.assertEqual(b.trials[4], full.trials[4])
        self.assertEqual(reconstruct(a, 4), full.trials[4])
        self.assertLessEqual(sum(bool(t.details) for t in b.trials), 4)
        with self.assertRaises(ValueError):
            reconstruct(replace(a, environment=replace(a.environment, numpy="other")), 4)
        with self.assertRaises(ValueError):
            reconstruct(replace(a, specification=workload(months=6, seed=4)), 4)

    def test_shared_generation_and_ties(self):
        s = workload(months=3, strategies=3)
        with patch.object(Gaussian, "path", autospec=True, side_effect=Gaussian.path) as path:
            a = fixed(s, 5)
            self.assertEqual(path.call_count, 5)
        for i in (1, 2):
            c = compare(a, i)
            self.assertEqual(c.joint, Joint(5, 0, 0, 0))
            self.assertEqual(c.improvement.rate, 1)
            self.assertEqual(compare(a, i, threshold=D(10000)).ties.rate, 1)

    def test_funding_contrasts(self):
        a = fixed(workload(months=2, strategies=2), 4)
        rows = []
        for k, row in enumerate(a.trials):
            values = tuple(Outcome(o.name, Status.SHORTFALL, j, shortfall=D(2+j)) if k & (2-j) else o
                           for j, o in enumerate(row.outcomes))
            rows.append(replace(row, outcomes=values))
        c = compare(replace(a, trials=tuple(rows)), 1)
        self.assertEqual(c.joint, Joint(1, 1, 1, 1))
        self.assertEqual((c.excluded_wealth, c.first_stop_change.mean, c.deficit_change.mean), (3, 1, 1))

    def test_compatible_and_independent_streams(self):
        spec = workload(months=3, strategies=2)
        a, b = spec.cases
        p = a.source.parameters
        first, other = p.series
        q = replace(p, series=(replace(first, annual_expectation=D(".04")), other))
        def paired(parameters, seed=42):
            alt = replace(b, source=Gaussian(parameters, seed))
            return fixed(replace(spec, cases=(a, alt)), 3)
        self.assertEqual(compare(paired(q), 1).relationship.mode, Mode.SHARED)
        singular = replace(p, correlation=LogCorrelation(p.correlation.series_ids, ((D(1),)*2,)*2))
        with self.assertRaises(ValueError):
            compare(paired(singular), 1)
        independent = paired(singular, seed=100)
        self.assertIsNone(compare(independent, 1).joint)
        with self.assertRaises(ValueError):
            compare(independent, 1, mode=Mode.SHARED)
