"""Contracts and arithmetic for rolling hypothetical nominal Treasury exposures."""

from dataclasses import dataclass
from decimal import Context, Decimal, ROUND_HALF_EVEN, localcontext
from enum import Enum

from moneylab.domain.values import Revision

from .bonds import FixedRateBond, anchored_payment_date, construct_par_bond
from .curves import DatedCurve, FixedIncomeError, number


ZERO_ROLL = Revision("rolling-treasury-zero-coupon", "1")
PAR_ROLL = Revision("rolling-treasury-par-coupon", "1")
PORTFOLIO_ROLL = Revision("rolling-treasury-equal-market-value", "1")
RETURN_PRECISION = Revision("treasury-fraction-half-even-18-places", "1")
_SCALE = Decimal("0.000000000000000001")
_PRECISION = Context(prec=60, rounding=ROUND_HALF_EVEN)


class StrategyKind(str, Enum):
    ZERO = "zero_coupon"
    PAR = "par_coupon"
    PORTFOLIO = "portfolio"


@dataclass(frozen=True, slots=True)
class TreasuryStrategy:
    revision: Revision
    kind: StrategyKind
    maturities: tuple[int, ...]
    currency: str = "USD"

    def __post_init__(self):
        if (not isinstance(self.revision, Revision) or not isinstance(self.kind, StrategyKind)
                or self.currency != "USD"):
            raise FixedIncomeError("Treasury strategies require a revision, strategy kind and nominal USD")
        years = self.maturities
        if (not isinstance(years, tuple) or not years or any(type(y) is not int or not 1 <= y <= 30 for y in years)
                or years != tuple(sorted(set(years))) or (len(years) > 1) != (self.kind is StrategyKind.PORTFOLIO)):
            raise FixedIncomeError("strategy requires ascending distinct annual tenors from 1 through 30")

    @property
    def methodology(self) -> Revision:
        return {StrategyKind.ZERO: ZERO_ROLL, StrategyKind.PAR: PAR_ROLL, StrategyKind.PORTFOLIO: PORTFOLIO_ROLL}[self.kind]


TARGET_YEARS = (1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 15, 20, 25, 30)
DEFAULT_STRATEGIES = (
    *(TreasuryStrategy(Revision(f"treasury-{label}-{years}y", "1"), kind, (years,))
      for kind, label in ((StrategyKind.ZERO, "zero"), (StrategyKind.PAR, "par")) for years in TARGET_YEARS),
    *(TreasuryStrategy(Revision(f"treasury-portfolio-{label}", "1"), StrategyKind.PORTFOLIO, years)
      for label, years in (
          ("short", (1, 2, 3)),
          ("intermediate", (3, 4, 5, 6, 7, 8, 9, 10)),
          ("extended-intermediate", (3, 4, 5, 6, 7)),
          ("long", (10, 15, 20, 25, 30)),
      )),
)


def open_bond(strategy: TreasuryStrategy, curve: DatedCurve) -> FixedRateBond:
    """Construct one regular semiannual contract on the selected curve's date."""
    if strategy.kind is StrategyKind.PORTFOLIO or curve.currency != strategy.currency:
        raise FixedIncomeError("opening a Treasury bond requires one maturity and a matching currency")
    years, = strategy.maturities
    curve.maturity(years)
    maturity = anchored_payment_date(curve.as_of, years * 12)
    if strategy.kind is StrategyKind.ZERO:
        return FixedRateBond(strategy.currency, 100., curve.as_of, maturity, 0.)
    par = construct_par_bond(curve, maturity)
    if abs(par.opening_price.dirty - par.bond.face_value) > 1e-12:
        raise FixedIncomeError("opening par price does not reconcile to face value")
    return par.bond


def canonical_return(value: float | Decimal) -> Decimal:
    """Round the shortest round-trip binary64 decimal or exact decimal arithmetic once."""
    if isinstance(value, Decimal):
        amount = value
    else:
        amount = Decimal(str(number(value, "gross total return")))
    if not amount.is_finite() or amount < -1 or (amount and amount.adjusted() >= 24):
        raise FixedIncomeError("gross return must be finite, at least -100%, and within the canonical range")
    with localcontext(_PRECISION):
        rounded = amount.quantize(_SCALE)
    if rounded and rounded.adjusted() >= 24:
        raise FixedIncomeError("rounded gross return exceeds the canonical range")
    return rounded if rounded else Decimal(0)


def equal_weight_return(values: tuple[Decimal, ...]) -> Decimal:
    """Allocate exactly 1/n of the opening market value to each available component."""
    if not values or any(not isinstance(value, Decimal) or not value.is_finite() or value < -1 for value in values):
        raise FixedIncomeError("portfolio requires valid returns for all fixed constituents")
    with localcontext(_PRECISION):
        return canonical_return(sum(values) / len(values))
