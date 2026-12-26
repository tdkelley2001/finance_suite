from dataclasses import replace
from decimal import Decimal as D
from unittest import TestCase

from examples.simulation_workloads import workload
from moneylab.simulation.execution import fixed
from moneylab.simulation.precision import (
    Analysis, Bounds, Metric, Plan, Target, adaptive, assess, interval, profile, radius,
)

A = D(".05")
EVENT = Target(Metric.COMPLETION, D(".5"))
MEDIAN = Target(Metric.QUANTILE, D("1"), probability=D(".5"))
MEAN = Target(Metric.MEAN, D(".1"))
UNIT = Bounds(D(0), D(1), "unit interval by construction")


class PrecisionTests(TestCase):
    def test_one_look_and_sequential_allocations(self):
        for name in ("quick", "standard", "research"):
            plan = profile(name)
            self.assertLessEqual(radius(plan.maximum, plan.alpha), plan.targets[0].absolute)
            self.assertGreater(radius(5000, plan.alpha), D(".02"))
            self.assertEqual(Plan.from_json(plan.to_json()), plan)
        self.assertLess(Plan((EVENT, MEDIAN), (2, 4), 2).alpha, A/2)
        for looks in ((), (0,), (1, 1), (5, 3)):
            with self.assertRaises(ValueError):
                Plan((EVENT,), looks, 1)

    def test_all_none_and_rare(self):
        self.assertIsNone(interval(EVENT, [], A).estimate)
        zero = interval(EVENT, [0]*100, A)
        self.assertAlmostEqual(float(zero.upper), .13581015157, places=8)
        self.assertGreater(zero.upper, 0)
        self.assertLess(interval(EVENT, [1]*100, A).lower, 1)
        self.assertEqual(interval(EVENT, [1]+[0]*99, A).lower, 0)
        with self.assertRaises(ValueError):
            interval(EVENT, [-1], A)

    def test_quantiles_atoms_ranks_and_skew(self):
        self.assertEqual(interval(MEDIAN, [5], A).reason, "insufficient-rank-coverage")
        self.assertTrue(interval(MEDIAN, [1]*100+[10**30], A).precise)
        m = interval(MEDIAN, range(100), A)
        self.assertEqual((m.lower, m.estimate, m.upper), (36, D("49.5"), 63))
        self.assertFalse(m.precise)

    def test_bounded_means_and_tail_integrals(self):
        tail = Target(Metric.LOWER_TAIL, D(".5"), probability=D(".2"), support=UNIT)
        self.assertEqual(interval(tail, [0, 1], A).reason, "insufficient-tail")
        ci = interval(tail, [0]*20+[1]*80, A)
        self.assertEqual((ci.lower, ci.estimate), (0, 0))
        self.assertAlmostEqual(float(ci.upper), .13581015157/.2, places=8)
        with self.assertRaises(ValueError):
            interval(tail, [2], A)
        self.assertFalse(interval(MEAN, [0]*1000, A).precise)
        self.assertTrue(interval(replace(MEAN, support=UNIT), [0]*1000, A).precise)
        self.assertFalse(interval(replace(MEAN, support=UNIT, absolute=D(0), relative=D(".2")),
                                  [0]*1000, A).precise)

    def test_prefixes_and_stop(self):
        plan = Plan((EVENT,), (3, 10, 20), 10)
        spec = workload(months=1)
        a = adaptive(spec, plan, size=4)
        self.assertEqual([h.reason for h in a.history], ["below-minimum", "converged"])
        self.assertEqual(a.sample.trials, fixed(spec, 10).trials)
        self.assertEqual(a, Analysis.from_json(a.to_json()))
        partial = adaptive(spec, plan, budget=8)
        self.assertEqual((partial.reason, len(partial.sample.trials)), ("resource-limit", 8))
        with self.assertRaises(ValueError):
            assess(partial.sample, plan)

    def test_all_primary_metrics_required(self):
        spec = workload(months=1)
        required = Plan((EVENT, MEAN), (12, 24), 12)
        a = adaptive(spec, required)
        self.assertTrue(a.history[0].intervals[0].precise)
        self.assertEqual(a.reason, "unsupported")
        secondary = replace(required, targets=(EVENT, replace(MEAN, primary=False)))
        self.assertEqual(adaptive(spec, secondary).reason, "converged")
        tight = replace(EVENT, absolute=D(".001"))
        self.assertEqual(adaptive(spec, Plan((EVENT, tight), (2, 4), 2)).reason, "maximum")

    def test_paired_targets_and_rejection(self):
        spec = workload(months=1, strategies=2)
        t = Target(Metric.PAIRED_BINARY, D(".9"), case=1)
        plan = Plan((t, replace(MEDIAN, metric=Metric.PAIRED_QUANTILE, case=1)), (25,), 1)
        binary, median = adaptive(spec, plan).history[0].intervals
        self.assertEqual((binary.estimate, binary.eligible, median.eligible), (0, 25, 25))
        self.assertLess(binary.lower, 0)
        self.assertGreater(binary.upper, 0)
        a, b = spec.cases
        with self.assertRaises(ValueError):
            adaptive(replace(spec, cases=(a, replace(b, source=replace(b.source, seed=13)))), plan)
