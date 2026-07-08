"""T7: download and self-host card images.

YGOPRODeck's API guide asks that images be downloaded and stored locally rather
than hotlinked, and it rate-limits / blacklists IPs that pull images too hard.
So this fetcher is deliberately polite and restartable:

  - **resumable**: an image already on disk (non-empty) is skipped, so a run
    interrupted at card 9,000 picks up where it left off instead of restarting.
  - **rate-limited**: a configurable delay between network fetches (default
    0.1s) keeps us well under the CDN's tolerance.
  - **retrying**: transient failures back off and retry; a hard failure is
    counted and skipped, never crashes the whole run.
  - **atomic writes**: bytes land in a .tmp file and are renamed into place, so
    an interrupted write never leaves a half-image that "resume" would trust.

Images are keyed by ART id (each entry in a card's `card_images`), so alternate
artworks are all captured, not just the default one.
"""

from __future__ import annotations

import json
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import requests

from . import store

# variant -> key in a card_images entry
VARIANT_KEYS = {
    "full": "image_url",
    "small": "image_url_small",
    "cropped": "image_url_cropped",
}
DEFAULT_DIR = "./images"


@dataclass(frozen=True)
class _Target:
    art_id: int
    url: str
    path: Path


def _targets(conn: sqlite3.Connection, variants: list[str], dest_dir: Path) -> list[_Target]:
    out: list[_Target] = []
    seen: set[str] = set()
    for (raw,) in conn.execute("SELECT raw_json FROM cards"):
        card = json.loads(raw)
        for img in card.get("card_images") or []:
            art_id = img.get("id")
            if art_id is None:
                continue
            for variant in variants:
                url = img.get(VARIANT_KEYS[variant])
                if not url:
                    continue
                path = dest_dir / variant / f"{art_id}.jpg"
                key = str(path)
                if key in seen:
                    continue
                seen.add(key)
                out.append(_Target(art_id, url, path))
    return out


def _download(url: str, path: Path, retries: int, timeout: int) -> bool:
    for attempt in range(retries + 1):
        try:
            resp = requests.get(url, timeout=timeout)
            if resp.status_code == 200 and resp.content:
                path.parent.mkdir(parents=True, exist_ok=True)
                tmp = path.with_suffix(".tmp")
                tmp.write_bytes(resp.content)
                tmp.replace(path)  # atomic: no half-written .jpg on interrupt
                return True
        except requests.RequestException:
            pass
        if attempt < retries:
            time.sleep(0.5 * (attempt + 1))
    return False


@dataclass(frozen=True)
class FetchResult:
    total: int
    downloaded: int
    skipped: int
    failed: int

    def summary(self) -> str:
        return (
            f"images: {self.downloaded} downloaded, {self.skipped} already present, "
            f"{self.failed} failed (of {self.total} targets)"
        )


def fetch_images(
    db_path: str,
    dest_dir: str = DEFAULT_DIR,
    variants: list[str] | None = None,
    delay: float = 0.1,
    retries: int = 2,
    timeout: int = 30,
    progress: Callable[[int, int, int, int, int], None] | None = None,
) -> FetchResult:
    """Download requested image variants for every card, skipping what exists."""
    variants = variants or ["small"]
    for v in variants:
        if v not in VARIANT_KEYS:
            raise ValueError(f"unknown variant {v!r}; choose from {sorted(VARIANT_KEYS)}")

    conn = store.connect(db_path)
    try:
        targets = _targets(conn, variants, Path(dest_dir))
    finally:
        conn.close()

    downloaded = skipped = failed = 0
    for i, t in enumerate(targets):
        if t.path.exists() and t.path.stat().st_size > 0:
            skipped += 1
        elif _download(t.url, t.path, retries, timeout):
            downloaded += 1
            time.sleep(delay)  # be polite to the CDN only when we actually hit it
        else:
            failed += 1
        if progress is not None and (i + 1) % 200 == 0:
            progress(i + 1, len(targets), downloaded, skipped, failed)

    return FetchResult(total=len(targets), downloaded=downloaded, skipped=skipped, failed=failed)
