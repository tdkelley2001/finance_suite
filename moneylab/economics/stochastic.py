"""Generate an independently indexed Gaussian log-change economic path."""

from datetime import date
from decimal import Context, Decimal, ROUND_HALF_EVEN, localcontext
from platform import machine, python_version, system

from moneylab._calendar import month_boundary
from moneylab.domain.values import Revision

from .parameters import ConstantSeries, StochasticParameters, _correlation_ldl
from .paths import (
    AnnualRate, EconomicMonth, EconomicObservation, EconomicPath, EconomicPathError, GeneratedPathMetadata,
    GenerationReference, _check_generation_index, _generation_end,
)
from .rates import CALCULATION_CONTEXT, ONE, monthly_effective_rate
from .statistics import monthly_log_parameters


RANDOM_ALGORITHM = Revision("numpy-pcg64-standard-normal", "1")
SEED_DERIVATION = Revision("seedsequence-uint64-index-spawn-key", "1")
_OBSERVATION_QUANTUM = Decimal("1e-60")
_TRANSFORM_CONTEXT = Context(prec=90, rounding=ROUND_HALF_EVEN)
with localcontext(_TRANSFORM_CONTEXT):
    _MIN_LOG = (_OBSERVATION_QUANTUM / 2).ln()
    _MAX_LOG = (Decimal("1e18") + ONE).ln()


class GenerationRangeError(EconomicPathError):
    """A generated observation cannot be recorded within the economic rate envelope."""


def _observation_rate(log_change: Decimal) -> Decimal:
    with localcontext(_TRANSFORM_CONTEXT):
        if not log_change.is_finite() or not _MIN_LOG < log_change < _MAX_LOG:
            raise GenerationRangeError("log change is outside the simple observation range")
        rate = (log_change.exp() - ONE).quantize(_OBSERVATION_QUANTUM)
        if rate <= -1 or rate >= Decimal("1e18") or (not rate and log_change):
            raise GenerationRangeError("simple observation is outside the rate envelope at 60 fractional places")
        return rate


def _loading_rows(correlation, monthly):
    lower, diagonal = _correlation_ldl(correlation.rows)
    with localcontext(CALCULATION_CONTEXT):
        # Exact rational pivots distinguish true singularity from small positive variance.
        roots = {j: (Decimal(value.numerator) / Decimal(value.denominator)).sqrt()
                 for j, value in enumerate(diagonal) if value}
        return tuple(tuple(Decimal(row[j].numerator) / Decimal(row[j].denominator) * root
                           * monthly[key].standard_deviation for j, root in roots.items())
                     for key, row in zip(correlation.series_ids, lower))


def _innovations(numpy, seed, path_index, months, rank):
    if not rank:
        return ((),) * months
    sequence = numpy.random.SeedSequence(seed, spawn_key=(path_index & 0xffffffff, path_index >> 32), pool_size=4)
    random = numpy.random.Generator(numpy.random.PCG64(sequence))
    return random.standard_normal((months, rank), dtype=numpy.float64)


def _draw_rates(active, monthly, loadings, innovations, path_index, start):
    """One transform in CALCULATION_CONTEXT for both recorded and compact paths."""
    draws = tuple(Decimal.from_float(float(draw)) for draw in innovations)
    for key, coefficients in zip(active, loadings):
        change = monthly[key].mean + sum(coefficient * draw for coefficient, draw in zip(coefficients, draws))
        try:
            yield key, _observation_rate(change)
        except EconomicPathError as exc:
            raise GenerationRangeError(f"path {path_index}, {start}, {key}: {exc}") from exc


def generate_economic_path(
    parameters: StochasticParameters, start_on: date, horizon_months: int, *, master_seed: int, path_index: int,
) -> EconomicPath:
    """Realize one path without consuming or changing another path's stream."""
    if not isinstance(parameters, StochasticParameters):
        raise EconomicPathError("generation requires resolved stochastic economic parameters")
    _generation_end(start_on, horizon_months)
    _check_generation_index(master_seed, path_index)
    import numpy

    active = parameters.correlation.series_ids
    monthly = {item.series.id: monthly_log_parameters(item) for item in parameters.series}
    loadings = _loading_rows(parameters.correlation, monthly)
    normals = _innovations(numpy, master_seed, path_index, horizon_months, len(loadings[0]) if loadings else 0)
    deterministic = tuple(
        AnnualRate(item.series.id, item.annual_effective_rate if isinstance(item, ConstantSeries) else item.annual_expectation)
        for item in parameters.series if item.series.id not in active
    )
    metadata = GeneratedPathMetadata(
        methodology=parameters.methodology, parameters=parameters.revision, seed=master_seed,
        path_index=path_index, random_algorithm=RANDOM_ALGORITHM, annual_assumptions=deterministic,
        generation=GenerationReference(
            parameters.content_id, parameters.schema_version, parameters.currency, active, SEED_DERIVATION,
            numpy.__version__, python_version(), system(), machine(), start_on, horizon_months,
        ),
    )
    months = []
    with localcontext(CALCULATION_CONTEXT):
        constants = tuple(EconomicObservation(item.series_id, monthly_effective_rate(item.annual_effective_rate))
                          for item in deterministic)
        for offset, innovations in enumerate(normals):
            start = month_boundary(start_on, offset)
            observations = list(constants)
            rates = _draw_rates(active, monthly, loadings, innovations, path_index, start)
            observations.extend(EconomicObservation(key, rate) for key, rate in rates)
            months.append(EconomicMonth(start, month_boundary(start, 1), observations))
    return EconomicPath(tuple(item.series for item in parameters.series), tuple(months), metadata, schema_version=2)
