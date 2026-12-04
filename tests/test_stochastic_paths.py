"""Independent numerical, sampling, and financial references for M04C."""

from dataclasses import FrozenInstanceError, replace
from datetime import date
from decimal import Decimal as D, localcontext
import json
import math
from pathlib import Path
from statistics import NormalDist
import subprocess
import sys
import unittest
from unittest.mock import patch

import numpy as np

from moneylab.configuration.models import AnalysisOverrides, PositionValuationOverride, Scenario
from moneylab.domain.values import Revision
from moneylab.economics import AnnualRate, EconomicPath, EconomicPathError, EconomicSeries, SeriesKind, constant_path
from moneylab.economics.parameters import (
    AnnualExpectation, ConstantSeries, GaussianSeries, LogCorrelation, ParameterProvenance, ParameterSourceKind,
    StochasticParameters,
)
from moneylab.economics.statistics import monthly_log_covariance, monthly_log_parameters
from moneylab.economics.stochastic import GenerationRangeError, _observation_rate, generate_economic_path
from moneylab.investment.policy import RebalanceKind, RebalancePolicy
from moneylab.projection import project_economic_path, project_monthly, project_portfolio

from test_economic_paths import MARKET, PRICES, exposed
from test_investment_domain import BONDS, direct, weights
from test_monthly_projection import FEB, JAN, account, profile, snapshot, value
from test_portfolio_projection import brokerage, inputs, model, path_models, policy, sleeve_values


GEOMETRIC = AnnualExpectation.GEOMETRIC_GROWTH
ARITHMETIC = AnnualExpectation.EXPECTED_SIMPLE_RETURN
SYNTHETIC = ParameterProvenance(ParameterSourceKind.SYNTHETIC_VALIDATION, Revision("test-spec", "1"))
SEED = 20261204
GRID = D(".00000001")


def gaussian(series=MARKET, annual=".07", volatility=".20", convention=GEOMETRIC, *, provenance=None):
    return GaussianSeries(series, D(annual), convention, D(volatility), provenance)


def correlation(ids, *rows):
    return LogCorrelation(ids, tuple(tuple(D(value) for value in row) for row in rows))


def parameters(series, matrix=LogCorrelation((), ()), *, provenance=SYNTHETIC, currency="USD"):
    return StochasticParameters(Revision("fixture", "1"), currency, series, provenance, matrix)


def joint_parameters():
    return parameters([gaussian(), gaussian(BONDS, ".03", ".08"), gaussian(PRICES, ".025", ".05", ARITHMETIC)],
                      correlation((MARKET.id, BONDS.id, PRICES.id),
                                  (1, ".35", "-.30"), (".35", 1, ".20"), ("-.30", ".20", 1)))


def realize(spec, months=3, *, index=0, seed=SEED, start=JAN):
    return generate_economic_path(spec, start, months, master_seed=seed, path_index=index)


def log_changes(path, series_ids):
    index = {item.id: offset for offset, item in enumerate(path.series)}
    return np.array([[math.log1p(float(month.observations[index[key]].monthly_rate)) for key in series_ids]
                     for month in path.months])


class StatisticalParameterTests(unittest.TestCase):
    def test_distinct_expectation_conventions_and_analytical_statistics(self):
        geometric = monthly_log_parameters(gaussian())
        arithmetic = monthly_log_parameters(gaussian(convention=ARITHMETIC))
        mu = math.log1p(.07)
        self.assertAlmostEqual(float(geometric.mean) * 12, mu, places=15)
        self.assertAlmostEqual(float(arithmetic.mean) * 12, mu - .02, places=15)
        for monthly in (geometric, arithmetic):
            self.assertAlmostEqual(float(monthly.standard_deviation), .2 / math.sqrt(12), places=15)
            annual = monthly.cumulative(12)
            self.assertAlmostEqual(float(annual.log_standard_deviation), .20, places=15)
            self.assertEqual(annual.quantile(D(0)), annual.median_simple_return)
        geo, expected = geometric.cumulative(12), arithmetic.cumulative(12)
        self.assertAlmostEqual(float(geo.median_simple_return), .07, places=15)
        self.assertAlmostEqual(float(geo.expected_simple_return), 1.07 * math.exp(.02) - 1, places=15)
        self.assertAlmostEqual(float(expected.expected_simple_return), .07, places=15)
        self.assertAlmostEqual(float(expected.median_simple_return), 1.07 * math.exp(-.02) - 1, places=15)
        self.assertAlmostEqual(float(geo.simple_return_standard_deviation),
                               math.sqrt(math.expm1(.04) * math.exp(2 * mu + .04)), places=15)
        self.assertAlmostEqual(float(geometric.cumulative(1).expected_simple_return),
                               math.expm1((mu + .02) / 12), places=15)
        z = NormalDist().inv_cdf(.9)
        self.assertAlmostEqual(float(geometric.cumulative(48).quantile(D(str(z)))),
                               math.expm1(4 * mu + .4 * z), places=14)
        # Translate each implied annual statistic back to the other convention on its input grid.
        for statistics, convention, value in ((geo, ARITHMETIC, geo.expected_simple_return),
                                              (expected, GEOMETRIC, expected.median_simple_return)):
            converted = monthly_log_parameters(gaussian(annual=value.quantize(GRID), convention=convention))
            self.assertAlmostEqual(float(converted.cumulative(12).log_mean), float(statistics.log_mean), delta=5e-9)

    def test_covariance_orders_series_and_excludes_deterministic_components(self):
        equity = gaussian()
        bonds = gaussian(BONDS, ".02", ".3")
        inflation = gaussian(PRICES, "-.01", "0", ARITHMETIC)
        cash = ConstantSeries(EconomicSeries("cash", SeriesKind.INVESTMENT_RETURN), D(".03"))
        spec = parameters([inflation, equity, cash, bonds], correlation((BONDS.id, MARKET.id), (1, ".4"), (".4", 1)))
        self.assertEqual(spec.correlation.series_ids, (MARKET.id, BONDS.id))
        actual = monthly_log_covariance(spec)
        expected = ((.2**2 / 12, .4 * .3 * .2 / 12), (.4 * .3 * .2 / 12, .3**2 / 12))
        np.testing.assert_allclose(np.asarray(actual, dtype=float), expected, rtol=1e-14, atol=0)
        self.assertEqual(monthly_log_parameters(inflation).standard_deviation, 0)
        self.assertAlmostEqual(float(monthly_log_parameters(cash).mean), math.log1p(.03) / 12, places=15)

    def test_invalid_joint_correlations_coverage_and_series_are_rejected(self):
        for ids, rows, message in (
            (("a", "b"), ((1, ".8"), ("-.8", 1)), "symmetric"),
            (("a", "b"), ((1, ".2"), (".2", ".9")), "diagonal"),
            (("a", "b"), ((1, "NaN"), ("NaN", 1)), "finite"),
            (("a", "b"), ((1, "1.01"), ("1.01", 1)), "finite"),
            (("a", "b"), ((1,), (1,)), "dimensions"),
            (("a", "a"), ((1, 0), (0, 1)), "duplicate"),
            (("a", "b", "c"), ((1, ".9", ".9"), (".9", 1, "-.9"), (".9", "-.9", 1)), "semidefinite"),
            (("a", "b", "c"), ((1, 1, ".5"), (1, 1, ".500000000000000001"), (".5", ".500000000000000001", 1)),
             "semidefinite at zero pivots"),
        ):
            with self.subTest(rows=rows), self.assertRaisesRegex(EconomicPathError, message):
                correlation(ids, *rows)
        with self.assertRaisesRegex(EconomicPathError, "positive-volatility"):
            parameters([gaussian()])
        with self.assertRaisesRegex(EconomicPathError, "positive-volatility"):
            parameters([gaussian(volatility=0)], correlation((MARKET.id,), (1,)))
        with self.assertRaisesRegex(EconomicPathError, "duplicate"):
            parameters([gaussian(volatility=0), ConstantSeries(MARKET, D(0))])
        with self.assertRaisesRegex(EconomicPathError, "at most one inflation"):
            parameters([ConstantSeries(PRICES, D(0)),
                        ConstantSeries(EconomicSeries("prices-two", SeriesKind.INFLATION), D(0))])

    def test_assumption_boundaries_and_provenance_validation(self):
        self.assertTrue(monthly_log_parameters(gaussian(annual="-.99999999", volatility=10)).mean.is_finite())
        for annual, volatility in (("-1", ".2"), ("-1.1", ".2"), ("NaN", ".2"),
                                   (".07", "-.1"), (".07", "10.00000001"), (".07", "Infinity")):
            with self.subTest(annual=annual, volatility=volatility), self.assertRaises(EconomicPathError):
                gaussian(annual=annual, volatility=volatility)
        with self.assertRaisesRegex(EconomicPathError, "expectation convention"):
            gaussian(convention="geometric_growth")
        with self.assertRaisesRegex(EconomicPathError, "versioned"):
            ParameterProvenance(ParameterSourceKind.RESEARCH_CALIBRATION, dataset="data")
        with self.assertRaisesRegex(EconomicPathError, "currency"):
            parameters([gaussian(volatility=0)], currency="usd")

    def test_parameter_json_canonical_order_mutation_isolation_and_content_identity(self):
        dataset = Revision("total-return-series", "fixture-v1")
        research = ParameterProvenance(ParameterSourceKind.RESEARCH_CALIBRATION, dataset=dataset,
                                       calibration=Revision("annual-log-estimator", "1"))
        items = [gaussian(provenance=research), gaussian(BONDS, ".04", ".1")]
        ids = [MARKET.id, BONDS.id]
        rows = [[D(1), D(".75")], [D(".75"), D(1)]]
        spec = parameters(items, LogCorrelation(ids, rows))
        reordered = parameters(reversed(items), LogCorrelation(reversed(ids), reversed([list(reversed(row)) for row in rows])))
        expected = spec.to_json()
        self.assertEqual(expected, reordered.to_json())
        self.assertEqual(spec.content_id, reordered.content_id)
        items.clear()
        ids.clear()
        rows[0][0] = D(0)
        decoded = StochasticParameters.from_json(expected)
        self.assertEqual(spec, decoded)
        self.assertEqual(decoded.to_json(), expected)
        self.assertEqual(decoded.series[0].provenance.dataset, dataset)
        with self.assertRaises(FrozenInstanceError):
            decoded.series[0].annual_expectation = D(0)
        equity, bonds = spec.series
        for alternate in (
            replace(spec, series=(replace(equity, expectation_convention=ARITHMETIC), bonds)),
            replace(spec, series=(replace(equity, annual_expectation=D(".071")), bonds)),
            replace(spec, series=(replace(equity, annual_log_volatility=D(".21")), bonds)),
            replace(spec, provenance=ParameterProvenance(ParameterSourceKind.SCENARIO_ALTERNATIVE)),
            replace(spec, correlation=correlation((BONDS.id, MARKET.id), (1, ".70"), (".70", 1))),
            replace(spec, currency="CAD"),
        ):
            self.assertNotEqual(alternate.content_id, spec.content_id)


class StochasticPathTests(unittest.TestCase):
    def test_zero_volatility_exactly_matches_constant_path_including_deflation(self):
        for annual_inflation in (".02", "0", "-.03"):
            with self.subTest(annual_inflation=annual_inflation):
                spec = parameters([gaussian(annual=".07", volatility=0),
                                   gaussian(BONDS, "-.2", 0, ARITHMETIC),
                                   ConstantSeries(PRICES, D(annual_inflation)),
                                   ConstantSeries(EconomicSeries("cash", SeriesKind.INVESTMENT_RETURN), D(0))])
                with patch("numpy.random.PCG64", side_effect=AssertionError("constant series consumed draws")):
                    result = realize(spec)
                fixed = constant_path(JAN, 3, result.series, result.metadata.annual_assumptions)
                self.assertEqual(result.months, fixed.months)
                self.assertNotEqual(result.content_id, fixed.content_id)
                self.assertEqual(result.metadata.generation.stochastic_series_ids, ())
                self.assertEqual(realize(spec, index=1).months, result.months)
        no_prices = parameters([gaussian(annual="-.99999999", volatility=0)])
        self.assertIsNone(realize(no_prices).inflation_series_id)
        fixed = realize(no_prices, 1)
        month = replace(fixed.months[0], observations=(replace(fixed.months[0].observations[0], monthly_rate=D(0)),))
        with self.assertRaisesRegex(EconomicPathError, "differs from its fixed annual rate"):
            replace(fixed, months=(month,))

    def test_singular_positive_and_negative_relationships_and_nearly_singular_innovations(self):
        series = [gaussian(), gaussian(BONDS, ".02", ".1")]
        for rho in (D(1), D(-1), D(".999999999999999999")):
            spec = parameters(series, correlation((BONDS.id, MARKET.id), (1, rho), (rho, 1)))
            raw = log_changes(realize(spec, 25), (BONDS.id, MARKET.id))
            bond_log = (raw[:, 0] - math.log1p(.02) / 12) / (.1 / math.sqrt(12))
            equity_log = (raw[:, 1] - math.log1p(.07) / 12) / (.2 / math.sqrt(12))
            difference = equity_log - float(rho) * bond_log
            if abs(rho) == 1:
                np.testing.assert_allclose(difference, 0, atol=2e-14, rtol=0)
            else:
                self.assertGreater(float(np.max(np.abs(difference))), 1e-10)
                self.assertLess(float(np.max(np.abs(difference))), 1e-8)

    def test_redundant_third_series_uses_the_exact_rank(self):
        spec = parameters([gaussian(), gaussian(BONDS), gaussian(PRICES)],
                          correlation((MARKET.id, BONDS.id, PRICES.id), (1, ".6", ".8"), (".6", 1, 0), (".8", 0, 1)))
        observed = log_changes(realize(spec, 36), (MARKET.id, BONDS.id, PRICES.id))
        means = observed - math.log1p(.07) / 12
        np.testing.assert_allclose(means[:, 0], .6 * means[:, 1] + .8 * means[:, 2], rtol=0, atol=2e-15)

    def test_constant_additions_do_not_shift_active_streams(self):
        series = gaussian()
        matrix = correlation((MARKET.id,), (1,))
        base = realize(parameters([series], matrix))
        extended = realize(parameters([ConstantSeries(PRICES, D(".023")),
                                      gaussian(BONDS, ".02", 0), series], matrix))
        self.assertEqual(log_changes(base, (MARKET.id,)).tolist(), log_changes(extended, (MARKET.id,)).tolist())
        expected_inflation = (1.023 ** (1 / 12)) - 1
        prices = log_changes(extended, (PRICES.id,))
        np.testing.assert_allclose(np.expm1(prices), expected_inflation, rtol=0, atol=1e-15)

    def test_reproducible_indexed_streams_horizon_extension_and_global_random_isolation(self):
        spec = joint_parameters()
        default_state = np.random.get_state()
        try:
            initial = {index: realize(spec, index=index) for index in (0, 1, 500, 2**32 + 1)}
            np.random.seed(13)
            np.random.standard_normal(100)
            reordered = {index: realize(spec, index=index) for index in (500, 2**32 + 1, 1, 0)}
        finally:
            np.random.set_state(default_state)
        self.assertEqual(initial, reordered)
        self.assertEqual(len({item.months for item in initial.values()}), 4)
        self.assertEqual(realize(spec, 9, index=500).months[:3], initial[500].months)
        self.assertNotEqual(realize(spec, index=500, seed=SEED + 1).months, initial[500].months)
        self.assertEqual(realize(spec, index=2**64 - 1, seed=2**128 - 1).metadata.path_index, 2**64 - 1)
        with localcontext(prec=5):
            self.assertEqual(realize(spec, index=500).content_id, initial[500].content_id)

    def test_generation_reference_canonical_round_trip_and_calendar_subpath(self):
        spec = joint_parameters()
        start = date(2030, 11, 1)
        generated = realize(spec, 4, start=start, seed=17, index=900)
        restored = EconomicPath.from_json(generated.to_json())
        self.assertEqual(restored, generated)
        self.assertEqual(restored.content_id, generated.content_id)
        self.assertEqual(realize(StochasticParameters.from_json(spec.to_json()), 4,
                                 start=start, seed=17, index=900).to_json(), generated.to_json())
        self.assertEqual(generated.schema_version, 2)
        meta = generated.metadata
        self.assertEqual((meta.seed, meta.path_index, meta.parameters), (17, 900, spec.revision))
        reference = meta.generation
        self.assertEqual((reference.parameter_content_id, reference.parameter_schema_version),
                         (spec.content_id, spec.schema_version))
        self.assertEqual(reference.numpy_version, np.__version__)
        self.assertEqual(reference.stochastic_series_ids, spec.correlation.series_ids)
        self.assertEqual((reference.start_on, reference.horizon_months, reference.currency), (start, 4, "USD"))
        self.assertEqual(meta.random_algorithm.id, "numpy-pcg64-standard-normal")
        self.assertEqual(generated.end_before, date(2031, 3, 1))
        self.assertEqual([item.start_on for item in generated.months],
                         [date(2030, 11, 1), date(2030, 12, 1), date(2031, 1, 1), date(2031, 2, 1)])
        view = generated.subpath(date(2030, 12, 1), date(2031, 2, 1))
        self.assertEqual(view.metadata.generation, reference)
        self.assertEqual(view.metadata.parent_content_id, generated.content_id)
        self.assertEqual(EconomicPath.from_json(view.to_json()), view)
        self.assertEqual(view.months, generated.months[1:3])
        with self.assertRaisesRegex(EconomicPathError, "coverage differs"):
            replace(generated, months=generated.months[:1])
        with self.assertRaisesRegex(EconomicPathError, "version"):
            replace(generated, schema_version=1)
        v1 = constant_path(JAN, 1, [MARKET], [AnnualRate(MARKET.id, D(".07"))])
        self.assertNotIn("generation", json.loads(v1.to_json())["metadata"])

    def test_invalid_index_seed_and_calendar_are_rejected(self):
        spec = joint_parameters()
        calls = (
            (JAN, 1, -1, 0, "master seed"), (JAN, 1, 2**128, 0, "master seed"), (JAN, 1, True, 0, "master seed"),
            (JAN, 1, 0, -1, "path index"), (JAN, 1, 0, 2**64, "path index"), (JAN, 1, 0, False, "path index"),
            (JAN, 0, 0, 0, "horizon"), (JAN, 1201, 0, 0, "horizon"), (JAN, 1.5, 0, 0, "horizon"),
            (date(2030, 1, 2), 1, 0, 0, "first-of-month"), (date(9999, 12, 1), 1, 0, 0, "calendar range"),
        )
        for start, months, seed, index, message in calls:
            with self.subTest(start=start, months=months, seed=seed, index=index):
                with self.assertRaisesRegex(EconomicPathError, message):
                    realize(spec, months, index=index, seed=seed, start=start)

    def test_transformation_preserves_small_rates_and_near_zero_growth_factors(self):
        for sign in (1, -1):
            self.assertEqual(_observation_rate(sign * D("1e-45")), sign * D("1e-45"))
        self.assertAlmostEqual(float(_observation_rate(D(40))) / math.expm1(40), 1, places=15)
        with localcontext(prec=90):
            rate = _observation_rate(D(-130))
            self.assertGreater(rate, -1)
            self.assertAlmostEqual(float(1 + rate), math.exp(-130), delta=5e-61)
        for value in (D("1e-70"), D("-1e-70"), D(-150), D(42), D(1000), D("-Infinity"), D("NaN")):
            with self.subTest(value=value), self.assertRaises(GenerationRangeError):
                _observation_rate(value)
        self.assertEqual(_observation_rate(D(0)), 0)

    def test_generation_reports_extreme_draw_without_resampling(self):
        for draw, series in ((1000., MARKET), (-1000., PRICES)):
            spec = parameters([gaussian(series, volatility=10)], correlation((series.id,), (1,)))
            with patch("moneylab.economics.stochastic._innovations", return_value=((0.,), (draw,))) as sample:
                with self.assertRaisesRegex(GenerationRangeError, f"path 73, {FEB}, {series.id}"):
                    realize(spec, 2, index=73)
                sample.assert_called_once()


class SamplingReferenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        spec = joint_parameters()
        order = (MARKET.id, BONDS.id, PRICES.id)
        cls.logs = np.concatenate([log_changes(realize(spec, 1200, index=index), order) for index in range(12)])
        cls.means = np.array([math.log1p(.07), math.log1p(.03), math.log1p(.025) - .05**2 / 2]) / 12
        annual_sigmas = np.array([.20, .08, .05])
        cls.correlation = np.array([[1., .35, -.30], [.35, 1., .20], [-.30, .20, 1.]])
        cls.covariance = cls.correlation * np.outer(annual_sigmas, annual_sigmas) / 12

    def test_monthly_moments_and_inflation_cross_correlations_with_sampling_tolerances(self):
        count = len(self.logs)
        variances = np.diag(self.covariance)
        means = self.logs.mean(axis=0)
        covariance = np.cov(self.logs.T, ddof=1)
        mean_tolerance = 5 * np.sqrt(variances / count)
        # Gaussian sampling variance of each unbiased covariance includes the diagonal case.
        cov_tolerance = 5 * np.sqrt((np.outer(variances, variances) + self.covariance**2) / (count - 1))
        self.assertTrue(np.all(abs(means - self.means) < mean_tolerance), means)
        self.assertTrue(np.all(abs(covariance - self.covariance) < cov_tolerance), covariance)
        correlations = np.corrcoef(self.logs.T)
        i, j = np.triu_indices(3, k=1)
        z_error = abs(np.arctanh(correlations[i, j]) - np.arctanh(self.correlation[i, j]))
        self.assertTrue(np.all(z_error < 5 / math.sqrt(count - 3)), correlations)

    def test_annual_aggregation_matches_theoretical_log_changes(self):
        annual = self.logs.reshape(-1, 12, 3).sum(axis=1)
        n = len(annual)
        mean = self.means * 12
        covariance = self.covariance * 12
        variances = np.diag(covariance)
        errors = abs(np.cov(annual.T, ddof=1) - covariance)
        tolerances = 5 * np.sqrt((np.outer(variances, variances) + covariance**2) / (n - 1))
        self.assertTrue(np.all(abs(annual.mean(axis=0) - mean) < 5 * np.sqrt(variances / n)))
        self.assertTrue(np.all(errors < tolerances))

    def test_two_year_terminal_wealth_matches_lognormal_references(self):
        # Independent nonoverlapping 24-month windows from the first series, with no financial activity.
        equity = self.logs[:, 0].reshape(-1, 24).sum(axis=1)
        ending = 1000 * np.exp(equity)
        n = len(ending)
        mu = 2 * math.log1p(.07)
        sigma = math.sqrt(2) * .2
        mean = 1000 * math.exp(mu + sigma**2 / 2)
        deviation = mean * math.sqrt(math.expm1(sigma**2))
        self.assertAlmostEqual(float(ending.mean()), mean, delta=5 * deviation / math.sqrt(n))
        normal = NormalDist()
        for probability in (.1, .5, .9):
            z = normal.inv_cdf(probability)
            expected = mu + sigma * z
            # Normal log-space quantile standard error via the density at the quantile.
            standard_error = sigma * math.sqrt(probability * (1 - probability) / n) / normal.pdf(z)
            observed = math.log(float(np.quantile(ending, probability)) / 1000)
            self.assertAlmostEqual(observed, expected, delta=5 * standard_error)
            analytical = monthly_log_parameters(gaussian()).cumulative(24).quantile(D(str(z)))
            self.assertAlmostEqual(float(1000 * (1 + analytical)), 1000 * math.exp(expected), places=10)


class GeneratedPathIntegrationTests(unittest.TestCase):
    def test_two_financial_scenarios_share_realized_conditions_and_inflation(self):
        path = realize(joint_parameters())
        profile_data = profile(account("invest", 10000))
        alternative = Scenario(Revision("more-capital", "1"), "More capital", "profile", overrides=AnalysisOverrides(
            position_valuations=[PositionValuationOverride("invest", value(12500))],
        ))
        amounts_expected = [D(10000), D(12500)]
        before = path.to_json()
        for scenario, opening in zip((None, alternative), amounts_expected):
            financial = snapshot(profile_data, rates={}, months=3, scenario=scenario, real=True)
            result = project_economic_path(financial, path, [exposed("invest")])
            self.assertEqual(result.execution.path_content_id, path.content_id)
            self.assertEqual(result.execution.path_schema_version, 2)
            with localcontext(prec=75):
                nominal, index = opening, D(1)
                for economic, financial_month in zip(path.months, result.projection.months):
                    rates = {item.series_id: item.monthly_rate for item in economic.observations}
                    nominal += (nominal * rates[MARKET.id]).quantize(GRID)
                    index *= (1 + rates[PRICES.id])
                    self.assertEqual(financial_month.closing.net_worth, nominal)
                    self.assertEqual(financial_month.closing.real_net_worth, (nominal / index).quantize(GRID))
            self.assertEqual(result.to_json(), project_economic_path(financial, path, [exposed("invest")]).to_json())
        self.assertEqual(path.to_json(), before)

    def test_two_portfolio_policies_consume_one_generated_path(self):
        path = realize(joint_parameters(), 6)
        financial = snapshot(profile(brokerage(600, 400)), rates={}, months=6, real=True)
        target = weights(equity=".6", bond=".4")
        rules = (policy(target=target), policy(target=target,
                 rebalance=RebalancePolicy(RebalanceKind.CALENDAR, tuple(range(1, 13)))))
        original = path.to_json()
        outputs = []
        for rule in rules:
            resolved = inputs(financial, path=path, holdings_model=path_models(), investment_policy=rule)
            before = resolved.to_json()
            result = project_portfolio(financial, resolved, path=path)
            self.assertEqual(result.execution.path_content_id, path.content_id)
            self.assertEqual(result.execution.path_schema_version, 2)
            self.assertEqual(len(result.months), 6)
            self.assertTrue(all(month.reconciliation.net_worth_residual == 0 for month in result.projection.months))
            self.assertTrue(all(month.reconciliation.max_absolute_sleeve_residual == 0 for month in result.months))
            self.assertTrue(all(month.reconciliation.max_absolute_account_residual == 0 for month in result.months))
            self.assertEqual(project_portfolio(financial, resolved, path=path).to_json(), result.to_json())
            self.assertEqual(before, resolved.to_json())
            outputs.append(result)
        self.assertNotEqual(sleeve_values(outputs[0]), sleeve_values(outputs[1]))
        self.assertNotEqual(outputs[0].execution_content_id, outputs[1].execution_content_id)
        self.assertEqual(path.to_json(), original)

    def test_zero_volatility_financial_equivalence_and_generated_currency_check(self):
        spec = parameters([gaussian(volatility=0, convention=ARITHMETIC), ConstantSeries(PRICES, D(".02"))])
        path = realize(spec, 12)
        records = profile(account("invest", 10000))
        deterministic = project_monthly(snapshot(records, months=12, rates={"invest": ".07"}, inflation=".02", real=True))
        financial = snapshot(records, months=12, rates={}, real=True)
        result = project_economic_path(financial, path, [exposed("invest")])
        self.assertEqual(deterministic.months, result.projection.months)
        self.assertAlmostEqual(float(result.projection.months[-1].closing.net_worth), 10700, delta=5e-8)
        foreign_path = realize(replace(spec, currency="CAD"), 12)
        with self.assertRaisesRegex(EconomicPathError, "currency must match"):
            project_economic_path(financial, foreign_path, [exposed("invest")])
        detailed = snapshot(profile(brokerage(600, 400)), rates={}, months=12)
        with self.assertRaisesRegex(EconomicPathError, "currency must match"):
            project_portfolio(detailed, inputs(detailed, path=foreign_path), path=foreign_path)
        with self.assertRaisesRegex(ValueError, "currency must match"):
            inputs(detailed, path=foreign_path, holdings_model=model(equity=direct()))

    def test_framework_independence_and_loading_generated_paths_without_numpy(self):
        root = Path(__file__).resolve().parents[1]
        generation = """
import sys
sys.path.insert(0, "tests")
from test_stochastic_paths import realize, joint_parameters
assert realize(joint_parameters()).horizon_months == 3
assert not any(name.split(".")[0] in {"streamlit", "supabase", "suite"} for name in sys.modules)
"""
        subprocess.run([sys.executable, "-c", generation], cwd=root, check=True)
        execution = """
import sys
sys.path.insert(0, "tests")
from moneylab.economics import EconomicPath
from moneylab.projection import project_economic_path, project_portfolio
from test_economic_paths import exposed
from test_monthly_projection import account, profile, snapshot
from test_portfolio_projection import brokerage, inputs, path_models
path = EconomicPath.from_json(sys.stdin.read())
financial = snapshot(profile(account("invest", 100)), rates={}, months=3)
assert project_economic_path(financial, path, [exposed("invest")]).projection.completed_months == 3
detailed = snapshot(profile(brokerage(60, 40)), rates={}, months=3)
resolved = inputs(detailed, path=path, holdings_model=path_models())
assert project_portfolio(detailed, resolved, path=path).projection.completed_months == 3
assert not any(name.split(".")[0] in {"numpy", "streamlit", "supabase", "suite"} for name in sys.modules)
"""
        subprocess.run([sys.executable, "-S", "-c", execution], cwd=root, check=True, text=True,
                       input=realize(joint_parameters()).to_json())
