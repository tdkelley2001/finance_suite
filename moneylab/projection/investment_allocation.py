"""Allocate runtime money by exact proportions or constrained target deviations."""

from collections import defaultdict
from decimal import localcontext
from fractions import Fraction

from moneylab.economics.rates import CALCULATION_CONTEXT

from .accounting import MONEY_QUANTUM, ZERO, ProjectionRangeError, ReconciliationError, money_round


def _money_units(total):
    with localcontext(CALCULATION_CONTEXT):
        if total != money_round(total, field="amount for investment allocation") or total < ZERO:
            raise ProjectionRangeError("investment allocation requires nonnegative money on the projection grid")
        return int(total / MONEY_QUANTUM)


def _round_shares(units, exact):
    shares = {key: divmod(value, 1) for key, value in exact.items()}
    leftover = units - sum(whole for whole, _ in shares.values())
    ranked = sorted((key for key, (_, remainder) in shares.items() if remainder),
                    key=lambda key: (-shares[key][1], key is None, key or ""))
    if not 0 <= leftover <= len(ranked):
        raise ReconciliationError("allocated shares cannot reconcile to the requested monetary units")
    extra = set(ranked[:leftover])
    with localcontext(CALCULATION_CONTEXT):
        return {key: (whole + (key in extra)) * MONEY_QUANTUM for key, (whole, _) in shares.items()}


def apportion_runtime(total, weights):
    """Divide whole monetary units by exact ratios, breaking ties by sleeve ID."""
    units = _money_units(total)
    if not units:
        return dict.fromkeys(weights, ZERO)
    proportions = {key: Fraction(weight) for key, weight in weights.items()}
    denominator = sum(proportions.values())
    if denominator <= 0 or any(weight < 0 for weight in proportions.values()):
        raise ReconciliationError("investment allocation requires positive aggregate weight")
    return _round_shares(units, {key: units * weight / denominator for key, weight in proportions.items()})


def _bounded_shares(units, centers, capacities):
    """Sweep the breakpoints of sum(clip(center - level, 0, capacity))."""
    capacity_total = sum(capacities.values())
    if units == capacity_total:
        return capacities
    if not 0 < units < capacity_total:
        raise ReconciliationError("directed allocation exceeds available capacity")

    changes = defaultdict(int)
    for key, capacity in capacities.items():
        if capacity:
            center = centers[key]
            changes[center] += 1
            changes[center - capacity] -= 1
    levels = sorted(changes, reverse=True)
    previous = levels[0]
    allocated = Fraction(0)
    slope = 0
    for level in levels:
        through_level = allocated + slope * (previous - level)
        if slope and through_level >= units:
            cutoff = previous - (units - allocated) / slope
            return {key: min(capacity, max(0, centers[key] - cutoff)) for key, capacity in capacities.items()}
        allocated, previous = through_level, level
        slope += changes[level]
    raise ReconciliationError("directed allocation did not reach the requested monetary units")


def directed_allocation(total, values, targets, *, withdrawal):
    """Minimize squared closing-dollar deviations, in whole monetary units."""
    units = _money_units(total)
    if not units:
        return dict.fromkeys(values, ZERO)
    current = {key: _money_units(value) for key, value in values.items()}
    weights = {key: Fraction(weight) for key, weight in targets.items()}
    if current.keys() != weights.keys() or sum(weights.values()) != 1 or any(w < 0 for w in weights.values()):
        raise ReconciliationError("directed allocation requires complete target weights")
    final = sum(current.values()) + (-units if withdrawal else units)
    direction = -1 if withdrawal else 1
    centers = {key: direction * (weights[key] * final - value) for key, value in current.items()}
    capacities = current if withdrawal else dict.fromkeys(current, units)
    exact = _bounded_shares(units, centers, capacities)
    # The continuous optimum has a common marginal slope at every free sleeve.
    # Rounding up the largest fractional remainders takes the cheapest next
    # units, and integral capacity bounds cannot receive a leftover unit.
    return _round_shares(units, exact)
