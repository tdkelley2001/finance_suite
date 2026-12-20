"""Compact execution for direct positions. Keep settlement and draws authoritative."""

from decimal import Decimal, localcontext
from time import perf_counter

from moneylab._calendar import month_boundary
from moneylab.configuration.models import PositionGrowth
from moneylab.economics.parameters import ConstantSeries
from moneylab.economics.paths import AnnualRate, EconomicObservation, _check_generation_index, constant_path
from moneylab.economics.rates import CALCULATION_CONTEXT, monthly_effective_rate
from moneylab.economics.statistics import monthly_log_parameters
from moneylab.economics.stochastic import _draw_rates, _innovations, _loading_rows
from moneylab.projection.engine import _run_months
from moneylab.projection.path_execution import _condition, _validate_economics
from moneylab.projection.readiness import PATH_METHODOLOGY, prepare

from .execution import Outcome, Status, Timing, Trial, summarize
from .specification import Gaussian


class _Driver:
    def __init__(self, case):
        s = case.strategy
        p = case.source.parameters
        self.seed = case.source.seed
        self.active = p.correlation.series_ids
        self.monthly = {item.series.id: monthly_log_parameters(item) for item in p.series}
        self.loadings = _loading_rows(p.correlation, self.monthly)
        self.rank = len(self.loadings[0]) if self.loadings else 0
        self.dates = tuple(month_boundary(s.start, i) for i in range(s.months))
        self.fixed = {}
        for item in p.series:
            if item.series.id not in self.active:
                annual = item.annual_effective_rate if isinstance(item, ConstantSeries) else item.annual_expectation
                obs = EconomicObservation(item.series.id, monthly_effective_rate(annual))
                if obs.monthly_rate <= -1:
                    raise ValueError("generated growth factors must be positive")
                self.fixed[obs.series_id] = obs.monthly_rate
        # Shape only, never simulated. Exercise the same exposure/calendar checks once.
        series = tuple(item.series for item in p.series)
        self.shape = constant_path(s.start, s.months, series, tuple(AnnualRate(i.id, Decimal(0)) for i in series))

    def observations(self, index):
        import numpy

        normals = _innovations(numpy, self.seed, index, len(self.dates), self.rank)
        # Validate all generated rates even if settlement will stop early.
        return tuple(self.fixed | dict(_draw_rates(self.active, self.monthly, self.loadings, row, index, date))
                     for date, row in zip(self.dates, normals, strict=True))


class _Direct:
    def __init__(self, strategy, shape):
        self.strategy = strategy
        self.ready = prepare(strategy.snapshot, methodology=PATH_METHODOLOGY)
        self.exposures = _validate_economics(strategy.snapshot, self.ready.positions, shape, strategy.exposures)
        self.inflation = shape.inflation_series_id
        self.growth = tuple(PositionGrowth(e.position_id, e.annual_effective_rate)
                            for e in self.exposures if e.annual_effective_rate is not None)
        self.fixed = {e.position_id: monthly_effective_rate(e.annual_effective_rate) for e in self.growth}

    def settle(self, rows):
        conditions = (_condition(row, self.exposures, self.fixed, self.inflation) for row in rows)
        return _run_months(
            self.strategy.snapshot, self.ready, conditions, methodology=PATH_METHODOLOGY,
            has_inflation=self.inflation is not None, annual_inflation=None, position_growth=self.growth,
            real_activities=self.strategy.real_activities,
        )


def supported(spec):
    return all(isinstance(c.source, Gaussian) and c.strategy.opening is None for c in spec.cases)


class Prepared:
    def __init__(self, spec):
        if not supported(spec):
            raise ValueError("requires Gaussian sources with direct positions")
        self.output = spec.output
        self.strategies = []
        drivers = {}
        with localcontext(CALCULATION_CONTEXT):
            for c in spec.cases:
                key = c.source.content_id, c.strategy.start, c.strategy.months
                if key not in drivers:
                    drivers[key] = _Driver(c)
                driver = drivers[key]
                self.strategies.append((c.name, driver, _Direct(c.strategy, driver.shape)))

    def trial(self, index, timing=None):
        _check_generation_index(0, index)
        timing = timing or Timing()
        paths, outcomes = {}, []
        with localcontext(CALCULATION_CONTEXT):
            for name, driver, strategy in self.strategies:
                try:
                    if driver not in paths:
                        start = perf_counter()
                        paths[driver] = driver.observations(index)
                        timing.generation += perf_counter()-start
                    start = perf_counter()
                    projection = strategy.settle(paths[driver])
                    timing.execution += perf_counter()-start
                except (ArithmeticError, ValueError) as exc:
                    outcomes.append(Outcome(name, Status.ERROR, 0, reason=f"{type(exc).__name__}: {exc}"))
                    continue
                start = perf_counter()
                outcomes.append(summarize(name, projection, self.output))
                timing.aggregation += perf_counter()-start
        return Trial(index, tuple(outcomes))
