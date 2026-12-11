"""Run an offline Treasury reconstruction from a local historical store."""

import argparse
from datetime import date
import json
from pathlib import Path
import sys
from time import perf_counter

from moneylab import _codec
from moneylab.fixed_income.treasury_returns import DEFAULT_STRATEGIES, StrategyKind

from .storage import HistoricalStore
from .treasury_reconstruction import ReconstructionPlan, publish_reconstruction, resolve_release


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True, help="shared local source and output store")
    parser.add_argument("--source-release", required=True, metavar="CONTENT_ID")
    parser.add_argument("--first-month", metavar="YYYY-MM")
    parser.add_argument("--last-month", metavar="YYYY-MM")
    parser.add_argument("--as-of", type=date.fromisoformat, metavar="YYYY-MM-DD")
    parser.add_argument("--max-lag-days", type=int, default=7)
    parser.add_argument("--strategy", action="append", choices=tuple(s.revision.id for s in DEFAULT_STRATEGIES))
    parser.add_argument("--report", type=Path, help="optional JSON execution and coverage report")
    args = parser.parse_args(argv)
    try:
        chosen = tuple(item for item in DEFAULT_STRATEGIES if not args.strategy or item.revision.id in args.strategy)
        components = {year for item in chosen if item.kind is StrategyKind.PORTFOLIO for year in item.maturities}
        chosen = tuple(item for item in DEFAULT_STRATEGIES
                       if item in chosen or (item.kind is StrategyKind.PAR and item.maturities[0] in components))
        plan = ReconstructionPlan(
            chosen, date.fromisoformat(args.first_month + "-01") if args.first_month else None,
            date.fromisoformat(args.last_month + "-01") if args.last_month else None, args.as_of, args.max_lag_days,
        )
        started = perf_counter()
        store = HistoricalStore(args.root)
        source = resolve_release(store, args.source_release)
        release, evidence = publish_reconstruction(store, source, plan)
        elapsed = perf_counter() - started
        report = {
            "release": json.loads(_codec.dumps(release)),
            "source": json.loads(_codec.dumps(source)),
            "calendar": evidence.calendar.content_id,
            "evidence": evidence.content_id,
            "boundaries": len(evidence.calendar.boundaries),
            "elapsed_seconds": round(elapsed, 3),
            "evidence_bytes": len(evidence.to_json().encode("utf-8")),
            "series": [{**json.loads(_codec.dumps(item.coverage)), "reference": json.loads(_codec.dumps(item.reference)),
                        "strategy": json.loads(_codec.dumps(item.strategy))} for item in evidence.strategies],
        }
        if args.report:
            args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        for item in evidence.strategies:
            summary = item.coverage
            print(f"{item.reference.revision.id} {summary.usable}/{summary.attempted} "
                  f"{summary.first_usable or '-'} to {summary.last_usable or '-'} {item.reference.content_id}")
        print(f"Release {release.content_id} ({evidence.content_id}) in {elapsed:.2f} s")
        return 0
    except (ValueError, OSError) as exc:
        print(f"Treasury reconstruction failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
