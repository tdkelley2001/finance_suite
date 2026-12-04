"""Allocate runtime monetary amounts by exact relative weights."""

from decimal import localcontext
from fractions import Fraction

from moneylab.economics.rates import CALCULATION_CONTEXT

from .accounting import MONEY_QUANTUM, ZERO, ProjectionRangeError, ReconciliationError, money_round


def apportion_runtime(total, weights):
    """Divide whole monetary units by exact ratios, breaking ties by sleeve ID."""
    with localcontext(CALCULATION_CONTEXT):
        if total != money_round(total, field="amount for investment allocation") or total < ZERO:
            raise ProjectionRangeError("investment allocation requires nonnegative money on the projection grid")
        units = int(total / MONEY_QUANTUM)
    if not total:
        return dict.fromkeys(weights, ZERO)
    proportions = {key: Fraction(weight) for key, weight in weights.items()}
    denominator = sum(proportions.values())
    if denominator <= 0 or any(weight < 0 for weight in proportions.values()):
        raise ReconciliationError("investment allocation requires positive aggregate weight")

    shares = {key: divmod(units * weight / denominator, 1) for key, weight in proportions.items()}
    leftover = units - sum(whole for whole, _ in shares.values())
    ranked = sorted(shares, key=lambda key: (-shares[key][1], key is None, key or ""))
    extra = set(ranked[:leftover])
    with localcontext(CALCULATION_CONTEXT):
        return {key: (whole + (key in extra)) * MONEY_QUANTUM for key, (whole, _) in shares.items()}
