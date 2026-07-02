"""T1: YGOPRODeck API client.

Two calls, both fail-fast (no retry in v1 — sync is 2 requests total):

  checkDBVer.php  -> current database version + last_update (cheap gate)
  cardinfo.php?misc=yes -> the full card list including banlist_info

    check_db_version()      cheap, uncached version probe
          |
          v
    fetch_all_cards()       full ~13k-card pull (only when version changed)
"""

from __future__ import annotations

from dataclasses import dataclass

import requests

BASE = "https://db.ygoprodeck.com/api/v7"
CHECK_DB_VER_URL = f"{BASE}/checkDBVer.php"
CARD_INFO_URL = f"{BASE}/cardinfo.php"
TIMEOUT = 30


class ApiError(Exception):
    """Raised when the YGOPRODeck API returns an error or malformed payload."""


@dataclass(frozen=True)
class DbVersion:
    database_version: str
    last_update: str


def _get(url: str, params: dict | None = None):
    """GET a URL and return parsed JSON, raising ApiError on any failure."""
    try:
        resp = requests.get(url, params=params, timeout=TIMEOUT)
    except requests.RequestException as exc:  # network/DNS/timeout
        raise ApiError(f"request to {url} failed: {exc}") from exc
    if resp.status_code != 200:
        raise ApiError(f"{url} returned HTTP {resp.status_code}")
    try:
        return resp.json()
    except ValueError as exc:
        raise ApiError(f"{url} returned malformed JSON") from exc


def check_db_version() -> DbVersion:
    """Return the API's current database version + last_update timestamp."""
    payload = _get(CHECK_DB_VER_URL)
    # Endpoint returns a single-element list: [{"database_version": ..., "last_update": ...}]
    if not isinstance(payload, list) or not payload:
        raise ApiError("checkDBVer returned an unexpected payload")
    entry = payload[0]
    try:
        return DbVersion(
            database_version=str(entry["database_version"]),
            last_update=str(entry["last_update"]),
        )
    except (KeyError, TypeError) as exc:
        raise ApiError("checkDBVer entry missing expected fields") from exc


def fetch_all_cards() -> list[dict]:
    """Return the full list of card objects (misc=yes includes banlist_info)."""
    payload = _get(CARD_INFO_URL, params={"misc": "yes"})
    if not isinstance(payload, dict) or "data" not in payload:
        raise ApiError("cardinfo returned an unexpected payload (no 'data')")
    cards = payload["data"]
    if not isinstance(cards, list) or not cards:
        raise ApiError("cardinfo returned an empty card list")
    return cards
