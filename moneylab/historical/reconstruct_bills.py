"""Publish and optionally compare Treasury bill research histories using local releases."""

import argparse
from datetime import date
import json
from pathlib import Path
import sys
from time import perf_counter

from moneylab import _codec

from .bill_reconstruction import DEFAULT_STRATEGIES, BillPlan, Reinvestment, publish_bill_reconstruction
from .bill_research import compare_bill_returns
from .storage import HistoricalStore
from .treasury_reconstruction import resolve_release


def _month_arg(value):
    try:
        return date.fromisoformat(value + "-01")
    except ValueError as exc:
        raise argparse.ArgumentTypeError("expected YYYY-MM") from exc


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True, help="shared local source and reconstruction store")
    parser.add_argument("--source-release", required=True, metavar="CONTENT_ID")
    parser.add_argument("--first-month", type=_month_arg, metavar="YYYY-MM")
    parser.add_argument("--last-month", type=_month_arg, metavar="YYYY-MM")
    parser.add_argument("--as-of", type=date.fromisoformat, metavar="YYYY-MM-DD")
    parser.add_argument("--max-lag-days", type=int, default=7)
    parser.add_argument("--reinvestment", type=Reinvestment, choices=tuple(Reinvestment),
                        default=Reinvestment.ALLOW_SAME_DAY, metavar="{allow_same_day,next_quotation_day}")
    parser.add_argument("--strategy", action="append", choices=tuple(item.revision.id for item in DEFAULT_STRATEGIES))
    parser.add_argument("--report", type=Path)
    parser.add_argument("--benchmark-root", type=Path)
    parser.add_argument("--benchmark-release", metavar="CONTENT_ID")
    args = parser.parse_args(argv)
    if bool(args.benchmark_root) != bool(args.benchmark_release):
        parser.error("comparison requires both --benchmark-root and --benchmark-release")
    try:
        store = HistoricalStore(args.root)
        selected = tuple(item for item in DEFAULT_STRATEGIES if not args.strategy or item.revision.id in args.strategy)
        plan = BillPlan(selected, args.first_month, args.last_month, args.as_of, args.max_lag_days, args.reinvestment)
        started = perf_counter()
        reference = resolve_release(store, args.source_release)
        release, evidence = publish_bill_reconstruction(store, reference, plan)
        elapsed = perf_counter() - started
        report = {
            "release": json.loads(_codec.dumps(release)),
            "source": json.loads(_codec.dumps(reference)),
            "evidence": evidence.content_id,
            "elapsed_seconds": round(elapsed, 3),
            "evidence_bytes": len(evidence.to_json().encode("utf-8")),
            "normalized_bytes": sum(store._path("series", item.reference.content_id).stat().st_size
                                    for item in evidence.strategies),
            "series": [{
                **json.loads(_codec.dumps(item.coverage)), "roll": json.loads(_codec.dumps(item.roll)),
                "reference": json.loads(_codec.dumps(item.reference)), "strategy": json.loads(_codec.dumps(item.strategy)),
            } for item in evidence.strategies],
        }
        if args.benchmark_root:
            benchmark = HistoricalStore(args.benchmark_root)
            report["comparison"] = compare_bill_returns(store, release, benchmark,
                                                        resolve_release(benchmark, args.benchmark_release))
        if args.report:
            args.report.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8")
        for item in evidence.strategies:
            print(f"{item.reference.revision.id} {item.coverage.usable}/{item.coverage.attempted} "
                  f"{item.coverage.first_usable or '-'} to {item.coverage.last_usable or '-'} {item.reference.content_id}")
        print(f"Release {release.content_id} ({evidence.content_id}) in {elapsed:.2f} s")
        if "comparison" in report and not args.report:
            print(json.dumps(report["comparison"], indent=2, allow_nan=False))
        return 0
    except (ValueError, OSError) as exc:
        print(f"Treasury bill reconstruction failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
