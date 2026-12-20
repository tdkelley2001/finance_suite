"""Run python -m examples.calibration_research [STORE_PARENT LONG_MANIFEST_ID]."""

from datetime import date
from decimal import Decimal as D
from pathlib import Path
import sys

from moneylab._calendar import month_boundary
from moneylab.calibration.alternatives import Edit, Origin, Proposal, calibrated
from moneylab.calibration.estimates import fit
from moneylab.calibration.evidence import open_evidence, synthetic
from moneylab.calibration.holdout import Split
from moneylab.calibration.research import realize, reopen, same_draw_addresses, study
from moneylab.calibration.samples import Interval, Method, Specification
from moneylab.domain.values import Revision
from moneylab.economics.parameters import AnnualExpectation, LogCorrelation
from moneylab.historical.research_catalog import Universe
from moneylab.historical.research_collections import reopen as reopen_collections
from moneylab.historical.series import Period
from moneylab.historical.storage import HistoricalStore
from moneylab.projection.portfolio_execution import project_portfolio

from .historical_replay import BALANCED, INT, START, US, sample


def fixture():
    """Illustrative cycles with distinct periods. No external observations."""
    return synthetic({
        role: {month_boundary(date(2000, 1, 1), i): D(base + (7*i) % width - width//2)/10000
               for i in range(300)}
        for role, base, width in ((US, 70, 1103), (INT, 25, 233), ("inflation", 18, 41))
    })


def historical(root, identity):
    root = Path(root)
    stores = tuple(HistoricalStore(root / name) for name in ("m04d1b1", "m04d1b2a", "m04d1b2b1"))
    panel, = reopen_collections(stores, HistoricalStore(root / "m04d1b3"), (identity,))
    if panel.manifest.definition.universe is not Universe.LONG:
        raise ValueError("expected the reviewed five-role long-history collection")
    evidence, = open_evidence(stores, (panel.manifest.definition,))
    if evidence.reference.evidence_id != identity:
        raise ValueError("collection identity changed")
    return evidence


def alternatives(root):
    """Illustrations only, no probabilities or policy recommendation."""
    geo = AnnualExpectation.GEOMETRIC_GROWTH
    source = Revision("illustrative-fixed-assumptions", "1")

    def scenario(name, reason, *edits, correlation=None):
        return Proposal(root.content_id, Revision(name, "1"), Origin.SCENARIO,
                        source, reason, edits, correlation)

    stock = next(x for x in root.effective.series if x.series.id == US)
    lower = Edit(US, stock.annual_expectation-D(".02"), geo)
    yield scenario("lower-growth", "Illustrate two percentage points less US geometric growth", lower)
    if root.specification.source.collection:
        return
    inflation = Edit("inflation", D(".06"), geo)
    yield scenario("higher-inflation", "Illustrate elevated inflation", inflation)
    yield scenario("elevated-volatility", "Stress equity volatility", Edit(US, annual_log_sd=D(".30")))
    ids = root.effective.correlation.series_ids
    matrix = tuple(tuple(D(1) if a == b else D(0) if "inflation" in (a, b) else D(".85")
                         for b in ids) for a in ids)
    yield scenario("reduced-diversification", "Increase co-movement of the investment sleeves",
                   correlation=LogCorrelation(ids, matrix))
    yield scenario("stagflation", "Combine low growth with high inflation", lower, inflation)
    yield scenario("strong-expansion", "Illustrate stronger geometric growth", Edit(US, D(".13"), geo))


def report(evidence):
    primary = Specification(evidence.reference, Method.HYBRID)
    root = calibrated(evidence, fit(evidence, primary))
    comparison = tuple(Specification(evidence.reference, Method.COMMON, interval) for interval in (
        Interval(), Interval.trailing(10, date(2025, 1, 1)), Interval.trailing(30, date(2025, 1, 1))))
    split = Split(Period(date(2000, 1, 1), date(2020, 1, 1)), Period(date(2020, 1, 1), date(2025, 1, 1)))
    return study(evidence, primary, comparisons=comparison, splits=(split,), proposals=tuple(alternatives(root)))


def execute(parameters):
    # Synthetic plan with zero incremental expenses and advisory fees.
    plan = sample(BALANCED, 60, income=500, rebalance=True)
    record = realize(parameters, START, plan.horizon, seed=173, index=7)
    bound = plan.opening.bind(plan.snapshot, record.path)
    result = project_portfolio(plan.snapshot, bound, path=record.path)
    return record, result


def main(*args):
    evidence = historical(*args) if args else fixture()
    saved = report(evidence)
    reopened = reopen(evidence, saved.to_json(), saved.content_id)
    print("Study", reopened.content_id)
    reference = None
    for parameters in reopened.parameter_sets:
        record, result = execute(parameters)
        if reference is None:
            reference = record
        print(parameters.revision.id, record.path.content_id, result.execution_content_id,
              "same draw addresses", same_draw_addresses(reference, record))


if __name__ == "__main__":
    main(*sys.argv[1:])
