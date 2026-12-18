"""The explicit, lossy boundary to the existing stochastic generator."""

from dataclasses import dataclass
from decimal import Decimal, DecimalException, localcontext

from moneylab.domain.values import Revision
from moneylab.economics.parameters import (
    AnnualExpectation, ConstantSeries, GaussianSeries, LogCorrelation,
    ParameterProvenance, ParameterSourceKind, StochasticParameters,
)
from moneylab.economics.paths import EconomicSeries, SeriesKind
from moneylab.historical._records import CanonicalRecord

from .estimates import PRECISION, Result, Rows, fit
from .samples import Method


CONVERSION = Revision("empirical-geometric-half-even-8-correlation-18", "1")


@dataclass(frozen=True, slots=True)
class Difference:
    role: str
    geometric: Decimal
    annual_log_sd: Decimal


@dataclass(frozen=True, slots=True)
class Construction(CanonicalRecord):
    result_id: str
    parameters: StochasticParameters | None
    differences: tuple[Difference, ...]
    correlation_differences: Rows
    failures: tuple[str, ...]
    conversion: Revision = CONVERSION

    def require(self):
        if self.parameters is None or self.failures:
            raise ValueError(", ".join(self.failures) or "unavailable parameters")
        return self.parameters


def construct(result: Result) -> Construction:
    spec = result.sample.specification
    problems = result.failures
    if spec.method is Method.MARGINAL and len(result.selected) > 1:
        problems += ("individual-estimates-only",)
    if problems:
        return Construction(result.content_id, None, (), (), problems)

    kind = (ParameterSourceKind.RESEARCH_CALIBRATION if spec.source.collection
            else ParameterSourceKind.SYNTHETIC_VALIDATION)
    provenance = ParameterProvenance(kind, CONVERSION, Revision("evidence", spec.source.evidence_id),
                                     Revision("calibration", result.content_id))
    changes, series = [], []
    delta = ()
    with localcontext(PRECISION):
        try:
            for e in result.selected:
                growth = e.geometric.quantize(Decimal("1e-8"))
                vol = e.annual_log_sd.quantize(Decimal("1e-8"))
                changes.append(Difference(e.role, growth-e.geometric, vol-e.annual_log_sd))
                identity = EconomicSeries(e.role, SeriesKind.INFLATION if e.role == "inflation"
                                          else SeriesKind.INVESTMENT_RETURN)
                if e.annual_log_sd and not vol:
                    raise ValueError(f"{e.role}/volatility-lost-to-rounding")
                series.append(GaussianSeries(identity, growth, AnnualExpectation.GEOMETRIC_GROWTH, vol)
                              if vol else ConstantSeries(identity, growth))
            matrix = result.dependence.correlation
            rows = tuple(tuple(x.quantize(Decimal("1e-18")) for x in row) for row in matrix.rows)
            delta = tuple(tuple(a-b for a, b in zip(x, y)) for x, y in zip(rows, matrix.rows))
            correlation = LogCorrelation(matrix.roles, rows)
            params = StochasticParameters(Revision("empirical", result.content_id), spec.methodology.currency,
                                          tuple(series), provenance, correlation)
        except (DecimalException, ValueError) as exc:
            return Construction(result.content_id, None, tuple(changes), delta,
                                ("conversion/" + (str(exc) if isinstance(exc, ValueError) else type(exc).__name__),))
    return Construction(result.content_id, params, tuple(changes), delta, ())


def verify(evidence, result, construction):
    """Recompute from a freshly opened source before trusting retained records."""
    if fit(evidence, result.sample.specification) != result or construct(result) != construction:
        raise ValueError("inconsistent empirical calibration or parameter resolution")
