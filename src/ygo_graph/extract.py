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

from . import deck as deck_mod
from . import store, verbs

ARCHETYPE_MEMBER = "archetype_member"
MENTIONS = "mentions"
ARCHETYPE_REF = "archetype_ref"  # card text quotes an archetype NAME (not a card)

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


@dataclass(frozen=True)
class _Span:
    """One quoted reference found in a card's text."""
    kind: str          # 'card' | 'arch'
    dst: int | None    # card id (kind='card')
    dst_label: str | None  # archetype name (kind='arch')
    start: int         # opening-quote index
    end: int           # index after the closing quote


def _scan_spans(text: str, trie: _Trie, arch_names: set[str]) -> list[_Span]:
    """Every quoted reference in `text`, with its position (for verb scoping).

    At each opening quote: prefer the longest CARD name (trie + closing quote —
    the same rule that reads nested-quote names like `Maxx "C"` and rejects the
    "Alpha" inside "Alphas"). If no card matches, the quoted content is checked
    against archetype names, yielding an `archetype_ref` — this is the recall
    fix: modern text says `add 1 "Sky Striker" card`, an archetype, not a card.
    """
    spans: list[_Span] = []
    if not text:
        return spans
    n = len(text)
    for i in range(n):
        if text[i] != _QUOTE:
            continue
        card_id, end = _longest_match(trie, text, i + 1)
        if card_id is not None and end < n and text[end] == _QUOTE:
            spans.append(_Span("card", card_id, None, i, end + 1))
            continue
        close = text.find(_QUOTE, i + 1)  # archetype names carry no inner quotes
        if close != -1:
            content = text[i + 1:close]
            if content in arch_names:
                spans.append(_Span("arch", None, content, i, close + 1))
    return spans


@dataclass(frozen=True)
class ExtractResult:
    cards: int
    archetype_edges: int
    mention_edges: int
    archetype_ref_edges: int
    verb_coverage: float  # fraction of mention+archetype_ref edges with a verb
    isolated: int

    def summary(self) -> str:
        text_edges = self.mention_edges + self.archetype_ref_edges
        return (
            f"extracted {self.archetype_edges + text_edges} edges "
            f"from {self.cards} cards "
            f"({self.archetype_edges} archetype_member, {self.mention_edges} mentions, "
            f"{self.archetype_ref_edges} archetype_ref; "
            f"verb coverage {self.verb_coverage:.0%}; {self.isolated} isolated cards)"
        )


def extract(db_path: str) -> ExtractResult:
    """Rebuild the whole edge graph from the stored cards. Idempotent."""
    conn = store.connect(db_path)
    try:
        return extract_conn(conn)
    finally:
        conn.close()


def extract_conn(conn: sqlite3.Connection) -> ExtractResult:
    """Extraction against an open connection, in one transaction.

    Three edge types, all verb-carrying where the text supports it:
      archetype_member  structured `archetype` field  (no verb)
      mentions          quoted card name in `desc`     (verb from the sentence)
      archetype_ref     quoted archetype NAME in `desc` (verb from the sentence)
    A src->target pair can be quoted several times with different verbs; we keep
    the most narration-useful one (verbs.best_verb).
    """
    cards = conn.execute("SELECT id, name, type, archetype, desc FROM cards").fetchall()
    trie = _build_name_trie([(r["id"], r["name"]) for r in cards])
    arch_names = {
        r[0] for r in conn.execute(
            "SELECT DISTINCT archetype FROM cards WHERE archetype IS NOT NULL")
    }

    arch_member_rows: list[tuple] = []
    # (src, type, dst, dst_label) -> list of per-occurrence verbs
    pair_verbs: dict[tuple, list[str | None]] = {}

    for r in cards:
        src = r["id"]
        if r["archetype"]:
            arch_member_rows.append(
                (src, None, r["archetype"], ARCHETYPE_MEMBER, None, 1.0, 1.0, "archetype_field")
            )
        text = r["desc"] or ""
        if not text:
            continue
        is_extra = deck_mod.is_extra_type(r["type"] or "")
        for sp in _scan_spans(text, trie, arch_names):
            if sp.kind == "card":
                if sp.dst == src:  # self-mention ("...each effect of \"X\"...")
                    continue
                key = (src, MENTIONS, sp.dst, None)
            else:  # archetype ref — kept even when a card names its OWN archetype
                # (archetypal searchers like "add 1 'Sky Striker' card" ARE the
                # combo seeds; None-verb refs are filtered downstream, not here).
                key = (src, ARCHETYPE_REF, None, sp.dst_label)
            verb = verbs.classify(text, sp.start, sp.end, is_extra)
            pair_verbs.setdefault(key, []).append(verb)

    text_rows: list[tuple] = []
    for (src, etype, dst, dst_label), vs in pair_verbs.items():
        verb = verbs.best_verb(vs)
        source = "desc_quote_scan" if etype == MENTIONS else "desc_archetype_scan"
        text_rows.append((src, dst, dst_label, etype, verb, 1.0, 1.0, source))

    with conn:  # single transaction: full rebuild rolls back cleanly on error
        conn.execute("DELETE FROM edges")
        conn.executemany(
            "INSERT INTO edges (src, dst, dst_label, type, verb, weight, confidence, source) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            arch_member_rows + text_rows,
        )

    isolated = conn.execute(
        "SELECT COUNT(*) FROM cards c WHERE NOT EXISTS "
        "(SELECT 1 FROM edges e WHERE e.src = c.id OR e.dst = c.id)"
    ).fetchone()[0]

    mention_edges = sum(1 for k in pair_verbs if k[1] == MENTIONS)
    ref_edges = sum(1 for k in pair_verbs if k[1] == ARCHETYPE_REF)
    with_verb = sum(1 for r in text_rows if r[4] is not None)
    coverage = with_verb / len(text_rows) if text_rows else 0.0

    return ExtractResult(
        cards=len(cards),
        archetype_edges=len(arch_member_rows),
        mention_edges=mention_edges,
        archetype_ref_edges=ref_edges,
        verb_coverage=coverage,
        isolated=isolated,
    )


@dataclass(frozen=True)
class GraphStats:
    total_edges: int
    by_type: dict[str, int]
    by_verb: dict[str, int]
    isolated: int
    archetypes: int
    top_mentioned: list[tuple[str, int]]

    def summary(self) -> str:
        lines = [f"edges: {self.total_edges}"]
        for t, c in sorted(self.by_type.items()):
            lines.append(f"  {t}: {c}")
        lines.append("verbs:")
        for v, c in sorted(self.by_verb.items(), key=lambda x: -x[1]):
            lines.append(f"  {v or '(none)'}: {c}")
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
        by_verb = {
            r["verb"]: r["n"]
            for r in conn.execute(
                "SELECT verb, COUNT(*) n FROM edges "
                "WHERE type IN ('mentions','archetype_ref') GROUP BY verb")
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
            by_verb=by_verb,
            isolated=isolated,
            archetypes=archetypes,
            top_mentioned=top_mentioned,
        )
    finally:
        conn.close()
