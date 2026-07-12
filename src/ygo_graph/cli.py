"""T4/T5/T6/T7: command-line entrypoint.

    python -m ygo_graph sync         [--db PATH]   # pull cards into SQLite
    python -m ygo_graph extract      [--db PATH]   # build the edge graph
    python -m ygo_graph stats        [--db PATH]   # inspect the graph
    python -m ygo_graph fetch-images [--db PATH]   # self-host card images
    python -m ygo_graph advise --deck my.ydk       # suggestions + HTML report
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import (
    advise as advise_mod,
    api,
    deck as deck_mod,
    extract as extract_mod,
    images as images_mod,
    report as report_mod,
    store,
    sync as sync_mod,
)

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

    p_adv = sub.add_parser("advise", help="Suggest cards for a deck; writes an HTML report.")
    p_adv.add_argument("--deck", required=True, help="Path to a .ydk deck file")
    p_adv.add_argument("--region", default="tcg", choices=["tcg", "ocg"],
                       help="Banlist region for the hard gate (default: tcg)")
    p_adv.add_argument("--db", default=DEFAULT_DB, help=f"SQLite path (default: {DEFAULT_DB})")
    p_adv.add_argument("--out", default=None,
                       help="HTML report path (default: <deckname>-advise.html)")
    p_adv.add_argument("--images", default="images",
                       help="Image mirror dir referenced by the report (default: images)")

    p_val = sub.add_parser("validate", help="Check a .ydk deck's legality for a region.")
    p_val.add_argument("--deck", required=True, help="Path to a .ydk deck file")
    p_val.add_argument("--region", default="tcg", choices=["tcg", "ocg"],
                       help="Banlist region (default: tcg)")
    p_val.add_argument("--db", default=DEFAULT_DB, help=f"SQLite path (default: {DEFAULT_DB})")

    p_srv = sub.add_parser("serve", help="Run the local deck-builder API server.")
    p_srv.add_argument("--db", default=DEFAULT_DB, help=f"SQLite path (default: {DEFAULT_DB})")
    p_srv.add_argument("--images", default="images", help="Image mirror dir (default: images)")
    p_srv.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    p_srv.add_argument("--port", type=int, default=8400, help="Port (default: 8400)")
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


def _cmd_advise(args: argparse.Namespace) -> int:
    deck_path = Path(args.deck)
    if not deck_path.is_file():
        print(f"error: deck file not found: {deck_path}", file=sys.stderr)
        return 1
    deck = deck_mod.load_ydk(deck_path)
    if deck.skipped_lines:
        print(f"note: skipped {len(deck.skipped_lines)} unparseable line(s) in {deck_path.name}",
              file=sys.stderr)
    result = advise_mod.advise(args.db, deck.all_ids, region=args.region)

    out = Path(args.out) if args.out else deck_path.with_name(f"{deck_path.stem}-advise.html")
    conn = store.connect(args.db)
    try:
        out.write_text(
            report_mod.render_html(result, conn, deck_path.stem, images_dir=args.images),
            encoding="utf-8",
        )
    finally:
        conn.close()
    print(result.summary())
    print(f"report: {out}")
    return 0


def _cmd_validate(args: argparse.Namespace) -> int:
    deck_path = Path(args.deck)
    if not deck_path.is_file():
        print(f"error: deck file not found: {deck_path}", file=sys.stderr)
        return 1
    d = deck_mod.load_ydk(deck_path)
    conn = store.connect(args.db)
    try:
        result = deck_mod.validate(conn, d, region=args.region)
    finally:
        conn.close()
    print(result.summary())
    return 0 if result.legal else 1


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
    if args.command == "advise":
        return _cmd_advise(args)
    if args.command == "validate":
        return _cmd_validate(args)
    if args.command == "serve":  # pragma: no cover - blocks on uvicorn
        from . import serve as serve_mod
        serve_mod.run(args.db, args.images, args.host, args.port)
        return 0
    return 1  # pragma: no cover - argparse enforces valid subcommands


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
