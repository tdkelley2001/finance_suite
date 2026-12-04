"""Evaluate post-activity drift and propose value-neutral sleeve trades."""

from fractions import Fraction

from moneylab.investment.policy import DriftBasis, RebalanceKind, ZeroTargetRule

from .accounting import ZERO
from .investment_allocation import apportion_runtime
from .portfolio_results import AccountRebalance, RebalanceReason, SleeveRebalance


def _exceeds_threshold(values, targets, threshold):
    total = sum(map(Fraction, values.values()))
    if not total:
        return False
    tolerance = Fraction(threshold.fraction)
    for key, value in values.items():
        target = Fraction(targets[key]) * total
        deviation = abs(Fraction(value) - target)
        if threshold.basis is DriftBasis.ABSOLUTE:
            limit = total * tolerance
        elif target:
            limit = target * tolerance
        elif threshold.zero_target is ZeroTargetRule.ANY_POSITIVE:
            limit = 0
        else:
            limit = total * Fraction(threshold.zero_target_fraction)
        if deviation > limit:
            return True
    return False


def _reasons(rule, period, values, targets):
    scheduled = period.start_on.month in rule.calendar_months
    gated = rule.kind is RebalanceKind.THRESHOLD_ON_SCHEDULE
    drifted = rule.threshold is not None and (not gated or scheduled) and _exceeds_threshold(
        values, targets, rule.threshold,
    )
    if gated and not drifted:
        return ()
    return tuple(reason for active, reason in (
        (scheduled, RebalanceReason.CALENDAR), (drifted, RebalanceReason.THRESHOLD),
    ) if active)


def propose_rebalance(account_id, period, policy, values):
    if policy is None or policy.rebalance.kind is RebalanceKind.NONE:
        return None
    targets = {item.sleeve_id: item.weight for item in policy.target.weights}
    reasons = _reasons(policy.rebalance, period, values, targets)
    if not reasons:
        return None
    desired = apportion_runtime(sum(values.values(), start=ZERO), targets)
    sleeves = tuple(
        SleeveRebalance(key, values[key], desired[key], desired[key] - values[key], desired[key])
        for key in sorted(values)
    )
    purchases = sum((item.trade for item in sleeves if item.trade > ZERO), start=ZERO)
    sales = -sum((item.trade for item in sleeves if item.trade < ZERO), start=ZERO)
    return AccountRebalance(account_id, policy.revision, policy.rebalance.kind, reasons, sleeves, purchases, sales)
