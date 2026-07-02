"""T4: command-line entrypoint. `python -m ygo_graph sync [--db PATH]`."""

from __future__ import annotations

import argparse
import sys

from . import api, sync as sync_mod

DEFAULT_DB = "./ygo-graph.sqlite"


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="ygo-graph", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    p_sync = sub.add_parser("sync", help="Pull the YGOPRODeck card database into SQLite.")
    p_sync.add_argument("--db", default=DEFAULT_DB, help=f"SQLite path (default: {DEFAULT_DB})")
    return parser


def _cmd_sync(args: argparse.Namespace) -> int:
    try:
        result = sync_mod.sync(args.db)
    except (api.ApiError, sync_mod.SyncAbort) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(result.summary())
    return 0


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    if args.command == "sync":
        return _cmd_sync(args)
    return 1  # pragma: no cover - argparse enforces valid subcommands


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
