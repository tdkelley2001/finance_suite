"""Offline rolling research with synthetic profiles. No household data or current-release lookup."""

from pathlib import Path
import sys

from moneylab.replay.batch import Measure, batch
from moneylab.replay.execution import UnknownExpense
from moneylab.replay.outcomes import describe

from .historical_replay import AGG, BALANCED, DEV, EM, US, load, sample


def scenarios():
    spending = dict(value=1000000, spending=4500, fee=".001", advisory=".002")
    return {
        "saving": sample({US: "1"}, 360, income=500),
        "annual": sample(BALANCED, 360, rebalance=True, **spending),
        "drift": sample(BALANCED, 360, **spending),
        "global": sample({US: ".6", DEV: ".3", EM: ".1"}, 360, rebalance=True),
        "aggregate": sample({US: ".6", AGG: ".4"}, 60, rebalance=True, fee=".001", advisory=".002"),
    }


def rolling(root):
    plans = scenarios()
    selections = {}
    for (label, plan), history in zip(plans.items(), load(root, plans.values()), strict=True):
        key = history.manifest.content_id
        if key not in selections:
            selections[key] = history.select(plan.start_on, plan.horizon)
        costs = {k: UnknownExpense.APPLY for k in history.roles if k in (US, DEV, EM)}
        report = batch(plan, history, selections[key], measure=Measure.REAL, unknown_costs=costs)
        yield label, plan, history, report


if __name__ == "__main__":
    for label, plan, history, report in rolling(Path(sys.argv[1])):
        print(label, report.content_id, report.selection.collection_id, report.counts)
        print("conditional real", report.conditional_terminal)
        print("conditional nominal", describe(o.terminal.net_worth for o in report.outcomes if o.terminal))
        print("first shortfall month", report.first_shortfall_month, "deficit", report.first_shortfall_deficit)
        print("representatives", report.representatives)
        if report.representatives:
            report.regenerate(plan, history, report.representatives.nearest_median)
