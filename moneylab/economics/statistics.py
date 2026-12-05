"""Analytical references for single-series lognormal economic changes."""

from dataclasses import dataclass
from decimal import Decimal, DecimalException, localcontext

from .parameters import AnnualExpectation, ConstantSeries, GaussianSeries, SeriesParameters, StochasticParameters
from .paths import MAX_GENERATION_MONTHS, EconomicPathError
from .rates import CALCULATION_CONTEXT, ONE


_YEAR = Decimal(12)
_ZERO = Decimal(0)


@dataclass(frozen=True, slots=True)
class LognormalReference:
    log_mean: Decimal
    log_standard_deviation: Decimal

    @property
    def expected_simple_return(self) -> Decimal:
        with localcontext(CALCULATION_CONTEXT):
            variance = self.log_standard_deviation ** 2
            return (self.log_mean + variance / 2).exp() - ONE

    @property
    def median_simple_return(self) -> Decimal:
        with localcontext(CALCULATION_CONTEXT):
            return self.log_mean.exp() - ONE

    @property
    def simple_return_standard_deviation(self) -> Decimal:
        with localcontext(CALCULATION_CONTEXT):
            variance = self.log_standard_deviation ** 2
            return ((variance.exp() - ONE) * (2 * self.log_mean + variance).exp()).sqrt()

    def quantile(self, standard_normal_quantile: Decimal) -> Decimal:
        """Transform a supplied standard-normal quantile into a simple return."""
        if not isinstance(standard_normal_quantile, Decimal) or not standard_normal_quantile.is_finite():
            raise EconomicPathError("expected a finite Decimal standard-normal quantile")
        try:
            with localcontext(CALCULATION_CONTEXT):
                return (self.log_mean + self.log_standard_deviation * standard_normal_quantile).exp() - ONE
        except DecimalException as exc:
            raise EconomicPathError("theoretical quantile exceeds the numerical range") from exc


@dataclass(frozen=True, slots=True)
class MonthlyLogParameters:
    mean: Decimal
    standard_deviation: Decimal

    def cumulative(self, months: int) -> LognormalReference:
        if type(months) is not int or not 1 <= months <= MAX_GENERATION_MONTHS:
            raise EconomicPathError(f"theoretical horizon must be 1 to {MAX_GENERATION_MONTHS} whole months")
        with localcontext(CALCULATION_CONTEXT):
            return LognormalReference(self.mean * months, self.standard_deviation * Decimal(months).sqrt())


def monthly_log_parameters(series: SeriesParameters) -> MonthlyLogParameters:
    """Convert declared annual inputs to monthly log mean and standard deviation."""
    with localcontext(CALCULATION_CONTEXT):
        if isinstance(series, ConstantSeries):
            return MonthlyLogParameters((ONE + series.annual_effective_rate).ln() / _YEAR, _ZERO)
        if not isinstance(series, GaussianSeries):
            raise EconomicPathError("expected statistical series parameters")
        log_mean = (ONE + series.annual_expectation).ln()
        annual_sigma = series.annual_log_volatility
        if series.expectation_convention is AnnualExpectation.EXPECTED_SIMPLE_RETURN:
            log_mean -= annual_sigma ** 2 / 2
        return MonthlyLogParameters(log_mean / _YEAR, annual_sigma / _YEAR.sqrt())


def monthly_log_covariance(parameters: StochasticParameters) -> tuple[tuple[Decimal, ...], ...]:
    """Return covariance in the canonical positive-volatility correlation order."""
    monthly = {item.series.id: monthly_log_parameters(item) for item in parameters.series}
    sigmas = [monthly[key].standard_deviation for key in parameters.correlation.series_ids]
    with localcontext(CALCULATION_CONTEXT):
        return tuple(tuple(rho * sigmas[i] * sigmas[j] for j, rho in enumerate(row))
                     for i, row in enumerate(parameters.correlation.rows))
