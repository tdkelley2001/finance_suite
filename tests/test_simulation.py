from dataclasses import replace
from decimal import Decimal as D, localcontext
import unittest

from examples.simulation_workloads import workload
from moneylab.economics.paths import EconomicPath
from moneylab.simulation.execution import Sample, Status, batches, fixed, trial
from moneylab.simulation.specification import Output, Specification, Supplied


class IndexedExecutionTests(unittest.TestCase):
    def test_fixed_identity_and_partial_batches(self):
        spec = workload(months=12, points=(12, 0, 3))
        a = fixed(spec, 7, size=3)
        self.assertEqual(a.to_json(), fixed(spec, 7, size=2, reverse=True).to_json())
        self.assertEqual(a, Sample.from_json(a.to_json()))
        self.assertEqual([t.index for t in a.trials], list(range(7)))
        self.assertFalse(replace(a, trials=next(batches(spec, 7, size=4))).complete)
        with self.assertRaises(ValueError):
            replace(a, trials=a.trials[:1]*2)
        self.assertNotEqual(a.content_id, fixed(workload(months=12, seed=43), 7).content_id)

    def test_monthly_oracle_and_supplied_path(self):
        spec = workload(months=24, points=tuple(range(25)))
        t = trial(spec, 17, detail=True)
        path = EconomicPath.from_json(t.details[0].path_json)
        self.assertEqual(path.metadata.path_index, 17)
        with localcontext() as ctx:
            ctx.prec = 60
            value, index, quantum = D(100000), D(1), D("1e-8")
            points = t.outcomes[0].trajectory
            self.assertEqual(points[0].nominal, value)
            for step, point in zip(path.months, points[1:], strict=True):
                rates = {o.series_id: o.monthly_rate for o in step.observations}
                value += (value*rates["us-equity-broad"]).quantize(quantum) + 500
                index *= 1+rates["inflation"]
                self.assertEqual((point.nominal, point.real), (value, (value/index).quantize(quantum)))
        supplied = replace(spec, cases=(replace(spec.cases[0], source=Supplied(path)),))
        self.assertEqual(trial(supplied, 0).outcomes, t.outcomes)

    def test_funding_and_configuration_errors_are_distinct(self):
        spec = workload("withdrawal", 360)
        stopped = trial(spec, 0).outcomes[0]
        self.assertEqual(stopped.status, Status.SHORTFALL)
        self.assertLess(stopped.completed, 360)
        self.assertIsNone(stopped.terminal)
        case, = workload(months=1).cases
        bad = replace(case, strategy=replace(case.strategy, exposures=()))
        error = fixed(Specification((bad,)), 1)
        self.assertEqual(error.errors, 1)
        self.assertEqual(error.trials[0].outcomes[0].status, Status.ERROR)

    def test_bounds_and_identity(self):
        spec = workload("household", 12)
        self.assertEqual(Specification.from_json(spec.to_json()), spec)
        self.assertEqual(fixed(spec, 1).errors, 0)
        for invalid in (0, -1, True, 1.5, 2**64+1):
            with self.assertRaises(ValueError):
                fixed(spec, invalid)
        with self.assertRaises(ValueError):
            trial(spec, -1)
        with self.assertRaises(ValueError):
            replace(spec, output=Output((13,)))
        with self.assertRaises(ValueError):
            replace(spec, cases=spec.cases*2)
        with self.assertRaises(ValueError):
            replace(spec.cases[0].source, seed=-1)
