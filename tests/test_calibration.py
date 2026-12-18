from dataclasses import replace
from datetime import date
from decimal import Decimal as D, localcontext
import unittest

import numpy as np

from moneylab._calendar import month_boundary
from moneylab.calibration.conversion import construct, verify
from moneylab.calibration.estimates import fit
from moneylab.calibration.evidence import PRIVATE, open_evidence, synthetic
from moneylab.calibration.samples import (
    Interval, Method, Specification, Sufficiency, classify, resolve,
)
from moneylab.domain.values import Revision
from moneylab.economics.parameters import ConstantSeries
from moneylab.economics.stochastic import generate_economic_path
from moneylab.historical.research_catalog import CANDIDATES, CollectionDefinition, Selection, Universe
from moneylab.historical.series import Period, SeriesReference
from moneylab.historical.storage import ReleaseReference


def day(i):
    return month_boundary(date(2000, 1, 1), i)


def column(n, offset=0):
    return {day(i): D((i*7) % 19-9) / 100 for i in range(offset, offset+n)}


def run_fit(data, method=Method.HYBRID, interval=Interval()):
    e = synthetic(data)
    return fit(e, Specification(e.reference, method, interval))


class CalibrationTests(unittest.TestCase):
    def test_calendar_masks_and_hybrid(self):
        data = {"stock": column(60), "inflation": column(48, 12)}
        del data["stock"][day(27)]
        res = run_fit(data)
        self.assertEqual(res.sample.common.dates(), tuple(day(i) for i in range(12, 60) if i != 27))
        self.assertEqual(res.sample.marginal[1].excluded[0].reason, "absent")
        self.assertEqual(res.common[0].calendar_years, (2001, 2003, 2004))
        self.assertEqual(res.selected[1].simple.n, 59)
        common = run_fit(data, Method.COMMON)
        self.assertEqual(common.selected[1].simple.n, 47)
        self.assertNotEqual(res.selected[1].log, common.selected[1].log)
        self.assertEqual(res.dependence, common.dependence)
        self.assertEqual(res.dependence.correlation.rank, 1)
        self.assertIsNone(res.dependence.correlation.condition_infinity)
        self.assertEqual(res.dependence.correlation.rows[0][1], 1)
        self.assertEqual(construct(res).require().correlation.rows[1][0], 1)
        self.assertIn("individual-estimates-only", construct(run_fit(data, Method.MARGINAL)).failures)

    def test_trailing_and_custom(self):
        values = column(360)
        for years in (10, 20, 30):
            request = Interval.trailing(years, day(360))
            result = run_fit({"r": values}, interval=request)
            self.assertEqual(result.sample.common.count, 12*years)
            self.assertFalse(result.failures)
        del values[day(333)]
        gap = run_fit({"r": values}, interval=Interval.trailing(10, day(360)))
        self.assertTrue(gap.failures)
        self.assertEqual(gap.sample.common.count, 119)
        self.assertEqual(gap.sample.common.excluded[0].reason, "outside-request")
        self.assertFalse(run_fit({"r": values}, interval=Interval(Period(day(240), day(360)))).failures)
        with self.assertRaises(ValueError):
            Interval.trailing(15, day(360))
        with self.assertRaises(ValueError):
            Interval(Period(day(0), day(36)), 10)

    def test_individual_and_joint_sufficiency(self):
        for count, level in zip((35, 36, 119, 120, 239, 240, 359, 360), (0, 1, 1, 2, 2, 3, 3, 4)):
            self.assertIs(classify(count), tuple(Sufficiency)[level])
        result = run_fit({"a": column(50), "b": column(50, 20)})
        self.assertEqual(result.failures, ("common/insufficient",))
        self.assertEqual(result.dependence.degrees_of_freedom, 29)
        with self.assertRaises(ValueError):
            construct(result).require()
        self.assertIsNone(run_fit({"a": {}}).selected[0].log.sd)
        self.assertIsNone(run_fit({"a": column(1)}).dependence.correlation)
        self.assertTrue(run_fit({str(i): column(36) for i in range(36)}).failures)

    def test_independent_reference(self):
        values = column(60)
        inflation = {day(i): D(i % 9-4)/1000 for i in range(60)}
        res = run_fit({"stock": values, "inflation": inflation})
        x, y = np.array([list(inflation.values()), list(values.values())], dtype=float)
        z = np.log1p(y)
        a = res.marginal[1]
        annual = (1+y.reshape(-1, 12)).prod(axis=1)-1
        np.testing.assert_allclose(np.array([
            a.simple.average, a.simple.sd, a.log.average, a.log.sd, a.annual_log_sd,
            a.geometric, a.expected_simple, a.compounded.average, a.compounded.sd,
        ], dtype=float), [
            y.mean(), y.std(ddof=1), z.mean(), z.std(ddof=1), np.sqrt(12)*z.std(ddof=1),
            np.expm1(12*z.mean()), np.expm1(12*z.mean()+6*z.var(ddof=1)), annual.mean(), annual.std(ddof=1),
        ], atol=1e-15, rtol=1e-13)
        for mat, fn in ((res.dependence.correlation, np.corrcoef), (res.dependence.covariance, np.cov)):
            ref = fn(np.log1p([x, y]))
            np.testing.assert_allclose(np.array(mat.rows, dtype=float), ref, atol=1e-15)
            self.assertAlmostEqual(float(mat.condition_infinity), np.linalg.cond(ref, np.inf))

    def test_loss_and_invalid_values(self):
        values = column(60)
        values[day(0)] = D(-1)
        res = run_fit({"stock": values})
        self.assertEqual(res.marginal[0].total_losses, (day(0),))
        self.assertEqual(res.marginal[0].simple.n, 60)
        self.assertIsNone(res.common[0].log)
        self.assertIn("stock/total-loss", construct(res).failures)
        for bad in [D("NaN"), D("-1.01"), D("Infinity"), D(-1), 0.01]:
            with self.assertRaises(ValueError):
                synthetic({"inflation": {day(0): bad}})
        values[day(0)] = D(1000)
        self.assertGreater(run_fit({"stock": values}).common[0].simple.average, 16)

    def test_constant_and_mismatched_active_set(self):
        x = {day(i): D("0.003") for i in range(60)}
        res = run_fit({"a": x, "b": column(60)})
        p = construct(res).require()
        self.assertEqual(p.correlation.series_ids, ("b",))
        self.assertIsInstance(p.series[0], ConstantSeries)
        self.assertEqual(res.dependence.covariance.rows[0][0], 0)
        self.assertEqual(construct(run_fit({"a": x})).require().correlation.rows, ())
        x[day(0)] = D(0)
        self.assertIn("undefined-joint-correlation", run_fit({"a": x, "b": column(50, 10)}).failures)

    def test_precision_failure_retains_statistics(self):
        tiny = {day(i): D("1e-15")*i for i in range(40)}
        res = run_fit({"x": tiny})
        self.assertGreater(res.selected[0].annual_log_sd, 0)
        self.assertIsNone(construct(res).parameters)
        self.assertIsNone(construct(run_fit({"x": dict.fromkeys(tiny, D("-.999"))})).parameters)
        # Three centered log vectors with exact linear dependence. After rounding,
        # the squares of 1/sqrt(5) and 2/sqrt(5) sum to more than one.
        x = [1, 2, 1, 2]*10
        y = [1, 1, 2, 2]*10
        z = [a*b*b for a, b in zip(x, y)]
        columns = {r: {day(i): D(v-1) for i, v in enumerate(seq)}
                   for r, seq in zip("xyz", (x, y, z))}
        result = run_fit(columns)
        self.assertEqual(result.dependence.correlation.rank, 2)
        self.assertIn("positive semidefinite", str(construct(result).failures))

    def test_reproducibility_and_path(self):
        data = {"inflation": column(60), "a": column(50)}
        e = synthetic(data)
        res = run_fit(data)
        with localcontext() as ctx:
            ctx.prec = 8
            again = run_fit(dict(reversed(tuple(data.items()))))
        self.assertEqual(again.content_id, res.content_id)
        con = construct(res)
        verify(e, res, con)
        for record in (res.sample.specification, res.sample, res, con):
            self.assertEqual(record.content_id, type(record).from_json(record.to_json()).content_id)
        with self.assertRaises(ValueError):
            verify(e, res, replace(con, differences=()))
        with self.assertRaises(ValueError):
            resolve(synthetic({"a": column(49)}), res.sample.specification)
        path = generate_economic_path(con.require(), day(0), 12, master_seed=42, path_index=3)
        self.assertEqual(len(path.months), 12)

    def test_unreviewed_and_fabricated_approval(self):
        with self.assertRaises(PermissionError):
            replace(synthetic({"a": column(36)}).reference, usage=PRIVATE)
        m = CANDIDATES["bls-cpi-inflation-adjusted"]
        member = Selection(m, ReleaseReference(Revision(m.release_id, "1"), "0"*64),
                           SeriesReference(Revision(m.series_id, "1"), "1"*64))
        d = CollectionDefinition(Revision("test", "1"), "unapproved", Universe.REPLAY, (member,))
        with self.assertRaises(PermissionError):
            open_evidence((), (d,))
