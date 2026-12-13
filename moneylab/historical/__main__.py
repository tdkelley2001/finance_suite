"""Command-line access to on-demand historical refresh and offline release selection."""

import argparse
import os
from pathlib import Path

from moneylab import _codec

from ._records import HistoricalDataError
from .acquisition import iso_date
from .bls import BlsAdapter
from .damodaran import DamodaranAdapter
from .fed_nominal import FedNominalAdapter
from .fred import FredAdapter
from .french import FRENCH_SOURCES
from .government import FRED_SERIES
from .nport_publication import NPortAdapter, PublicationTransport, REVIEWED_REVISION
from .refresh import RefreshState, Status, refresh
from .storage import HistoricalStore, ReleaseReference
from .transport import HttpTransport
from .treasury import TreasuryAdapter
from .treasury_bills import TreasuryBillAdapter


_INVESTMENT_ADAPTERS = {**FRENCH_SOURCES, "damodaran": DamodaranAdapter()}
_COLLECTIONS = {
    "bls": BlsAdapter.collection_id, "treasury": TreasuryAdapter.collection_id, "fred": FredAdapter.collection_id,
    "treasury-bills": TreasuryBillAdapter.collection_id,
    "nport": NPortAdapter.collection_id,
    FedNominalAdapter.collection_id: FedNominalAdapter.collection_id,
    **{key: adapter.collection_id for key, adapter in _INVESTMENT_ADAPTERS.items()},
}


def _date_argument(value):
    try:
        return iso_date(value, "cutoff")
    except HistoricalDataError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from None


def _month_argument(value):
    return _date_argument(value + "-01")


def _parser():
    parser = argparse.ArgumentParser(prog="python -m moneylab.historical")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("refresh", "current"):
        command = commands.add_parser(name)
        command.add_argument("--root", type=Path, default=os.environ.get("MONEYLAB_HISTORICAL_DATA_ROOT", "historical-data"))
    selected = commands.choices["refresh"].add_mutually_exclusive_group(required=True)
    selected.add_argument("--all", action="store_true", help="refresh all configured source collections")
    selected.add_argument("--source", action="append", choices=_COLLECTIONS,
                          help="source collection to refresh (repeat to select multiple)")
    commands.choices["current"].add_argument("--source", required=True, choices=_COLLECTIONS)
    commands.choices["refresh"].add_argument("--bls-start-year", type=int, default=1913)
    commands.choices["refresh"].add_argument("--bls-through", type=_month_argument, metavar="YYYY-MM")
    commands.choices["refresh"].add_argument("--treasury-through", type=_date_argument, metavar="YYYY-MM-DD")
    commands.choices["refresh"].add_argument("--treasury-bills-through", type=_date_argument, metavar="YYYY-MM-DD")
    commands.choices["refresh"].add_argument("--nport-revision", default=REVIEWED_REVISION,
                                             help="reviewed ZipLime publication commit (40 hexadecimal digits)")
    commands.choices["refresh"].add_argument("--fred-policy", type=Path, default=os.environ.get("MONEYLAB_FRED_POLICY"))
    commands.choices["refresh"].add_argument(
        "--fred-series", action="append", default=[], choices=tuple(native for native, _ in FRED_SERIES),
        help="FRED native series to acquire (repeat for each explicitly authorized series)",
    )
    return parser


def main(argv=None):
    args = _parser().parse_args(argv)
    try:
        store = HistoricalStore(args.root)
        state = RefreshState(store)
        if args.command == "current":
            dataset = state.current(_COLLECTIONS[args.source])
            if dataset is None:
                print(f"{args.source}: no accepted release")
                return 2
            print(_codec.dumps(ReleaseReference(dataset.release.revision, dataset.release.content_id)))
            return 0
        adapters = {
            "bls": BlsAdapter(os.environ.get("BLS_API_KEY"), args.bls_start_year, args.bls_through),
            "treasury": TreasuryAdapter(args.treasury_through),
            "treasury-bills": TreasuryBillAdapter(args.treasury_bills_through),
            "nport": NPortAdapter(args.nport_revision),
            "fred": FredAdapter(os.environ.get("FRED_API_KEY"), native_ids=tuple(args.fred_series),
                                policy_path=args.fred_policy),
            FedNominalAdapter.collection_id: FedNominalAdapter(),
            **_INVESTMENT_ADAPTERS,
        }
        chosen = tuple(adapters.values()) if args.all else tuple(adapters[key] for key in dict.fromkeys(args.source))
        transport = PublicationTransport() if any(isinstance(item, NPortAdapter) for item in chosen) else HttpTransport()
        outcomes = refresh(store, chosen, transport)
        for report in outcomes:
            print(f"{report.collection_id}: {report.status.value}. {report.message}")
            if report.current:
                print(f"  Current release {report.current.content_id}")
            print(f"  Report {state.report_path(report.content_id)}")
        if any(report.status is Status.FAILED for report in outcomes):
            return 1
        return 2 if all(report.status is Status.SKIPPED for report in outcomes) else 0
    except (HistoricalDataError, OSError):
        print("Historical storage could not be opened, read or written.")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
