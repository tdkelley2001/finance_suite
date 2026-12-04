"""Explicit assumptions for jointly Gaussian monthly log changes."""

from dataclasses import dataclass
from decimal import Decimal
from enum import Enum
from fractions import Fraction
from hashlib import sha256

from moneylab import _codec
from moneylab.domain.values import Revision, currency_code, decimal_value, distinct_ids

from .paths import EconomicPathError, EconomicSeries, SeriesKind
from .rates import validate_annual_effective_rate


GAUSSIAN_LOG_METHOD = Revision("gaussian-monthly-log-economic-path", "1.0.0")
MAX_ACTIVE_SERIES = 64
MAX_ANNUAL_LOG_VOLATILITY = Decimal(10)


class AnnualExpectation(str, Enum):
    GEOMETRIC_GROWTH = "geometric_growth"
    EXPECTED_SIMPLE_RETURN = "expected_simple_return"


class ParameterSourceKind(str, Enum):
    USER_HYPOTHESIS = "user_hypothesis"
    RESEARCH_CALIBRATION = "research_calibration"
    SCENARIO_ALTERNATIVE = "scenario_alternative"
    SYNTHETIC_VALIDATION = "synthetic_validation"


@dataclass(frozen=True, slots=True)
class ParameterProvenance:
    kind: ParameterSourceKind
    source: Revision | None = None
    dataset: Revision | None = None
    calibration: Revision | None = None

    def __post_init__(self):
        if not isinstance(self.kind, ParameterSourceKind):
            raise EconomicPathError("expected a statistical parameter source kind")
        if any(item is not None and not isinstance(item, Revision)
               for item in (self.source, self.dataset, self.calibration)):
            raise EconomicPathError("parameter provenance references must be versioned")


def _validate_series(series, annual, provenance):
    if not isinstance(series, EconomicSeries):
        raise EconomicPathError("expected an existing economic series identity and kind")
    if provenance is not None and not isinstance(provenance, ParameterProvenance):
        raise EconomicPathError("expected statistical parameter provenance")
    try:
        validate_annual_effective_rate(annual)
    except ValueError as exc:
        raise EconomicPathError(f"{series.id}: {exc}") from exc


@dataclass(frozen=True, slots=True)
class ConstantSeries:
    series: EconomicSeries
    annual_effective_rate: Decimal
    provenance: ParameterProvenance | None = None

    def __post_init__(self):
        _validate_series(self.series, self.annual_effective_rate, self.provenance)


@dataclass(frozen=True, slots=True)
class GaussianSeries:
    series: EconomicSeries
    annual_expectation: Decimal
    expectation_convention: AnnualExpectation
    annual_log_volatility: Decimal
    provenance: ParameterProvenance | None = None

    def __post_init__(self):
        _validate_series(self.series, self.annual_expectation, self.provenance)
        if not isinstance(self.expectation_convention, AnnualExpectation):
            raise EconomicPathError("expected an explicit annual expectation convention")
        try:
            decimal_value(self.annual_log_volatility, minimum=0)
            if self.annual_log_volatility > MAX_ANNUAL_LOG_VOLATILITY:
                raise ValueError(f"annual log volatility cannot exceed {MAX_ANNUAL_LOG_VOLATILITY}")
        except ValueError as exc:
            raise EconomicPathError(f"{self.series.id}: {exc}") from exc


SeriesParameters = GaussianSeries | ConstantSeries


def _correlation_ldl(rows):
    """Factor a decimal correlation matrix exactly as unit-lower L, diagonal D."""
    matrix = tuple(tuple(Fraction(value) for value in row) for row in rows)
    size = len(matrix)
    lower = [[Fraction(int(i == j)) for j in range(size)] for i in range(size)]
    diagonal = []
    for j in range(size):
        pivot = matrix[j][j] - sum(lower[j][k] ** 2 * diagonal[k] for k in range(j))
        if pivot < 0:
            raise EconomicPathError("log correlation matrix must be positive semidefinite")
        diagonal.append(pivot)
        for i in range(j + 1, size):
            residue = matrix[i][j] - sum(lower[i][k] * lower[j][k] * diagonal[k] for k in range(j))
            if pivot:
                lower[i][j] = residue / pivot
            elif residue:
                raise EconomicPathError("log correlation matrix must be positive semidefinite at zero pivots")
    return lower, diagonal


@dataclass(frozen=True, slots=True)
class LogCorrelation:
    """A complete correlation matrix for positive-variance log changes."""

    series_ids: tuple[str, ...]
    rows: tuple[tuple[Decimal, ...], ...]

    def __post_init__(self):
        try:
            ids = tuple(self.series_ids) if not isinstance(self.series_ids, str) else self.series_ids
            ordered = distinct_ids(ids)
            rows = tuple(tuple(row) for row in self.rows)
        except (TypeError, ValueError) as exc:
            raise EconomicPathError(str(exc)) from exc
        size = len(ordered)
        if size > MAX_ACTIVE_SERIES:
            raise EconomicPathError(f"log correlation supports at most {MAX_ACTIVE_SERIES} active series")
        if len(rows) != size or any(len(row) != size for row in rows):
            raise EconomicPathError("log correlation dimensions must match the named series")
        for i, row in enumerate(rows):
            for j, value in enumerate(row):
                if (not isinstance(value, Decimal) or not value.is_finite() or not -1 <= value <= 1
                        or value.as_tuple().exponent < -18):
                    raise EconomicPathError("log correlations must be finite Decimals in [-1, 1] with at most 18 fractional places")
                if i == j and value != 1:
                    raise EconomicPathError("log correlation diagonal must equal one")
                if j < i and value != rows[j][i]:
                    raise EconomicPathError("log correlation matrix must be symmetric")
        lookup = {key: index for index, key in enumerate(ids)}
        canonical = tuple(tuple(rows[lookup[i]][lookup[j]] for j in ordered) for i in ordered)
        _correlation_ldl(canonical)
        object.__setattr__(self, "series_ids", ordered)
        object.__setattr__(self, "rows", canonical)


@dataclass(frozen=True, slots=True)
class StochasticParameters:
    revision: Revision
    currency: str
    series: tuple[SeriesParameters, ...]
    provenance: ParameterProvenance
    correlation: LogCorrelation = LogCorrelation((), ())
    methodology: Revision = GAUSSIAN_LOG_METHOD
    schema_version: int = 1

    def __post_init__(self):
        if type(self.schema_version) is not int or self.schema_version != 1:
            raise EconomicPathError("unsupported stochastic parameter schema version")
        if self.methodology != GAUSSIAN_LOG_METHOD:
            raise EconomicPathError("unsupported stochastic parameter methodology")
        if (not isinstance(self.revision, Revision) or not isinstance(self.provenance, ParameterProvenance)
                or not isinstance(self.correlation, LogCorrelation)):
            raise EconomicPathError("stochastic parameters require revision, provenance and log correlation")
        try:
            currency_code(self.currency)
            series = tuple(self.series)
            if any(not isinstance(item, (GaussianSeries, ConstantSeries)) for item in series):
                raise ValueError("expected constant or Gaussian series parameters")
            distinct_ids(item.series.id for item in series)
        except (TypeError, ValueError) as exc:
            raise EconomicPathError(str(exc)) from exc
        series = tuple(sorted(series, key=lambda item: item.series.id))
        if not series:
            raise EconomicPathError("stochastic parameters require at least one economic series")
        if sum(item.series.kind is SeriesKind.INFLATION for item in series) > 1:
            raise EconomicPathError("stochastic parameters support at most one inflation series")
        active = tuple(item.series.id for item in series
                       if isinstance(item, GaussianSeries) and item.annual_log_volatility > 0)
        if self.correlation.series_ids != active:
            raise EconomicPathError("log correlation must cover exactly the positive-volatility series")
        object.__setattr__(self, "series", series)

    def to_json(self) -> str:
        return _codec.dumps(self)

    @classmethod
    def from_json(cls, payload: str) -> "StochasticParameters":
        try:
            return _codec.loads(payload, cls)
        except EconomicPathError:
            raise
        except (TypeError, ValueError) as exc:
            raise EconomicPathError(str(exc)) from exc

    @property
    def content_id(self) -> str:
        return sha256(self.to_json().encode("utf-8")).hexdigest()
