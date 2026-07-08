"""T6a: the advisor core — graph-driven card suggestions for a deck.

Output is SECTIONED, not one flat list (eng-review decision):

  archetype roster   reference, alphabetical, NOT ranked — you already know
                     your own archetype; flooding a ranked list with it buries
                     the interesting suggestions.
  connected cards    the ranked list. Score = mention-signal strength:
                     inbound (a card whose text names YOURS — support you may
                     be missing) weighs INBOUND_WEIGHT; outbound (a card YOURS
                     name — e.g. a fetch target) weighs OUTBOUND_WEIGHT.
                     Ties: total edge count, then newest print date, then name.
  staples            curated hand traps / generic staples (see staples.py),
                     labeled "staple" — these are graph-isolated by nature and
                     would otherwise be invisible.

Cross-cutting rules:
  - banlist hard-gate: a card Forbidden in the chosen region is NEVER
    suggested, in any section. Limited/Semi-Limited surface with their status.
  - cards already in the deck are never suggested.
  - `views` (popularity) is display-only metadata — deliberately NOT a rank
    input, so popular-but-obvious never buries spicy-but-connected.

Legality freshness: banlist columns are as of the last `sync` (which re-pulls
YGOPRODeck's live banlist); surfaces in the report header.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, field

from . import staples as staples_mod
from . import store

INBOUND_WEIGHT = 2.0   # candidate's text mentions a deck card ("who wants my cards")
OUTBOUND_WEIGHT = 1.0  # a deck card's text mentions the candidate (fetch targets etc.)

REGION_COLUMNS = {"tcg": "banlist_tcg", "ocg": "banlist_ocg"}


@dataclass(frozen=True)
class Suggestion:
    card_id: int
    name: str
    card_type: str
    reasons: tuple[str, ...]
    score: float
    edge_count: int
    banlist_status: str | None  # 'Limited'/'Semi-Limited'/None for the chosen region
    views: int
    tcg_date: str  # '' when unknown
    archetype: str | None


@dataclass(frozen=True)
class AdviseResult:
    region: str
    deck_cards: tuple[tuple[int, str], ...]       # resolved (id, name)
    unknown_ids: tuple[int, ...]                  # passcodes we could not resolve
    archetype_roster: dict[str, list[Suggestion]] # archetype -> alphabetical members
    connected: list[Suggestion]                   # THE ranked list
    staples: dict[str, list[Suggestion]]          # category -> suggestions
    unmatched_staples: tuple[str, ...]            # staple names not in the DB
    synced_at: str | None                         # banlist freshness ("as of last sync")

    def summary(self) -> str:
        if not self.deck_cards:
            return "empty deck — nothing to advise on"
        roster_n = sum(len(v) for v in self.archetype_roster.values())
        staple_n = sum(len(v) for v in self.staples.values())
        lines = [
            f"deck: {len(self.deck_cards)} cards resolved"
            + (f" ({len(self.unknown_ids)} unknown ids)" if self.unknown_ids else ""),
            f"region: {self.region}"
            + (f" (banlist as of sync {self.synced_at})" if self.synced_at else ""),
            f"connected cards: {len(self.connected)}",
            f"archetype roster: {roster_n} across {len(self.archetype_roster)} archetype(s)",
            f"staples: {staple_n}",
        ]
        if not self.connected and roster_n == 0:
            lines.append("no graph connections found for this deck "
                         "(generic/staple-heavy decks are expected to look like this)")
        for s in self.connected[:5]:
            lines.append(f"  {s.score:5.1f}  {s.name}  ({'; '.join(s.reasons[:2])})")
        return "\n".join(lines)


def _misc(row: sqlite3.Row) -> tuple[int, str]:
    """(views, tcg_date) from raw_json misc_info; zeros when absent."""
    try:
        info = (json.loads(row["raw_json"]).get("misc_info") or [{}])[0]
        return int(info.get("views") or 0), str(info.get("tcg_date") or "")
    except (json.JSONDecodeError, TypeError, KeyError):
        return 0, ""


def _resolve_ids(conn: sqlite3.Connection, ids: list[int]) -> tuple[dict[int, int], list[int]]:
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


def _suggestion(row: sqlite3.Row, region_col: str,
                reasons: tuple[str, ...], score: float, edge_count: int) -> Suggestion:
    views, tcg_date = _misc(row)
    return Suggestion(
        card_id=row["id"], name=row["name"], card_type=row["type"] or "",
        reasons=reasons, score=score, edge_count=edge_count,
        banlist_status=row[region_col], views=views, tcg_date=tcg_date,
        archetype=row["archetype"],
    )


def advise(db_path: str, deck_ids: list[int], region: str = "tcg",
           staples_data: dict[str, tuple[str, ...]] | None = None) -> AdviseResult:
    conn = store.connect(db_path)
    try:
        return advise_conn(conn, deck_ids, region, staples_data)
    finally:
        conn.close()


def advise_conn(conn: sqlite3.Connection, deck_ids: list[int], region: str = "tcg",
                staples_data: dict[str, tuple[str, ...]] | None = None) -> AdviseResult:
    if region not in REGION_COLUMNS:
        raise ValueError(f"unknown region {region!r}; choose from {sorted(REGION_COLUMNS)}")
    region_col = REGION_COLUMNS[region]
    state = store.read_sync_state(conn)
    synced_at = state.synced_at[:10] if state else None

    id_map, unknown = _resolve_ids(conn, list(dict.fromkeys(deck_ids)))
    deck_set = set(id_map.values())

    def _card(cid: int) -> sqlite3.Row:
        return conn.execute("SELECT * FROM cards WHERE id = ?", (cid,)).fetchone()

    deck_rows = {cid: _card(cid) for cid in sorted(deck_set)}
    deck_cards = tuple((cid, r["name"]) for cid, r in deck_rows.items())
    deck_names = {cid: r["name"] for cid, r in deck_rows.items()}

    def _gated(row: sqlite3.Row) -> bool:
        """True when the card may be suggested (not in deck, not Forbidden)."""
        return row["id"] not in deck_set and row[region_col] != "Forbidden"

    # --- connected cards (the ranked list) ---------------------------------
    hits: dict[int, dict] = {}  # candidate id -> {inbound, outbound, reasons}

    def _hit(cand: int, kind: str, reason: str) -> None:
        h = hits.setdefault(cand, {"inbound": 0, "outbound": 0, "reasons": []})
        h[kind] += 1
        h["reasons"].append(reason)

    if deck_set:
        marks = ",".join("?" * len(deck_set))
        deck_list = sorted(deck_set)
        # inbound: candidate (src) mentions a deck card (dst)
        for r in conn.execute(
            f"SELECT src, dst FROM edges WHERE type='mentions' AND dst IN ({marks})",
            deck_list,
        ):
            _hit(r["src"], "inbound", f'mentions your "{deck_names[r["dst"]]}"')
        # outbound: a deck card (src) mentions the candidate (dst)
        for r in conn.execute(
            f"SELECT src, dst FROM edges WHERE type='mentions' AND src IN ({marks}) "
            "AND dst IS NOT NULL",
            deck_list,
        ):
            _hit(r["dst"], "outbound", f'mentioned by your "{deck_names[r["src"]]}"')

    connected: list[Suggestion] = []
    for cand, h in hits.items():
        row = _card(cand)
        if row is None or not _gated(row):
            continue
        score = INBOUND_WEIGHT * h["inbound"] + OUTBOUND_WEIGHT * h["outbound"]
        connected.append(_suggestion(
            row, region_col, tuple(h["reasons"]), score, h["inbound"] + h["outbound"],
        ))
    # rank: score desc, edge count desc, newest print first (missing dates
    # last), name asc — via stable multi-pass sorts.
    connected.sort(key=lambda s: s.name)
    connected.sort(key=lambda s: s.tcg_date or "0000-00-00", reverse=True)
    connected.sort(key=lambda s: (-s.score, -s.edge_count))

    # --- archetype roster (reference, alphabetical, unranked) --------------
    roster: dict[str, list[Suggestion]] = {}
    deck_archetypes = sorted({r["archetype"] for r in deck_rows.values() if r["archetype"]})
    for arch in deck_archetypes:
        members = [
            _suggestion(row, region_col, (f'"{arch}" archetype member',), 0.0, 0)
            for row in conn.execute(
                "SELECT * FROM cards WHERE archetype = ? ORDER BY name", (arch,)
            )
            if _gated(row)
        ]
        if members:
            roster[arch] = members

    # --- staples (curated signal, labeled) ---------------------------------
    resolved, unmatched = staples_mod.resolve(conn, staples_data)
    staple_sections: dict[str, list[Suggestion]] = {}
    for category, rows in resolved.items():
        entries = [
            _suggestion(row, region_col, (f"staple ({category})",), 0.0, 0)
            for row in rows if _gated(row)
        ]
        if entries:
            staple_sections[category] = entries

    return AdviseResult(
        region=region,
        deck_cards=deck_cards,
        unknown_ids=tuple(unknown),
        archetype_roster=roster,
        connected=connected,
        staples=staple_sections,
        unmatched_staples=tuple(unmatched),
        synced_at=synced_at,
    )
