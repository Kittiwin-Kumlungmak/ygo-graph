"""T5: edge extraction — turn stored cards into a graph.

Two passes, both writing to the `edges` table:

  1. archetype membership   structured `archetype` field  ->  archetype_member edge
  2. mentions               quoted card name in `desc`     ->  mentions edge

A "mention" is Yu-Gi-Oh's own term: a card mentions another card when that
card's name is printed in its text. Official text ALWAYS prints a card name in
double quotes, so the mention pass anchors on the opening quote and takes the
longest matching card name from a trie. That anchoring is what keeps precision
high — a card named like a common word ("Number", "Token") is never matched in
running prose, only where Konami actually quoted it as a name.

Edges are fully DERIVED from `cards`, so extraction is a clean rebuild: delete
every edge, recompute, re-insert — all inside one transaction. Running it twice
yields the identical graph (idempotent).
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass

from . import store

ARCHETYPE_MEMBER = "archetype_member"
MENTIONS = "mentions"

_QUOTE = '"'


class _Trie:
    """Minimal character trie of card names -> card id, for longest-match."""

    __slots__ = ("children", "card_id")

    def __init__(self) -> None:
        self.children: dict[str, _Trie] = {}
        self.card_id: int | None = None


def _build_name_trie(rows: list[tuple[int, str]]) -> _Trie:
    root = _Trie()
    for card_id, name in rows:
        if not name:
            continue
        node = root
        for ch in name:
            node = node.children.setdefault(ch, _Trie())
        # First card to claim a name keeps it; duplicate names are rare and this
        # keeps the mapping deterministic across runs.
        if node.card_id is None:
            node.card_id = card_id
    return root


def _longest_match(trie: _Trie, text: str, start: int) -> tuple[int | None, int]:
    """Longest card name in `text` beginning at index `start`.

    Returns (card_id, end_index); (None, start) when nothing matches.
    """
    node = trie
    best_id: int | None = None
    best_end = start
    i = start
    n = len(text)
    while i < n:
        nxt = node.children.get(text[i])
        if nxt is None:
            break
        node = nxt
        i += 1
        if node.card_id is not None:
            best_id, best_end = node.card_id, i
    return best_id, best_end


def _find_mentions(text: str, trie: _Trie) -> set[int]:
    """Card ids whose quoted names appear in `text` (de-duplicated).

    A mention is a quoted span that EXACTLY equals a card name: opening quote,
    longest matching name, then the closing quote. Requiring the closing quote
    is what stops "Alpha" from matching inside "Alphas" (a prefix that is a real
    card name but not what was quoted), and it still reads nested-quote names
    like `Maxx "C"` correctly, since the trie consumes the internal quote and
    lands on the span's closing quote.
    """
    hits: set[int] = set()
    if not text:
        return hits
    n = len(text)
    for i in range(n):
        if text[i] != _QUOTE:
            continue
        card_id, end = _longest_match(trie, text, i + 1)
        if card_id is not None and end < n and text[end] == _QUOTE:
            hits.add(card_id)
    return hits


@dataclass(frozen=True)
class ExtractResult:
    cards: int
    archetype_edges: int
    mention_edges: int
    isolated: int

    def summary(self) -> str:
        return (
            f"extracted {self.archetype_edges + self.mention_edges} edges "
            f"from {self.cards} cards "
            f"({self.archetype_edges} archetype_member, "
            f"{self.mention_edges} mentions; {self.isolated} isolated cards)"
        )


def extract(db_path: str) -> ExtractResult:
    """Rebuild the whole edge graph from the stored cards. Idempotent."""
    conn = store.connect(db_path)
    try:
        return extract_conn(conn)
    finally:
        conn.close()


def extract_conn(conn: sqlite3.Connection) -> ExtractResult:
    """Extraction against an open connection, in one transaction."""
    cards = conn.execute("SELECT id, name, archetype, desc FROM cards").fetchall()
    trie = _build_name_trie([(r["id"], r["name"]) for r in cards])

    arch_rows: list[tuple] = []
    mention_rows: list[tuple] = []
    for r in cards:
        src = r["id"]
        if r["archetype"]:
            arch_rows.append(
                (src, None, r["archetype"], ARCHETYPE_MEMBER, 1.0, 1.0, "archetype_field")
            )
        for dst in _find_mentions(r["desc"] or "", trie):
            if dst == src:  # self-mention ("...each effect of \"X\"...") is noise
                continue
            mention_rows.append(
                (src, dst, None, MENTIONS, 1.0, 1.0, "desc_quote_scan")
            )

    with conn:  # single transaction: full rebuild rolls back cleanly on error
        conn.execute("DELETE FROM edges")
        conn.executemany(
            "INSERT INTO edges (src, dst, dst_label, type, weight, confidence, source) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            arch_rows + mention_rows,
        )

    isolated = conn.execute(
        "SELECT COUNT(*) FROM cards c WHERE NOT EXISTS "
        "(SELECT 1 FROM edges e WHERE e.src = c.id OR e.dst = c.id)"
    ).fetchone()[0]

    return ExtractResult(
        cards=len(cards),
        archetype_edges=len(arch_rows),
        mention_edges=len(mention_rows),
        isolated=isolated,
    )


@dataclass(frozen=True)
class GraphStats:
    total_edges: int
    by_type: dict[str, int]
    isolated: int
    archetypes: int
    top_mentioned: list[tuple[str, int]]

    def summary(self) -> str:
        lines = [f"edges: {self.total_edges}"]
        for t, c in sorted(self.by_type.items()):
            lines.append(f"  {t}: {c}")
        lines.append(f"archetypes: {self.archetypes}")
        lines.append(f"isolated cards: {self.isolated}")
        if self.top_mentioned:
            lines.append("most-mentioned cards:")
            for name, deg in self.top_mentioned:
                lines.append(f"  {deg:>4}  {name}")
        return "\n".join(lines)


def stats(db_path: str, top: int = 10) -> GraphStats:
    """Read-only graph summary for eyeballing extraction quality."""
    conn = store.connect(db_path)
    try:
        by_type = {
            r["type"]: r["n"]
            for r in conn.execute("SELECT type, COUNT(*) n FROM edges GROUP BY type")
        }
        total = sum(by_type.values())
        archetypes = conn.execute(
            "SELECT COUNT(DISTINCT dst_label) FROM edges WHERE type = ?",
            (ARCHETYPE_MEMBER,),
        ).fetchone()[0]
        isolated = conn.execute(
            "SELECT COUNT(*) FROM cards c WHERE NOT EXISTS "
            "(SELECT 1 FROM edges e WHERE e.src = c.id OR e.dst = c.id)"
        ).fetchone()[0]
        top_mentioned = [
            (r["name"], r["deg"])
            for r in conn.execute(
                "SELECT c.name AS name, COUNT(*) AS deg "
                "FROM edges e JOIN cards c ON c.id = e.dst "
                "WHERE e.type = ? "
                "GROUP BY e.dst ORDER BY deg DESC, c.name LIMIT ?",
                (MENTIONS, top),
            )
        ]
        return GraphStats(
            total_edges=total,
            by_type=by_type,
            isolated=isolated,
            archetypes=archetypes,
            top_mentioned=top_mentioned,
        )
    finally:
        conn.close()
