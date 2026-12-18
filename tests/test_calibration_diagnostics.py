from dataclasses import replace
from datetime import date
from decimal import Decimal as D
import unittest

import numpy as np

from moneylab._calendar import month_boundary
from moneylab.calibration.conversion import construct
from moneylab.calibration.diagnostics import Diagnostics, diagnose, sensitivity
from moneylab.calibration.distributions import compare
from moneylab.calibration.estimates import fit
from moneylab.calibration.evidence import synthetic
from moneylab.calibration.holdout import Holdout, Split, expanding, validate
from moneylab.calibration.samples import Interval, Method, Specification
from moneylab.economics.statistics import MonthlyLogParameters
from moneylab.historical.series import Period


def d(n):
    return month_boundary(date(1980, 1, 1), n)


def rates(values):
    return {d(i): D(str(v)) for i, v in enumerate(values)}


def study(columns):
    e = synthetic(columns)
    return diagnose(e, fit(e, Specification(e.reference, Method.COMMON)))


class DistributionTests(unittest.TestCase):
    def test_known_log_moments_and_quantiles(self):
        values = (D("-.5"), D(0), D(0), D(1))
        a = compare(values, MonthlyLogParameters(D(0), D(".1")))
        self.assertEqual(a.log_skew, 0)
        self.assertAlmostEqual(float(a.log_excess), -1)
        self.assertAlmostEqual(float(a.jarque_bera), 1/6)
        self.assertEqual(a.qq[3].observed, 0)
        self.assertEqual(a.qq[3].implied, 0)
        self.assertEqual(a.lower_five_percent_mean, D("-.5"))
        self.assertEqual(a.downside_rms, D(".25"))
        self.assertEqual([x.count for x in a.extremes], [1]*4)
        self.assertAlmostEqual(float(a.qq[-1].implied), np.expm1(.2326347874040841))
        self.assertLess(a.model_lower_five_percent_mean, a.qq[1].implied)

    def test_gaussian_reference_and_heavy_tail(self):
        logs = np.random.default_rng(193).normal(.005, .04, 3000)
        for z in (logs, np.append(logs, [-.8, .7])):
            a = compare(tuple(map(D, map(str, np.expm1(z)))), MonthlyLogParameters(D(".005"), D(".04")))
            y = (z-z.mean())/z.std()
            self.assertAlmostEqual(float(a.log_skew), (y**3).mean())
            self.assertAlmostEqual(float(a.log_excess), (y**4).mean()-3)
            np.testing.assert_allclose(np.array([q.observed for q in a.qq], dtype=float),
                                       np.percentile(np.expm1(z), [1, 5, 25, 50, 75, 95, 99]))
            if len(z) == 3000:
                self.assertLess(abs(a.log_excess), D(".3"))
            else:
                self.assertGreater(a.log_excess, 10)

    def test_empty_and_constant_ties(self):
        model = MonthlyLogParameters(D(0), D(0))
        for n in (0, 1, 40):
            a = compare((D(0),)*n, model)
            self.assertIsNone(a.jarque_bera)
            self.assertIsNone(a.log_skew)
            self.assertEqual(a.extremes[0].count, 0)
            self.assertEqual(a.extremes[0].implied_frequency, 0)
            self.assertEqual(a.lower_five_percent_mean, D(0) if n else None)
            self.assertEqual(a.extremes[0].frequency, D(0) if n else None)

    def test_small_annual_factor_retains_finite_log(self):
        # The evaluation year deliberately lies far outside the training range.
        v = rates([0, .01]*18 + ["-.999999999999"]*12)
        split = Split(Period(d(0), d(36)), Period(d(36), d(48)))
        h = validate(synthetic({"x": v}), Method.COMMON, (split,))
        a = h.folds[0].validation.characteristics[0]
        self.assertTrue(a.annual.log.average.is_finite())
        self.assertGreater(a.compounded[0].observed, -1)
        self.assertAlmostEqual(float(a.annual.log.average), 12*np.log(1e-12))

    def test_total_loss_does_not_mask_invalid_returns(self):
        for invalid in (D("-1.01"), D("NaN"), D("Infinity")):
            with self.assertRaises(ValueError):
                compare((D(-1), invalid), MonthlyLogParameters(D(0), D(".1")))


class ResearchTests(unittest.TestCase):
    def test_calendar_breaks_and_undefined(self):
        v = rates([.01, -.02]*25)
        del v[d(24)]
        a = study({"x": v, "inflation": dict.fromkeys(v, D(0))})
        for t in a.temporal:
            self.assertEqual([len(w.points) for w in t.annualized_volatility], [27, 0, 0])
            self.assertEqual([lag.pairs for lag in t.persistence], [47, 43, 37, 25])
            self.assertEqual(len(t.drawdowns), 2)
        self.assertIsNone(a.temporal[0].persistence[0].log)
        self.assertAlmostEqual(float(a.temporal[1].persistence[0].log), -1)
        self.assertIsNone(a.pairs[0].relationship.observed)
        self.assertIsNone(a.pairs[0].fisher_z_se)
        self.assertEqual(a.pairs[0].rolling[0].points, ())
        self.assertEqual(a.comparison.characteristics[1].complete_years, (1980, 1981, 1983))
        self.assertEqual(a, Diagnostics.from_json(a.to_json()))

    def test_drawdown_recovery_and_reset(self):
        v = rates([-.5, 0, 1, -.1]+[0]*36)
        del v[d(4)]
        a = study({"x": v})
        first, second = a.temporal[0].drawdowns
        self.assertEqual((first.depth, first.longest_underwater, first.still_underwater), (D("-.5"), 2, 1))
        self.assertEqual((second.depth, second.longest_underwater), (0, 0))

    def test_behavior_change_and_conditional_se(self):
        x = np.array([.02, -.02]*36)
        y = np.concatenate([x[:36], -2*x[36:]])
        a = study({"x": rates(x), "y": rates(y)})
        rolling = a.pairs[0].rolling[0].points
        self.assertEqual(len(rolling), 37)
        self.assertAlmostEqual(float(rolling[0].value), 1)
        self.assertAlmostEqual(float(rolling[-1].value), -1)
        self.assertAlmostEqual(float(a.pairs[0].fisher_z_se), 1/np.sqrt(69))
        vol = a.temporal[1].annualized_volatility[-1].points[-1].value
        self.assertAlmostEqual(float(vol), np.log1p(y[-60:]).std(ddof=1)*np.sqrt(12))
        self.assertAlmostEqual(float(a.iid_standard_errors[0].monthly_log_mean),
                               np.log1p(x).std(ddof=1)/np.sqrt(72))

    def test_reject_bad_and_short_fit_and_compare_periods(self):
        e = synthetic({"x": rates([0, .03]*40)})
        s = Specification(e.reference, Method.COMMON)
        short = replace(s, interval=Interval(Period(d(0), d(24))))
        a = sensitivity(e, (s, short))
        self.assertEqual(a, sensitivity(e, (short, s)))
        with self.assertRaises(ValueError):
            diagnose(e, fit(e, short))
        with self.assertRaises(ValueError):
            diagnose(e, replace(fit(e, s), common=()))

    def test_training_only_and_expanding(self):
        v = rates([.03, -.02]*60)
        first = Split(Period(d(0), d(60)), Period(d(60), d(84)))
        splits = expanding(first, 12, 3)
        a = validate(synthetic({"x": v}), Method.COMMON, splits)
        self.assertTrue(a.validation_overlap)
        self.assertEqual(a, Holdout.from_json(a.to_json()))
        self.assertEqual([f.training.sample.common.count for f in a.folds], [60, 72, 84])
        v[d(60)] = D(5)
        b = validate(synthetic({"x": v}), Method.COMMON, splits)
        left, right = a.folds[0], b.folds[0]
        self.assertEqual(left.training.common, right.training.common)
        self.assertEqual(left.construction.require().series, right.construction.require().series)
        x, y = (f.validation.characteristics[0] for f in (left, right))
        self.assertEqual(x.monthly.extremes[-1].threshold, y.monthly.extremes[-1].threshold)
        self.assertGreater(y.monthly.extremes[-1].count, x.monthly.extremes[-1].count)
        self.assertEqual(x.complete_years, (1985, 1986))
        self.assertAlmostEqual(float(x.compounded[0].observed), (1.03*.98)**12-1)
        self.assertNotEqual(a.folds[1].training.common, b.folds[1].training.common)
        with self.assertRaises(ValueError):
            Split(Period(d(0), d(61)), first.validation)

    def test_validation_total_loss_is_local_to_one_fold(self):
        stock = rates([.03, -.01]*48)
        stock[d(77)] = D(-1)
        evidence = synthetic({"stock": stock, "inflation": rates([.002, .001]*48)})
        # Fixed training keeps the middle validation loss out of subsequent fits.
        train = Period(d(0), d(60))
        splits = tuple(Split(train, Period(d(i), d(i+12))) for i in (60, 72, 84))
        clean = validate(evidence, Method.COMMON, (splits[0], splits[2]))
        study = validate(evidence, Method.COMMON, splits)
        first, affected, last = study.folds
        self.assertEqual((first, last), clean.folds)
        for fold in (first, last):
            self.assertFalse(fold.failures)
            self.assertAlmostEqual(float(fold.validation.characteristics[1].compounded[0].observed),
                                   (1.03*.99)**6-1)
        expected = fit(evidence, Specification(evidence.reference, Method.COMMON, Interval(train)))
        self.assertEqual(affected.training, expected)
        self.assertEqual(affected.construction, construct(expected))
        self.assertFalse(affected.construction.failures)
        self.assertEqual(affected.failures, ("validation/stock/incompatible-total-loss/1986-06-01",))
        cpi, equity = affected.validation.characteristics
        self.assertEqual(equity.coverage.dates(), tuple(d(i) for i in range(72, 84)))
        self.assertEqual(equity.monthly.simple.n, 12)
        self.assertEqual(equity.monthly.simple.average, (6*D(".03") - 5*D(".01") - 1)/12)
        self.assertEqual(equity.monthly.lower_five_percent_mean, -1)
        self.assertEqual(equity.annual.simple.average, -1)
        self.assertEqual(equity.compounded[0].observed, -1)
        for dist in (equity.monthly, equity.annual):
            self.assertIsNone(dist.log)
            self.assertIsNone(dist.log_skew)
            self.assertIsNone(dist.log_excess)
            self.assertIsNone(dist.jarque_bera)
        self.assertEqual(cpi.monthly.log.n, 12)
        pair, = affected.validation.relationships
        self.assertEqual(pair.n, 12)
        self.assertIsNone(pair.observed)
        self.assertIsNotNone(pair.implied)
        self.assertEqual(study, Holdout.from_json(study.to_json()))

    def test_hybrid_total_loss_outside_joint_sample_and_in_later_training(self):
        stock = rates([.03, -.01]*42)
        inflation = rates([.002, .001]*42)
        stock[d(65)] = D(-1)
        del inflation[d(65)]
        e = synthetic({"stock": stock, "inflation": inflation})
        split = Split(Period(d(0), d(60)), Period(d(60), d(72)))
        affected, later = validate(e, Method.HYBRID, expanding(split, 12, 2)).folds
        self.assertEqual(affected.failures, ("validation/stock/incompatible-total-loss/1985-06-01",))
        equity = affected.validation.characteristics[1]
        self.assertEqual(equity.monthly.simple.n, 12)
        self.assertIsNone(equity.monthly.log)
        pair, = affected.validation.relationships
        self.assertEqual(pair.n, 11)
        self.assertAlmostEqual(float(pair.observed), 1)
        self.assertIn("stock/total-loss", later.training.failures)
        self.assertIsNone(later.construction.parameters)
        self.assertIsNone(later.validation)

    def test_holdout_gaps_and_failure(self):
        v = rates([.01, -.01]*40)
        del v[d(65)]
        e = synthetic({"x": v, "y": v})
        s = Split(Period(d(0), d(60)), Period(d(60), d(72)))
        h = validate(e, Method.HYBRID, expanding(s, 12, 2))
        self.assertFalse(h.validation_overlap)
        self.assertIsNone(h.folds[1].validation)
        self.assertTrue(h.folds[1].failures)
        a = h.folds[0].validation
        self.assertEqual(a.joint.count, 11)
        self.assertEqual(a.relationships[0].implied, 1)
        self.assertIsNone(a.characteristics[0].annual.simple.average)
        self.assertEqual(len(a.characteristics[0].compounded), 2)
        short = replace(s, training=Period(d(0), d(24)))
        self.assertIsNone(validate(e, Method.COMMON, (short,)).folds[0].validation)
