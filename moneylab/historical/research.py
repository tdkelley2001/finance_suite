"""Inspect, publish or verify exact local monthly research collections."""

import argparse
import json
from math import sqrt
from pathlib import Path
from statistics import correlation, mean, stdev
import sys

from moneylab import _codec

from .fund_research import monthly_statistics
from .research_catalog import CANDIDATES, PINS, RECIPES
from .research_collections import bind, months, publish, reopen, resolve_all
from .series import Measurement
from .storage import HistoricalStore


HORIZONS = (1, 3, 5, 10, 20, 30)


def describe(panel):
    """Pooled complete cases only. Drawdowns restart at the start of each contiguous block."""
    manifest = panel.manifest
    days = [row.month for block in panel.blocks for row in block]
    columns = {key: [float(row.values[i]) for block in panel.blocks for row in block]
               for i, key in enumerate(panel.columns)}
    moments = {}
    for member in manifest.definition.members:
        key = member.mapping.series_id
        values = columns[key]
        if not values:
            continue
        if member.mapping.measurement is Measurement.INFLATION:
            moments[key] = {"mean_monthly_inflation": mean(values),
                            "annualized_volatility": stdev(values) * sqrt(12) if len(values) > 1 else None}
        else:
            moments[key] = monthly_statistics(days, values)
    varying = {key for key, values in columns.items() if len(set(values)) > 1}
    matrix = [[correlation(a, b) if i in varying and j in varying else None
               for j, b in columns.items()] for i, a in columns.items()]
    return {
        "id": manifest.content_id, "definition_id": manifest.definition.content_id,
        "manifest": json.loads(manifest.to_json()), "complete_months": manifest.count,
        "has_complete_sample": bool(manifest.segments),
        "unusable_members": [h.series_id for h in manifest.histories if not h.usable_segments],
        "longest_months": months(manifest.longest) if manifest.longest else 0,
        "segments_months": [months(p) for p in manifest.segments],
        "windows_by_years": {str(year): manifest.windows(year) for year in HORIZONS},
        "available_months": {h.series_id: sum(map(months, h.usable_segments)) for h in manifest.histories},
        "complete_case_statistics": moments, "correlation_order": panel.columns, "monthly_correlations": matrix,
    }


def _catalog(stores):
    releases = {}
    for store in stores:
        for ref in store.list_releases():
            data = store.load_manifest(ref.revision, expected_content_id=ref.content_id)
            releases[ref.content_id] = json.loads(data.to_json())
    return {
        "recipes": {name: json.loads(_codec.dumps(recipe)) for name, recipe in RECIPES.items()},
        "reviewed_candidates": json.loads(_codec.dumps(tuple(CANDIDATES.values()))),
        "initial_release_ids": PINS,
        "local_releases": releases,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--store", type=Path, action="append", default=[], help="existing local source store, repeatable")
    parser.add_argument("--collection-store", type=Path, help="local manifest store for --publish or --load")
    actions = parser.add_mutually_exclusive_group(required=True)
    actions.add_argument("--list", action="store_true", help="list choices, pins and available release manifests")
    actions.add_argument("--collection", action="append", choices=RECIPES, help="named recipe, repeatable")
    actions.add_argument("--all", action="store_true", help="resolve the nine initial definitions")
    actions.add_argument("--load", action="append", metavar="ID", help="verify stored manifest by SHA-256, repeatable")
    parser.add_argument("--publish", action="store_true", help="retain resolved manifests in the collection store")
    parser.add_argument("--json", action="store_true", help="include full manifest and complete-case diagnostics")
    args = parser.parse_args(argv)
    if args.publish and (args.load or args.list):
        parser.error("publication requires --collection or --all")
    if (args.publish or args.load) and args.collection_store is None:
        parser.error("provide --collection-store for manifest publication or retrieval")
    if not args.list and not args.store:
        parser.error("provide the source --store paths required by the collection")
    try:
        for path in args.store + ([args.collection_store] if args.load else []):
            if not path.is_dir():
                raise ValueError(f"unavailable historical store {path}")
        stores = tuple(HistoricalStore(p) for p in args.store)
        if args.list:
            print(json.dumps(_catalog(stores), indent=2))
            return 0
        if args.load:
            panels = reopen(stores, HistoricalStore(args.collection_store), args.load)
        else:
            definitions = [bind(stores, name) for name in (RECIPES if args.all else args.collection)]
            panels = (publish(stores, HistoricalStore(args.collection_store), definitions)
                      if args.publish else resolve_all(stores, definitions))
        if args.json:
            print(json.dumps([describe(p) for p in panels], indent=2, allow_nan=False))
        else:
            for panel in panels:
                m = panel.manifest
                print(m.definition.revision.id, m.content_id, m.count, "complete months" if m.count else "common months (incomplete)",
                      "segment lengths", [months(s) for s in m.segments],
                      "windows by years", {year: m.windows(year) for year in HORIZONS})
        return 0
    except (OSError, ValueError) as exc:
        print(f"Historical collection failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
