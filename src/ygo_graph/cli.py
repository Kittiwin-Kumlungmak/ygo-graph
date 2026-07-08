"""T4/T5/T7: command-line entrypoint.

    python -m ygo_graph sync         [--db PATH]   # pull cards into SQLite
    python -m ygo_graph extract      [--db PATH]   # build the edge graph
    python -m ygo_graph stats        [--db PATH]   # inspect the graph
    python -m ygo_graph fetch-images [--db PATH]   # self-host card images
"""

from __future__ import annotations

import argparse
import sys

from . import api, extract as extract_mod, images as images_mod, sync as sync_mod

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

    p_img = sub.add_parser("fetch-images", help="Download and self-host card images.")
    p_img.add_argument("--db", default=DEFAULT_DB, help=f"SQLite path (default: {DEFAULT_DB})")
    p_img.add_argument("--dir", default=images_mod.DEFAULT_DIR,
                       help=f"Image output directory (default: {images_mod.DEFAULT_DIR})")
    p_img.add_argument("--variants", nargs="+", default=["small"],
                       choices=sorted(images_mod.VARIANT_KEYS),
                       help="Which image sizes to fetch (default: small)")
    p_img.add_argument("--delay", type=float, default=0.1,
                       help="Seconds to wait between downloads, to be polite to the CDN (default: 0.1)")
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


def _cmd_fetch_images(args: argparse.Namespace) -> int:
    def _progress(done, total, dl, sk, fail):
        print(f"  {done}/{total}  (downloaded {dl}, skipped {sk}, failed {fail})", file=sys.stderr)

    result = images_mod.fetch_images(
        args.db, dest_dir=args.dir, variants=args.variants,
        delay=args.delay, progress=_progress,
    )
    print(result.summary())
    return 0


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    if args.command == "sync":
        return _cmd_sync(args)
    if args.command == "extract":
        return _cmd_extract(args)
    if args.command == "stats":
        return _cmd_stats(args)
    if args.command == "fetch-images":
        return _cmd_fetch_images(args)
    return 1  # pragma: no cover - argparse enforces valid subcommands


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
