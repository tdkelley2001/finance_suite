"""Nominal fitted curves in fractional rates and maturity years."""

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from enum import Enum
from math import ceil, exp, expm1, floor, fsum, isfinite, log1p

from moneylab.domain.values import Revision, currency_code


FITTED_CURVE_EVALUATION = Revision("fitted-nominal-curve-evaluation", "1")


class FixedIncomeError(ValueError):
    """An input or valuation lies outside the fixed-income contract."""


class CurveModel(str, Enum):
    NELSON_SIEGEL = "nelson_siegel"
    SVENSSON = "svensson"


class Evaluation(str, Enum):
    SUPPORTED = "supported"
    BOND_CASH_FLOW = "bond_cash_flow"
    MATHEMATICAL = "mathematical"


class Compounding(str, Enum):
    CONTINUOUS = "continuous"
    ANNUAL = "effective_annual"
    SEMIANNUAL = "nominal_semiannual"


def number(value, label):
    if type(value) not in (Decimal, float, int):
        raise FixedIncomeError(f"{label} must be a finite real number")
    try:
        result = float(value)
    except (OverflowError, ValueError):
        raise FixedIncomeError(f"{label} is outside numerical range") from None
    if not isfinite(result):
        raise FixedIncomeError(f"{label} must be finite")
    return result


def exponential(value, label):
    try:
        result = exp(value)
    except OverflowError:
        raise FixedIncomeError(f"{label} is outside numerical range") from None
    if result <= 0 or not isfinite(result):
        raise FixedIncomeError(f"{label} must be positive and finite")
    return result


def convert_rate(rate, source: Compounding, target: Compounding) -> float:
    """Convert an annualized fractional quotation through continuous compounding."""
    value = number(rate, "rate")
    if not isinstance(source, Compounding) or not isinstance(target, Compounding):
        raise FixedIncomeError("compounding conventions must be explicit")
    periods = {Compounding.ANNUAL: 1, Compounding.SEMIANNUAL: 2}
    if source is not Compounding.CONTINUOUS:
        count = periods[source]
        if value <= -count:
            raise FixedIncomeError("compounded yield requires a positive growth factor")
        continuous = count * log1p(value / count)
    else:
        continuous = value
    if source is target:
        return value
    if target is Compounding.CONTINUOUS:
        return number(continuous, "converted rate")
    count = periods[target]
    # Also reject a conversion whose growth factor underflows or rounds away.
    exponential(continuous / count, "compounding growth factor")
    result = number(count * expm1(continuous / count), "converted rate")
    if result <= -count:
        raise FixedIncomeError("converted yield loses its positive growth factor")
    return result


@dataclass(frozen=True, slots=True)
class FittedParameters:
    """Exact source coefficients as fractional rates, with decay in years."""

    model: CurveModel
    beta0: Decimal
    beta1: Decimal
    beta2: Decimal
    tau1: Decimal
    beta3: Decimal | None = None
    tau2: Decimal | None = None

    def __post_init__(self):
        if not isinstance(self.model, CurveModel):
            raise FixedIncomeError("curve model must be explicit")
        for name in ("beta0", "beta1", "beta2", "tau1", "beta3", "tau2"):
            value = getattr(self, name)
            if value is None and name in {"beta3", "tau2"}:
                continue
            number(value, name)
            if not isinstance(value, Decimal):
                object.__setattr__(self, name, Decimal(str(value)))
        if number(self.tau1, "tau1") <= 0:
            raise FixedIncomeError("tau1 must be positive")
        if self.model is CurveModel.SVENSSON:
            if self.beta3 is None or self.tau2 is None or number(self.tau2, "tau2") <= 0:
                raise FixedIncomeError("Svensson requires beta3 and positive tau2")
        elif self.beta3 not in (None, 0) or self.tau2 not in (None, 0):
            raise FixedIncomeError("Nelson–Siegel requires inactive beta3 and tau2")


def _zero_loadings(x):
    if x == 0:
        return 1., 0.
    slope = -expm1(-x) / x
    # The direct curvature subtraction loses relative precision near the origin.
    curvature = x * (0.5 + x * (-1/3 + x * (1/8 + x * (-1/30 + x/144)))) if x < .001 else slope - exp(-x)
    return slope, curvature


def _forward_loadings(x):
    decay = exp(-x)
    return decay, x * decay if decay else 0.


@dataclass(frozen=True, slots=True)
class DatedCurve:
    as_of: date
    parameters: FittedParameters
    supported_tenors: tuple[int, ...] | None = None
    currency: str = "USD"
    evidence_id: str | None = None
    assembly_methodology: Revision | None = None
    evaluation_methodology: Revision = field(default=FITTED_CURVE_EVALUATION, init=False)

    def __post_init__(self):
        if type(self.as_of) is not date or not isinstance(self.parameters, FittedParameters):
            raise FixedIncomeError("curve requires a calendar date and fitted parameters")
        if self.assembly_methodology is not None and not isinstance(self.assembly_methodology, Revision):
            raise FixedIncomeError("curve assembly methodology requires an explicit revision")
        currency_code(self.currency)
        if self.supported_tenors is not None and (
            type(self.supported_tenors) is not tuple
            or any(type(value) is not int or value <= 0 for value in self.supported_tenors)
            or self.supported_tenors != tuple(sorted(set(self.supported_tenors)))
        ):
            raise FixedIncomeError("support must list unique positive integer tenors in order")

    @classmethod
    def flat(cls, as_of: date, rate, *, currency="USD"):
        return cls(as_of, FittedParameters(CurveModel.NELSON_SIEGEL, rate, Decimal(0), Decimal(0), Decimal(1)),
                   currency=currency)

    def maturity(self, years, mode: Evaluation = Evaluation.SUPPORTED) -> float:
        t = number(years, "maturity")
        if t < 0 or not isinstance(mode, Evaluation):
            raise FixedIncomeError("maturity must be nonnegative and evaluation mode explicit")
        support = self.supported_tenors
        if support is None or mode is Evaluation.MATHEMATICAL:
            return t
        if mode is Evaluation.BOND_CASH_FLOW and 0 <= t < 1 and 1 in support:
            return t
        if not support or t < support[0] or t > support[-1] or floor(t) not in support or ceil(t) not in support:
            raise FixedIncomeError(f"maturity {t:g} years is outside supported curve tenors")
        return t

    def _rate(self, t, loadings):
        p = self.parameters
        slope, hump = loadings(t / float(p.tau1))
        terms = [float(p.beta0), float(p.beta1) * slope, float(p.beta2) * hump]
        if p.model is CurveModel.SVENSSON:
            terms.append(float(p.beta3) * loadings(t / float(p.tau2))[1])
        return finite_sum(terms, "fitted rate")

    def zero_yield(self, years, *, mode: Evaluation = Evaluation.SUPPORTED) -> float:
        return self._rate(self.maturity(years, mode), _zero_loadings)

    def instant_forward(self, years, *, mode: Evaluation = Evaluation.SUPPORTED) -> float:
        return self._rate(self.maturity(years, mode), _forward_loadings)

    def discount_factor(self, years, *, mode: Evaluation = Evaluation.SUPPORTED) -> float:
        t = number(years, "maturity")
        if t == 0 and isinstance(mode, Evaluation):
            return 1.
        return exponential(-self.zero_yield(t, mode=mode) * t, "discount factor")

    def interval_forward(self, start, end, *, mode: Evaluation = Evaluation.SUPPORTED) -> float:
        left, right = number(start, "forward start"), number(end, "forward end")
        if not 0 <= left < right:
            raise FixedIncomeError("forward interval requires 0 <= start < end")
        if left:
            self.maturity(left, mode)
        self.maturity(right, mode)
        p = self.parameters
        span = right - left
        x = left / float(p.tau1)
        decay, hump = _forward_loadings(x)
        a, b = _zero_loadings(span / float(p.tau1))
        terms = [float(p.beta0), float(p.beta1) * decay * a, float(p.beta2) * (hump * a + decay * b)]
        if p.model is CurveModel.SVENSSON:
            decay, hump = _forward_loadings(left / float(p.tau2))
            a, b = _zero_loadings(span / float(p.tau2))
            terms.append(float(p.beta3) * (hump * a + decay * b))
        return finite_sum(terms, "interval forward rate")

    def par_yield(self, times, accruals, *, start=0, mode: Evaluation = Evaluation.SUPPORTED) -> float:
        """Price a par stream starting now or at a forward settlement time."""
        payments = tuple(number(t, "payment time") for t in times)
        weights = tuple(number(a, "coupon accrual") for a in accruals)
        start = number(start, "par settlement time")
        if (not payments or len(payments) != len(weights) or min(weights) <= 0 or start < 0
                or payments[0] <= start or any(a >= b for a, b in zip(payments, payments[1:]))):
            raise FixedIncomeError("par calculation requires ordered payments and matching positive accruals")
        self.maturity(payments[-1], mode)
        # For empirical curves, internal dated flows may use the labeled short-end fit.
        flow_mode = Evaluation.BOND_CASH_FLOW if mode is Evaluation.SUPPORTED else mode
        discounts = tuple(self.discount_factor(t, mode=flow_mode) for t in payments)
        initial = self.discount_factor(start, mode=mode)
        annuity = finite_sum((value * weight for value, weight in zip(discounts, weights)), "coupon annuity")
        if annuity <= 0:
            raise FixedIncomeError("coupon annuity must be positive")
        log_ratio = -self.interval_forward(start, payments[-1], mode=mode) * (payments[-1] - start)
        redemption_gap = -initial * expm1(log_ratio) if log_ratio <= 0 else discounts[-1] * expm1(-log_ratio)
        return number(redemption_gap / annuity, "par rate")


def finite_sum(terms, label):
    try:
        return number(fsum(terms), label)
    except (OverflowError, ValueError) as exc:
        if isinstance(exc, FixedIncomeError):
            raise
        raise FixedIncomeError(f"{label} is outside numerical range") from None
