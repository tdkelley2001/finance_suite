"""Synthetic fixtures only. The numbers here are not economic recommendations."""

from decimal import Decimal as D

from moneylab.domain.values import Revision
from moneylab.economics.parameters import (
    AnnualExpectation, GaussianSeries, LogCorrelation, ParameterProvenance, ParameterSourceKind,
    StochasticParameters,
)
from moneylab.economics.paths import EconomicSeries, SeriesKind
from moneylab.projection.path_execution import PositionExposure
from moneylab.simulation.specification import Case, Gaussian, Output, Specification, Strategy

from .historical_replay import BALANCED, INT, US, sample


def inputs(case, months, amount=None):
    direct = case == "saving"
    if direct:
        plan = sample({US: "1"}, months, income=500 if amount is None else amount)
    elif case == "withdrawal":
        plan = sample(BALANCED, months, value=500000, spending=2500 if amount is None else amount,
                      rebalance=True, fee=".001", advisory=".002")
    elif case == "household":
        plan = sample(BALANCED, months, household=True, rebalance=True, fee=".001")
    else:
        raise ValueError("unknown benchmark")
    def series(key, growth, volatility):
        kind = SeriesKind.INFLATION if key == "inflation" else SeriesKind.INVESTMENT_RETURN
        return GaussianSeries(EconomicSeries(key, kind), D(growth), AnnualExpectation.GEOMETRIC_GROWTH,
                              D(volatility))

    items = (series(US, ".05", ".18"), series("inflation", ".02", ".015"))
    if not direct:
        items += (series(INT, ".025", ".06"),)
    ids = tuple(item.series.id for item in items)
    corr = LogCorrelation(ids, tuple(tuple(D(1) if a == b else D(".15") for b in ids) for a in ids))
    parameters = StochasticParameters(Revision("synthetic-benchmark", "1"), "USD", items,
                                      ParameterProvenance(ParameterSourceKind.SYNTHETIC_VALIDATION), corr)
    return (plan.snapshot, None if direct else plan.opening,
            (PositionExposure("invested", US),) if direct else (), plan.real_activities, parameters)


def workload(case="saving", months=120, strategies=1, *, seed=42, points=()):
    cases = []
    for j in range(strategies):
        amount = (500 if case == "saving" else 2500)+j*50
        *strategy, parameters = inputs(case, months, amount)
        cases.append(Case(f"{case}-{j}", Strategy(*strategy), Gaussian(parameters, seed)))
    return Specification(tuple(cases), Output(points))
