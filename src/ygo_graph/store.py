"""T2: SQLite store — schema init, content hashing, and upserts.

    API card dict ──flatten──> row ──ON CONFLICT(id) DO UPDATE──> cards table
                        │
                        └─ content_hash(sha256 over canonical tracked fields)
                           drives the sync diff (changed vs unchanged).

upsert_cards() runs inside the CALLER's transaction — it never commits. The
sync orchestrator owns the transaction boundary so a partial pull rolls back
cleanly (see sync.py).
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

SCHEMA_PATH = Path(__file__).parent / "schema.sql"

# Fields that define a card's identity for change detection. Volatile/derived
# fields (e.g. price data, view counts) are deliberately excluded so a card
# only counts as "modified" when something we store actually changed.
TRACKED_FIELDS = (
    "id", "name", "type", "race", "attribute",
    "level", "archetype", "desc",
)


@dataclass(frozen=True)
class SyncState:
    database_version: str
    last_update: str
    synced_at: str
    card_count: int


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _banlist(card: dict) -> tuple[str | None, str | None]:
    """Extract (tcg, ocg) banlist status; API omits banlist_info when unlimited."""
    info = card.get("banlist_info") or {}
    return info.get("ban_tcg"), info.get("ban_ocg")


def content_hash(card: dict) -> str:
    """Stable sha256 over the tracked fields plus banlist status.

    Sorted keys make it deterministic across runs; excluding untracked fields
    keeps unrelated API churn from marking a card 'modified'.
    """
    tcg, ocg = _banlist(card)
    basis = {f: card.get(f) for f in TRACKED_FIELDS}
    basis["ban_tcg"] = tcg
    basis["ban_ocg"] = ocg
    encoded = json.dumps(basis, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _migrate(conn: sqlite3.Connection) -> None:
    """Additive migrations for DBs created before a column existed.

    `schema.sql` only shapes FRESH tables (CREATE ... IF NOT EXISTS), and SQLite
    has no ADD COLUMN IF NOT EXISTS — so an existing DB needs a guarded ALTER.
    Idempotent: guarded on pragma table_info so a second connect is a no-op.
    """
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(edges)")}
    if "verb" not in cols:
        conn.execute("ALTER TABLE edges ADD COLUMN verb TEXT")


def connect(db_path: str) -> sqlite3.Connection:
    """Open the DB, enforce FKs, and apply the idempotent schema + migrations."""
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA_PATH.read_text())
    _migrate(conn)
    return conn


def _card_row(card: dict) -> tuple:
    tcg, ocg = _banlist(card)
    return (
        card["id"],
        card.get("name"),
        card.get("type"),
        card.get("race"),
        card.get("attribute"),
        card.get("level"),
        card.get("archetype"),
        card.get("desc"),
        tcg,
        ocg,
        None,  # banlist_md — no API source in v1
        content_hash(card),
        json.dumps(card, ensure_ascii=False),
        _now(),
    )


def upsert_cards(conn: sqlite3.Connection, cards: list[dict]) -> None:
    """Insert or update the given cards. Does NOT commit (caller owns the txn)."""
    conn.executemany(
        """
        INSERT INTO cards (
            id, name, type, race, attribute, level, archetype, desc,
            banlist_tcg, banlist_ocg, banlist_md, content_hash, raw_json, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
            name=excluded.name, type=excluded.type, race=excluded.race,
            attribute=excluded.attribute, level=excluded.level,
            archetype=excluded.archetype, desc=excluded.desc,
            banlist_tcg=excluded.banlist_tcg, banlist_ocg=excluded.banlist_ocg,
            banlist_md=excluded.banlist_md, content_hash=excluded.content_hash,
            raw_json=excluded.raw_json, updated_at=excluded.updated_at
        """,
        [_card_row(c) for c in cards],
    )


# banlist region -> cards column; shared by the advisor and deck validation.
REGION_COLUMNS = {"tcg": "banlist_tcg", "ocg": "banlist_ocg"}


def resolve_ids(conn: sqlite3.Connection, ids: list[int]) -> tuple[dict[int, int], list[int]]:
    """Map .ydk passcodes to canonical card ids.

    .ydk files routinely carry ALT-ART passcodes, which are card_images ids,
    not cards.id. Unknown ids get one JSON1 pass over card_images to find
    their canonical card. Returns ({input_id: canonical_id}, [unresolved]).
    """
    mapping: dict[int, int] = {}
    unknown: list[int] = []
    for i in ids:
        row = conn.execute("SELECT id FROM cards WHERE id = ?", (i,)).fetchone()
        if row is not None:
            mapping[i] = row["id"]
        else:
            unknown.append(i)
    if unknown:
        art_rows = conn.execute(
            "SELECT c.id AS canon, je.value ->> '$.id' AS art "
            "FROM cards c, json_each(c.raw_json, '$.card_images') je"
        ).fetchall()
        art_map = {int(r["art"]): r["canon"] for r in art_rows if r["art"] is not None}
        still: list[int] = []
        for i in unknown:
            if i in art_map:
                mapping[i] = art_map[i]
            else:
                still.append(i)
        unknown = still
    return mapping, unknown


def get_existing_hashes(conn: sqlite3.Connection) -> dict[int, str]:
    """Return {card_id: content_hash} for every stored card (for diffing)."""
    return {row["id"]: row["content_hash"] for row in conn.execute(
        "SELECT id, content_hash FROM cards"
    )}


def read_sync_state(conn: sqlite3.Connection) -> SyncState | None:
    row = conn.execute(
        "SELECT database_version, last_update, synced_at, card_count "
        "FROM sync_state WHERE id = 1"
    ).fetchone()
    if row is None:
        return None
    return SyncState(
        database_version=row["database_version"],
        last_update=row["last_update"],
        synced_at=row["synced_at"],
        card_count=row["card_count"],
    )


def write_sync_state(
    conn: sqlite3.Connection,
    database_version: str,
    last_update: str,
    card_count: int,
) -> None:
    """Upsert the single-row sync_state. Does NOT commit (caller owns the txn)."""
    conn.execute(
        """
        INSERT INTO sync_state (id, database_version, last_update, synced_at, card_count)
        VALUES (1, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
            database_version=excluded.database_version,
            last_update=excluded.last_update,
            synced_at=excluded.synced_at,
            card_count=excluded.card_count
        """,
        (database_version, last_update, _now(), card_count),
    )


# --- saved decks (T8c) — self-committing single operations ------------------

@dataclass(frozen=True)
class SavedDeck:
    id: int
    name: str
    ydk: str
    region: str
    updated_at: str


def _saved(row: sqlite3.Row) -> SavedDeck:
    return SavedDeck(row["id"], row["name"], row["ydk"], row["region"], row["updated_at"])


def save_deck(conn: sqlite3.Connection, name: str, ydk: str, region: str = "ocg") -> int:
    with conn:
        cur = conn.execute(
            "INSERT INTO decks (name, ydk, region, updated_at) VALUES (?, ?, ?, ?)",
            (name, ydk, region, _now()),
        )
    return cur.lastrowid


def list_decks(conn: sqlite3.Connection) -> list[SavedDeck]:
    return [_saved(r) for r in conn.execute(
        "SELECT * FROM decks ORDER BY updated_at DESC")]


def get_deck(conn: sqlite3.Connection, deck_id: int) -> SavedDeck | None:
    row = conn.execute("SELECT * FROM decks WHERE id = ?", (deck_id,)).fetchone()
    return _saved(row) if row else None


def update_deck(conn: sqlite3.Connection, deck_id: int, name: str, ydk: str,
                region: str) -> bool:
    with conn:
        cur = conn.execute(
            "UPDATE decks SET name=?, ydk=?, region=?, updated_at=? WHERE id=?",
            (name, ydk, region, _now(), deck_id),
        )
    return cur.rowcount > 0


def delete_deck(conn: sqlite3.Connection, deck_id: int) -> bool:
    with conn:
        cur = conn.execute("DELETE FROM decks WHERE id = ?", (deck_id,))
    return cur.rowcount > 0
