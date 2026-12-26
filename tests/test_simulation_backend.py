from dataclasses import replace
from decimal import Decimal as D, localcontext
from unittest import TestCase
from unittest.mock import patch

from examples.historical_replay import US, sample
from examples.simulation_workloads import workload
from moneylab.domain.profile import AccountKind
from moneylab.economics.parameters import ConstantSeries, LogCorrelation
from moneylab.projection.path_execution import PositionExposure
from moneylab.simulation.backend import Backend, Policy, Runner
from moneylab.simulation.execution import Status, fixed, trial
from moneylab.simulation.outcomes import report
from moneylab.simulation.prepared import Prepared
from moneylab.simulation.specification import Strategy, Supplied


class PreparedTests(TestCase):
    def test_direct_paths_and_draw_sharing(self):
        spec = workload(months=48, strategies=5, points=tuple(range(49)))
        from moneylab.simulation.prepared import _innovations
        with patch("moneylab.simulation.prepared._innovations", wraps=_innovations) as draws:
            with Runner(spec) as r:
                self.assertEqual(r.resolution.actual, Backend.PREPARED)
                actual = r.fixed(4, size=3, reverse=True)
            self.assertEqual(draws.call_count, 4)
        self.assertEqual(actual.to_json(), fixed(spec, 4).to_json())
        i = 2**55+3
        self.assertEqual(Prepared(spec).trial(i), trial(spec, i))

    def test_independent_posting_oracle(self):
        spec = workload(months=36, points=tuple(range(1, 37)))
        c, = spec.cases
        row = Prepared(spec).trial(7)
        path = c.source.path(c.strategy.start, 36, 7)
        with localcontext() as ctx:
            ctx.prec = 60
            balance, price = D(100000), D(1)
            for point, month in zip(row.outcomes[0].trajectory, path.months, strict=True):
                x = {o.series_id: o.monthly_rate for o in month.observations}
                balance += (balance*x[US]).quantize(D("1e-8")) + 500
                price *= 1+x["inflation"]
                self.assertEqual((point.nominal, point.real), (balance, (balance/price).quantize(D("1e-8"))))

    def test_exhaustion_at_posting_quantum(self):
        spec = workload(months=1)
        c, = spec.cases
        p = c.source.parameters
        p = replace(p, series=tuple(ConstantSeries(x.series, D(0)) for x in p.series),
                    correlation=LogCorrelation((), ()))
        funds, step = D("100000000.00000001"), D("1e-8")
        self.assertEqual(float(funds), float(funds+step))
        for delta in (-step, D(0), step):
            plan = sample({US: "1"}, 1, value=funds, spending=funds+delta)
            profile = plan.snapshot.profile
            cash = replace(profile.accounts[0], kind=AccountKind.DEPOSIT, holdings=())
            snapshot = replace(plan.snapshot, profile=replace(profile, accounts=(cash,)))
            strategy = Strategy(snapshot, exposures=(PositionExposure("invested", US),),
                                real_activities=("spending",))
            case = replace(c, source=replace(c.source, parameters=p), strategy=strategy)
            s = replace(spec, cases=(case,))
            row = Prepared(s).trial(0)
            self.assertEqual(row, trial(s, 0))
            result = row.outcomes[0]
            if delta > 0:
                self.assertEqual((result.status, result.completed, result.shortfall), (Status.SHORTFALL, 0, step))
            else:
                self.assertEqual(result.terminal.nominal, -delta)

    def test_full_detail_and_portfolio_policies(self):
        for spec, detail in ((workload(months=1), True), (workload("withdrawal", 360), False),
                             (workload("household", 13), False)):
            with self.assertRaises(ValueError):
                Runner(spec, Policy(Backend.PREPARED, fallback=False), detail=detail)
            with Runner(spec, detail=detail) as r:
                self.assertEqual(r.resolution.actual, Backend.REFERENCE)
                self.assertEqual(r.fixed(1), fixed(spec, 1, detail=detail))
        c, = workload(months=1).cases
        with self.assertRaises(ValueError):
            Prepared(replace(spec, cases=(replace(c, source=Supplied(c.source.path(c.strategy.start, 1, 0))),)))

    def test_worker_scheduling(self):
        spec = workload(months=12, strategies=2, points=(0, 12))
        with Runner(spec, Policy(workers=2)) as r:
            actual = r.fixed(9, size=4, reverse=True)
        expected = fixed(spec, 9)
        self.assertEqual(actual.to_json(), expected.to_json())
        self.assertEqual(report(actual), report(expected))
        with self.assertRaises(ValueError):
            Runner(spec, Policy(workers=1000))
        with self.assertRaises(RuntimeError):
            r.batch(0, 4)
