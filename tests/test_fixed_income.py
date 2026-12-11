"""Independent analytical references for nominal fixed-income valuation."""

from dataclasses import replace
from datetime import date, timedelta
from decimal import Context, Decimal as D, localcontext
from math import exp, log, prod
import subprocess
import sys
import unittest

from moneylab.fixed_income.bonds import (
    CouponFrequency, FixedRateBond, InterimCash, construct_par_bond, curve_risk, holding_period_return, price_bond,
)
from moneylab.fixed_income.curves import (
    Compounding, CurveModel, DatedCurve, Evaluation, FittedParameters, FixedIncomeError, convert_rate,
)


DAY = date(2023, 8, 31)
MATURITY = date(2028, 8, 31)


def _nonflat(day=DAY, *, support=None):
    return DatedCurve(day, FittedParameters(CurveModel.SVENSSON, D(".039"), D("-.023"), D(".028"), D("1.8"),
                                            D("-.015"), D("8.1")), support)


def _reference(t, p):
    with localcontext(Context(prec=55)):
        t = D(str(t))
        first = t / p.tau1
        terms = p.beta0 + (p.beta1 + p.beta2) * (1 - (-first).exp()) / first - p.beta2 * (-first).exp()
        if p.model is CurveModel.SVENSSON:
            second = t / p.tau2
            terms += p.beta3 * ((1 - (-second).exp()) / second - (-second).exp())
        return float(terms)


class FittedCurveTests(unittest.TestCase):
    def test_curve_models_against_high_precision_integrated_rates(self):
        svensson = _nonflat()
        ns = replace(svensson, parameters=replace(svensson.parameters, model=CurveModel.NELSON_SIEGEL,
                                                  beta3=None, tau2=None))
        for curve in (ns, svensson):
            for tenor in (.0000000000001, .45, 1, 7, 15, 30):
                with self.subTest(model=curve.parameters.model, tenor=tenor):
                    z = _reference(tenor, curve.parameters)
                    self.assertAlmostEqual(curve.zero_yield(tenor), z, delta=1e-14)
                    self.assertAlmostEqual(curve.discount_factor(tenor), exp(-z * tenor), delta=1e-14)
            self.assertEqual(curve.discount_factor(0), 1)
            self.assertAlmostEqual(curve.zero_yield(0), .016)
            self.assertEqual(curve.instant_forward(0), curve.zero_yield(0))
            with localcontext(Context(prec=4)):
                self.assertEqual(curve.zero_yield(30), _reference(30, curve.parameters))

    def test_forward_rates_match_discount_ratios_and_forward_derivative(self):
        curve = _nonflat()
        for start, end in ((0, 1), (1, 2), (4, 5), (9, 10), (15, 30)):
            expected = log(curve.discount_factor(start) / curve.discount_factor(end)) / (end - start)
            self.assertAlmostEqual(curve.interval_forward(start, end), expected, delta=2e-15)
        for tenor in (.5, 2, 10, 30):
            step = 1e-4
            numeric = (log(curve.discount_factor(tenor - step)) - log(curve.discount_factor(tenor + step))) / (2 * step)
            self.assertAlmostEqual(curve.instant_forward(tenor), numeric, delta=1e-10)
        self.assertAlmostEqual(curve.interval_forward(7, 7 + 1e-12), curve.instant_forward(7), delta=1e-13)
        for start, end in ((1, 1), (2, 1), (-1, 1)):
            with self.assertRaises(FixedIncomeError):
                curve.interval_forward(start, end)

    def test_flat_negative_zero_and_positive_discounting(self):
        for rate in (-.02, 0, .03):
            curve = DatedCurve.flat(DAY, rate)
            self.assertEqual(curve.zero_yield(20), rate)
            self.assertEqual(curve.instant_forward(20), rate)
            self.assertEqual(curve.interval_forward(5, 20), rate)
            self.assertAlmostEqual(curve.discount_factor(20), exp(-rate * 20))
            if rate < 0:
                self.assertGreater(curve.discount_factor(20), curve.discount_factor(1))
            elif rate > 0:
                self.assertLess(curve.discount_factor(20), curve.discount_factor(1))
        for rate in (float("inf"), D("NaN"), True):
            with self.assertRaises(FixedIncomeError):
                DatedCurve.flat(DAY, rate)
        with self.assertRaises(FixedIncomeError):
            DatedCurve.flat(DAY, .1).discount_factor(-1)
        with self.assertRaises(FixedIncomeError):
            DatedCurve.flat(DAY, -500).discount_factor(2)
        with self.assertRaises(FixedIncomeError):
            DatedCurve.flat(DAY, 500).discount_factor(2)
        for p in ((CurveModel.NELSON_SIEGEL, 0, 0, 0, 0), (CurveModel.SVENSSON, 0, 0, 0, 1)):
            with self.assertRaises(FixedIncomeError):
                FittedParameters(*p)

    def test_compounding_and_par_forwards_use_the_right_quotations(self):
        for rate in (-.015, 0, .08, 1e-12):
            for target, periods in ((Compounding.ANNUAL, 1), (Compounding.SEMIANNUAL, 2)):
                quote = convert_rate(rate, Compounding.CONTINUOUS, target)
                self.assertAlmostEqual(quote, periods * (exp(rate / periods) - 1), delta=3e-16)
                self.assertAlmostEqual(convert_rate(quote, target, Compounding.CONTINUOUS), rate, delta=1e-16)
        with self.assertRaises(FixedIncomeError):
            convert_rate(-2, Compounding.SEMIANNUAL, Compounding.CONTINUOUS)
        curve = _nonflat()
        expectation = 2 * (curve.discount_factor(4) - curve.discount_factor(5)) / (
            curve.discount_factor(4.5) + curve.discount_factor(5)
        )
        self.assertAlmostEqual(curve.par_yield((4.5, 5), (.5, .5), start=4), expectation, delta=1e-15)
        self.assertNotAlmostEqual(expectation, curve.interval_forward(4, 5), places=5)

    def test_supported_tenors_are_bracketed_without_clamping_or_filling(self):
        curve = _nonflat(support=(1, 2, 4, 5, 30))
        self.assertAlmostEqual(curve.zero_yield(1.25), _reference(1.25, curve.parameters))
        for bad in (0, .5, 2.5, 3, 29.5, 30.01):
            with self.assertRaisesRegex(FixedIncomeError, "supported curve tenors"):
                curve.zero_yield(bad)
        self.assertTrue(curve.discount_factor(.5, mode=Evaluation.BOND_CASH_FLOW) > 0)
        self.assertTrue(curve.discount_factor(3, mode=Evaluation.MATHEMATICAL) > 0)


class BondTests(unittest.TestCase):
    def test_regular_month_end_schedule_and_principal(self):
        bond = FixedRateBond("USD", 1000, DAY, date(2025, 8, 31), .04)
        self.assertEqual([row.payment_on for row in bond.cash_flows],
                         [date(2024, 2, 29), date(2024, 8, 31), date(2025, 2, 28), date(2025, 8, 31)])
        self.assertEqual([(row.coupon, row.principal) for row in bond.cash_flows], [(20, 0)] * 3 + [(20, 1000)])
        zero = replace(bond, coupon_rate=0)
        self.assertEqual(len(zero.cash_flows), 1)
        self.assertEqual(zero.cash_flows[0].principal, 1000)
        for changes in ({"matures_on": DAY}, {"matures_on": date(2025, 8, 30)}, {"frequency": 12}, {"face_value": -1},
                        {"coupon_rate": -.01}):
            with self.subTest(changes=changes), self.assertRaises(FixedIncomeError):
                replace(bond, **changes)

    def test_discounted_flows_price_at_above_or_below_par(self):
        curve = DatedCurve.flat(DAY, .04)
        coupon_equivalent = 2 * (exp(.04 / 2) - 1)
        for coupon in (0, .02, coupon_equivalent, .06):
            bond = FixedRateBond("USD", 100, DAY, MATURITY, coupon)
            price = price_bond(bond, curve)
            expected = sum((100 * coupon / 2) * exp(-.04 * i / 2) for i in range(1, 11)) + 100 * exp(-.04 * 5)
            self.assertAlmostEqual(price.dirty, expected, delta=1e-12)
            self.assertEqual(price.clean, price.dirty)
        self.assertAlmostEqual(price_bond(replace(bond, coupon_rate=coupon_equivalent), curve).dirty, 100)
        self.assertLess(price_bond(replace(bond, coupon_rate=.02), curve).dirty, 100)
        self.assertGreater(price_bond(replace(bond, coupon_rate=.06), curve).dirty, 100)
        nonflat = _nonflat()
        expected = sum(3 * exp(-_reference(i / 2, nonflat.parameters) * i / 2) for i in range(1, 11))
        expected += 100 * exp(-_reference(5, nonflat.parameters) * 5)
        self.assertAlmostEqual(price_bond(bond, nonflat).dirty, expected)

    def test_coupon_boundary_and_actual_accrual_reconciliation(self):
        bond = FixedRateBond("USD", 100, DAY, date(2024, 8, 31), .06)
        coupon_date = date(2024, 2, 29)
        during = date(2024, 1, 17)
        price = price_bond(bond, DatedCurve.flat(during, .03))
        self.assertAlmostEqual(price.accrued, 3 * ((during - DAY).days / (coupon_date - DAY).days))
        self.assertAlmostEqual(price.clean + price.accrued, price.dirty, delta=1e-13)
        self.assertAlmostEqual(price.dirty, 3 * exp(-.03 * price.remaining_years + .015)
                               + 103 * exp(-.03 * price.remaining_years))
        boundary = price_bond(bond, DatedCurve.flat(coupon_date, .03))
        self.assertEqual(boundary.accrued, 0)
        self.assertAlmostEqual(boundary.dirty, 103 * exp(-.015))
        for day in (bond.matures_on, bond.matures_on + timedelta(days=10)):
            settled = price_bond(bond, DatedCurve.flat(day, .03))
            self.assertEqual((settled.clean, settled.accrued, settled.dirty), (0, 0, 0))

    def test_par_construction_on_varied_curves_and_maturities(self):
        for rate in (0, .034):
            curve = DatedCurve.flat(DAY, rate)
            for horizon in (1, 7, 30):
                result = construct_par_bond(curve, date(DAY.year + horizon, 8, 31), face_value=1000)
                self.assertAlmostEqual(result.opening_price.dirty, 1000, delta=1e-10)
                self.assertAlmostEqual(result.bond.coupon_rate, 2 * (exp(rate / 2) - 1), delta=1e-14)
        curve = _nonflat(support=tuple(range(1, 31)))
        par = construct_par_bond(curve, date(DAY.year + 30, 8, 31))
        self.assertAlmostEqual(par.opening_price.dirty, 100, delta=1e-11)
        self.assertTrue(par.opening_price.used_short_end_fit)
        self.assertEqual(par.opening_price.remaining_years, 30)
        for negative in (-.02, -1e-18):
            curve = DatedCurve.flat(DAY, negative)
            self.assertLess(curve.par_yield((.5, 1), (.5, .5)), 0)
            with self.assertRaisesRegex(FixedIncomeError, "negative theoretical par coupon"):
                construct_par_bond(curve, date(2024, 8, 31))

    def test_curve_risk_and_nonparallel_repricing(self):
        curve = _nonflat()
        zero = FixedRateBond("USD", 100, DAY, MATURITY, 0)
        risk = curve_risk(zero, curve)
        self.assertEqual(risk.fisher_weil_duration, 5)
        self.assertAlmostEqual(risk.parallel_convexity, 25)
        self.assertAlmostEqual(risk.effective_duration, 5, delta=3e-7)
        self.assertAlmostEqual(risk.effective_convexity, 25, delta=1e-6)
        self.assertAlmostEqual(risk.dv01, risk.dirty * (exp(.0005) - exp(-.0005)) / 2)
        coupon = replace(zero, coupon_rate=.04)
        risk_coupon = curve_risk(coupon, curve, shift=.0005)
        self.assertLess(risk_coupon.fisher_weil_duration, 5)
        self.assertLess(risk_coupon.price_up, risk_coupon.dirty)
        self.assertGreater(risk_coupon.price_down, risk_coupon.dirty)
        self.assertAlmostEqual(curve_risk(replace(coupon, face_value=500), curve).dv01,
                               5 * risk_coupon.dv01)
        steep = replace(curve, parameters=replace(curve.parameters, beta2=D(".06")))
        self.assertLess(price_bond(coupon, steep).dirty, risk_coupon.dirty)

    def test_holding_period_exact_elapsed_clock_and_rate_movement(self):
        bond = FixedRateBond("USD", 100, DAY, MATURITY, 0)
        close = date(2023, 10, 16)
        opening = DatedCurve.flat(DAY, .04)
        observed = holding_period_return(bond, opening, DatedCurve.flat(close, .04))
        elapsed = (close - DAY).days / (date(2024, 2, 29) - DAY).days / 2
        self.assertAlmostEqual(observed.total_return, exp(.04 * elapsed) - 1, delta=1e-14)
        self.assertLess(holding_period_return(bond, opening, DatedCurve.flat(close, .06)).total_return, 0)
        self.assertGreater(holding_period_return(bond, opening, DatedCurve.flat(close, .02)).total_return,
                           observed.total_return)
        with self.assertRaises(FixedIncomeError):
            holding_period_return(bond, DatedCurve.flat(MATURITY, .04), DatedCurve.flat(date(2029, 1, 1), .04))
        with self.assertRaises(FixedIncomeError):
            holding_period_return(bond, opening, opening)

    def test_holding_period_cash_reconciles_through_multiple_coupons_and_maturity(self):
        maturity = date(2025, 8, 31)
        par = construct_par_bond(_nonflat(), maturity)
        opening = DatedCurve.flat(date(2024, 2, 29), .03)
        closing = DatedCurve.flat(date(2026, 1, 1), .055)
        result = holding_period_return(par.bond, opening, closing)
        self.assertEqual(result.closing.bond.coupon_rate, par.bond.coupon_rate)
        self.assertAlmostEqual(result.coupon_cash, 3 * par.bond.cash_flows[0].coupon)
        self.assertEqual(result.principal_cash, 100)
        self.assertEqual(result.closing.dirty, 0)
        self.assertEqual(result.interim_cash, InterimCash.ZERO_INTEREST)
        self.assertAlmostEqual(result.total_return, (100 + result.coupon_cash) / result.opening.dirty - 1)
        cutoff = holding_period_return(par.bond, opening, DatedCurve.flat(date(2024, 8, 31), .03))
        self.assertEqual(cutoff.coupon_cash, par.bond.cash_flows[0].coupon)
        self.assertEqual(cutoff.closing.accrued, 0)

    def test_short_end_policy_applies_to_seasoned_payment_not_new_bill_exposure(self):
        curve = _nonflat(support=(1, 2))
        term = date(2024, 8, 31)
        bond = construct_par_bond(curve, term).bond
        closing = _nonflat(date(2024, 3, 1), support=(1, 2))
        value = price_bond(bond, closing)
        self.assertTrue(value.used_short_end_fit)
        self.assertGreater(value.dirty, 0)
        bill = FixedRateBond("USD", 100, DAY, date(2024, 2, 29), 0)
        with self.assertRaisesRegex(FixedIncomeError, "standalone short-term"):
            price_bond(bill, curve)
        self.assertGreater(price_bond(bill, curve, mode=Evaluation.MATHEMATICAL).dirty, 0)

    def test_import_does_not_load_acquisition_or_application_dependencies(self):
        code = """
import sys
from datetime import date
from moneylab.fixed_income.curves import DatedCurve
from moneylab.fixed_income.bonds import construct_par_bond
from moneylab.historical.curve_history import FedCurveHistory
assert construct_par_bond(DatedCurve.flat(date(2020, 1, 1), .04), date(2021, 1, 1)).opening_price.dirty > 0
assert not {'moneylab.historical.fed_nominal', 'moneylab.historical.transport', 'streamlit', 'supabase'} & set(sys.modules)
"""
        result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
