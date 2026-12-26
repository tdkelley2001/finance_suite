"""Seeded independent repetitions of the public interval and spending rules."""

from collections import Counter
from decimal import Decimal as D

import numpy as np

from moneylab.simulation.precision import Bounds, Metric, Plan, Target, interval


def experiment(reps=1000):
    rng = np.random.default_rng(4501)
    event = Target(Metric.SHORTFALL, D(".05"), relative=D(".34"))
    median = Target(Metric.QUANTILE, D(12), probability=D(".5"))
    plan = Plan((event, median), (100, 300, 800), 100)
    alpha = D(".05")
    tail = Target(Metric.LOWER_TAIL, D(5), probability=D(".1"),
                  support=Bounds(D(0), D(100), "discrete uniform 0 through 100"))
    # Lowest 10.1 of 101 equally weighted atoms.
    tail_truth = D(46)/D("10.1")
    stats, stops = Counter(), Counter()
    paired, independent = [], []

    def covered(ci, truth):
        return ci.lower <= truth <= ci.upper

    for _ in range(reps):
        u, v = rng.random((2, 800))
        y = (u < .35).astype(int).tolist()
        z = rng.integers(0, 101, 800).tolist()
        fixed = interval(event, y, alpha)
        rare = interval(event, (v < .001).astype(int).tolist(), alpha)
        stats["bias_fixed"] += float(fixed.estimate)-.35
        stats["fixed"] += covered(fixed, D(".35"))
        stats["rare"] += covered(rare, D(".001"))
        stats["zero_count"] += rare.estimate == 0
        stats["tail"] += covered(interval(tail, z, alpha), tail_truth)
        for n in plan.looks:
            p = interval(event, y[:n], plan.alpha)
            q = interval(median, z[:n], plan.alpha)
            if p.precise and q.precise or n == plan.maximum:
                stops[n] += 1
                stats["joint_at_stop"] += covered(p, D(".35")) and covered(q, 50)
                stats["precision_met"] += p.precise and q.precise
                stats["bias_stopped"] += float(p.estimate)-.35
                break
        paired.append(np.mean(u < .40)-np.mean(y))
        independent.append(np.mean(v < .40)-np.mean(y))
    print({k: round(v/reps, 6) for k, v in stats.items()}, dict(stops))
    print("paired and independent SD", np.std(paired, ddof=1), np.std(independent, ddof=1))


if __name__ == "__main__":
    experiment()
