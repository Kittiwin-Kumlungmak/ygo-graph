"""T4/T5: command-line entrypoint.

    python -m ygo_graph sync     [--db PATH]   # pull cards into SQLite
    python -m ygo_graph extract  [--db PATH]   # build the edge graph
    python -m ygo_graph stats    [--db PATH]   # inspect the graph
"""

from __future__ import annotations

import argparse
import sys

from . import api, extract as extract_mod, sync as sync_mod

DEFAULT_DB = "./ygo-graph.sqlite"


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="ygo-graph", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    p_sync = sub.add_parser("sync", help="Pull the YGOPRODeck card database into SQLite.")
    p_sync.add_argument("--db", default=DEFAULT_DB, help=f"SQLite path (default: {DEFAULT_DB})")

    p_extract = sub.add_parser("extract", help="Rebuild the edge graph from stored cards.")
    p_extract.add_argument("--db", default=DEFAULT_DB, help=f"SQLite path (default: {DEFAULT_DB})")

    p_stats = sub.add_parser("stats", help="Print a summary of the extracted graph.")
    p_stats.add_argument("--db", default=DEFAULT_DB, help=f"SQLite path (default: {DEFAULT_DB})")
    return parser


def _cmd_sync(args: argparse.Namespace) -> int:
    try:
        result = sync_mod.sync(args.db)
    except (api.ApiError, sync_mod.SyncAbort) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(result.summary())
    return 0


def _cmd_extract(args: argparse.Namespace) -> int:
    print(extract_mod.extract(args.db).summary())
    return 0


def _cmd_stats(args: argparse.Namespace) -> int:
    print(extract_mod.stats(args.db).summary())
    return 0


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    if args.command == "sync":
        return _cmd_sync(args)
    if args.command == "extract":
        return _cmd_extract(args)
    if args.command == "stats":
        return _cmd_stats(args)
    return 1  # pragma: no cover - argparse enforces valid subcommands


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
