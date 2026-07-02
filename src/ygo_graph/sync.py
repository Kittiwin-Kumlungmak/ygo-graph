"""T3: sync orchestration + the critical partial-pull safety guard.

    check_db_version()
          │  version unchanged? ── return up_to_date (no pull, no write)
          ▼
    fetch_all_cards()
          │
          ▼
    GUARD ── empty pull            -> SyncAbort (never touch the store)
          └─ pull < 50% of stored  -> SyncAbort (suspicious shrink; refuse)
          │
          ▼
    diff (content_hash) -> new / modified / unchanged / removed(reported only)
          │
          ▼
    BEGIN ── upsert(new+modified) + write_sync_state ── COMMIT
          └─ any exception -> ROLLBACK (store left exactly as it was)

"Removed" ids (present in store, absent from pull) are REPORTED, never deleted:
a disappearing YGOPRODeck id is almost always a pull artifact or rename, and
deleting would orphan edges. See design doc.
"""

from __future__ import annotations

from dataclasses import dataclass

from . import api, store

# A real full pull returns ~13k cards. If a pull is under half of what we already
# have, treat it as a truncated/broken response and refuse rather than risk a wipe.
SUSPICIOUS_SHRINK_RATIO = 0.5


class SyncAbort(Exception):
    """Raised when a pull looks unsafe to apply (would corrupt/shrink the store)."""


@dataclass(frozen=True)
class SyncResult:
    status: str            # "synced" | "up_to_date"
    new: int = 0
    modified: int = 0
    unchanged: int = 0
    removed_reported: int = 0
    database_version: str = ""

    def summary(self) -> str:
        if self.status == "up_to_date":
            return f"up-to-date (version {self.database_version})"
        return (
            f"synced version {self.database_version}: "
            f"new={self.new} modified={self.modified} "
            f"unchanged={self.unchanged} removed_reported={self.removed_reported}"
        )


def sync(db_path: str) -> SyncResult:
    remote = api.check_db_version()
    conn = store.connect(db_path)
    try:
        state = store.read_sync_state(conn)
        if state is not None and state.database_version == remote.database_version:
            return SyncResult(status="up_to_date", database_version=remote.database_version)

        cards = api.fetch_all_cards()

        # --- partial-pull guard (never delete/wipe on a suspicious pull) ---
        if not cards:
            raise SyncAbort("empty card pull — refusing to apply")
        existing = store.get_existing_hashes(conn)
        if existing and len(cards) < len(existing) * SUSPICIOUS_SHRINK_RATIO:
            raise SyncAbort(
                f"suspicious pull: got {len(cards)} cards, store has "
                f"{len(existing)} — refusing to apply"
            )

        # --- diff ---
        new, modified = [], []
        seen_ids = set()
        for card in cards:
            cid = card["id"]
            seen_ids.add(cid)
            prev = existing.get(cid)
            if prev is None:
                new.append(card)
            elif prev != store.content_hash(card):
                modified.append(card)
        unchanged = len(cards) - len(new) - len(modified)
        removed_reported = sum(1 for cid in existing if cid not in seen_ids)

        # --- atomic write: upsert + state under one transaction ---
        with conn:  # commits on success, rolls back on exception
            store.upsert_cards(conn, new + modified)
            store.write_sync_state(
                conn, remote.database_version, remote.last_update, len(cards)
            )

        return SyncResult(
            status="synced",
            new=len(new),
            modified=len(modified),
            unchanged=unchanged,
            removed_reported=removed_reported,
            database_version=remote.database_version,
        )
    finally:
        conn.close()
