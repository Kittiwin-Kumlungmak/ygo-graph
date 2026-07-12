"""T8c: the discovery tracer — turns the verb graph into explorable neighbors
and narrated combo lines. This is the production engine behind Explore mode.

Two entry points:

  explore(conn, card_id, region)  ->  one hop out of a node: capped, ranked,
      verb-labeled neighbors (archetype refs expanded to their members). Banlist
      status is ATTACHED, never filtered — the telescope must still show a
      Forbidden card you didn't know existed (design principle 5); the client
      badges it and gates only the add button.

  combos(conn, deck_ids, region)  ->  ranked, shape-deduped combo lines starting
      from the deck: 2-3 verb steps introducing >=1 new card, narrated in
      duelist language with correct per-verb direction.

Direction matters (outside-voice finding #4): `src` is the card whose text
quotes `dst`. For most verbs action flows src->dst ("A searches B"). For
`material` the src is an Extra-Deck monster and dst its material, so it reads
"A is Summoned using B"; `material_for` is the opposite ("A is material for B").
`treated_as` is identity, excluded from lines entirely.
"""

from __future__ import annotations

import sqlite3
from collections import defaultdict
from dataclasses import dataclass

from . import store, verbs

MENTIONS = "mentions"
ARCHETYPE_REF = "archetype_ref"
ARCHETYPE_MEMBER = "archetype_member"

# verb -> template(src, dst); {a} = actor card, {b} = target card/label
_PHRASE = {
    verbs.SEARCHES: "{a} searches {b}",
    verbs.SUMMONS: "{a} Special Summons {b}",
    verbs.REVIVES: "{a} revives {b} from the GY",
    verbs.DISCARDS: "{a} discards {b}",
    verbs.MATERIAL: "{a} is Summoned using {b}",
    verbs.MATERIAL_FOR: "{a} is material for {b}",
}
_LINE_VERBS = tuple(_PHRASE)  # treated_as excluded — identity is not an action

_EXPLORE_CAP = 12
_MEMBER_CAP = 24        # don't expand a whole archetype in one hop
_HUB_DEGREE = 25        # Polymerization-class nodes get rank-damped


@dataclass(frozen=True)
class Neighbor:
    card_id: int
    name: str
    card_type: str
    verb: str
    direction: str              # 'out' = this card DOES verb TO neighbor;
                                # 'in'  = neighbor does verb to THIS card
    via_archetype: str | None   # set when reached by expanding an archetype ref
    banlist_status: str | None  # for the chosen region; None = unlimited
    in_deck: bool


@dataclass(frozen=True)
class ExploreResult:
    card_id: int
    neighbors: list[Neighbor]
    total: int                  # before the cap (so the UI can say "+N more")


@dataclass(frozen=True)
class Step:
    actor_id: int
    actor_name: str
    verb: str
    target_id: int
    target_name: str
    target_type: str
    via_archetype: str | None
    target_new: bool            # target is NOT already in the deck
    text: str                   # narrated, direction-correct


@dataclass(frozen=True)
class ComboLine:
    steps: tuple[Step, ...]
    score: float
    loops_to_deck: bool

    def narrate(self) -> str:
        return "  →  ".join(s.text for s in self.steps)


def _region_col(region: str) -> str:
    if region not in store.REGION_COLUMNS:
        raise ValueError(f"unknown region {region!r}; choose from {sorted(store.REGION_COLUMNS)}")
    return store.REGION_COLUMNS[region]


class _Graph:
    """Card + verb adjacency, loaded once per request."""

    def __init__(self, conn: sqlite3.Connection, region_col: str):
        self.conn = conn
        self.region_col = region_col
        self.card = {
            r["id"]: r for r in conn.execute(
                f"SELECT id, name, type, archetype, {region_col} AS status FROM cards")
        }
        self.members: dict[str, list[int]] = defaultdict(list)
        for cid, row in self.card.items():
            if row["archetype"]:
                self.members[row["archetype"]].append(cid)
        # out[a]  = (b, verb, via): a DOES verb to b (combo lines walk this way)
        # into[b] = (a, verb, via): a does verb to b (inbound, for explore)
        self.out: dict[int, list[tuple[int, str, str | None]]] = defaultdict(list)
        self.into: dict[int, list[tuple[int, str, str | None]]] = defaultdict(list)
        self.indeg: dict[int, int] = defaultdict(int)
        for r in conn.execute(
            "SELECT src, dst, verb FROM edges "
            "WHERE type=? AND verb IS NOT NULL AND dst IS NOT NULL", (MENTIONS,)
        ):
            if r["verb"] in _PHRASE:
                self.out[r["src"]].append((r["dst"], r["verb"], None))
                self.into[r["dst"]].append((r["src"], r["verb"], None))
                self.indeg[r["dst"]] += 1
        for r in conn.execute(
            "SELECT src, dst_label, verb FROM edges WHERE type=? AND verb IS NOT NULL",
            (ARCHETYPE_REF,)
        ):
            if r["verb"] not in _PHRASE:
                continue
            for m in self.members.get(r["dst_label"], [])[:_MEMBER_CAP]:
                self.out[r["src"]].append((m, r["verb"], r["dst_label"]))
                self.into[m].append((r["src"], r["verb"], r["dst_label"]))
                self.indeg[m] += 1

    def neighbors(self, node: int) -> list[tuple[int, str, str | None]]:
        """Outbound only — what `node` DOES (combo lines walk forward)."""
        return self.out.get(node, [])


def explore(conn, card_id, region="ocg", limit=_EXPLORE_CAP) -> ExploreResult:
    """One hop out AND in: what this card does, and what does something to it.

    Both directions matter — a searcher's story is outbound, a vanilla payoff's
    (e.g. Blue-Eyes White Dragon) is entirely inbound (who searches/summons it).
    """
    g = _Graph(conn, _region_col(region))
    # dedup on (neighbor, verb, direction); rank rarer (hub-damped) first
    best: dict[tuple[int, str, str], str | None] = {}
    for other, verb, via in g.out.get(card_id, []):
        best.setdefault((other, verb, "out"), via)
    for other, verb, via in g.into.get(card_id, []):
        best.setdefault((other, verb, "in"), via)
    ranked = sorted(best.items(), key=lambda kv: (g.indeg[kv[0][0]] > _HUB_DEGREE,
                                                  g.indeg[kv[0][0]]))
    neighbors = []
    for (other, verb, direction), via in ranked[:limit]:
        row = g.card.get(other)
        if row is None:
            continue
        neighbors.append(Neighbor(
            card_id=other, name=row["name"], card_type=row["type"] or "", verb=verb,
            direction=direction, via_archetype=via, banlist_status=row["status"],
            in_deck=False,
        ))
    return ExploreResult(card_id=card_id, neighbors=neighbors, total=len(best))


def _step(g: _Graph, actor: int, dst: int, verb: str, via: str | None,
          deck: set[int]) -> Step:
    a, b = g.card[actor], g.card[dst]
    b_name = b["name"]
    label = f'a "{via}" card ({b_name})' if via else b_name
    text = _PHRASE[verb].format(a=a["name"], b=label)
    return Step(
        actor_id=actor, actor_name=a["name"], verb=verb, target_id=dst,
        target_name=b_name, target_type=b["type"] or "", via_archetype=via,
        target_new=dst not in deck, text=text,
    )


def combos(conn, deck_ids, region="ocg", max_hops=3, top=40) -> list[ComboLine]:
    g = _Graph(conn, _region_col(region))
    id_map, _ = store.resolve_ids(conn, list(dict.fromkeys(deck_ids)))
    deck = set(id_map.values())

    lines: list[ComboLine] = []
    seen: set = set()
    for start in deck:
        stack = [(start, (start,), ())]  # node, path, steps
        while stack:
            node, path, steps = stack.pop()
            for dst, verb, via in g.neighbors(node):
                if dst in path or dst not in g.card:
                    continue
                step = _step(g, node, dst, verb, via, deck)
                nsteps = steps + (step,)
                npath = path + (dst,)
                if len(nsteps) >= 2:
                    new_cards = [n for n in npath[1:] if n not in deck]
                    if new_cards:
                        # dedup by SHAPE (archetype collapses its members)
                        shape = (start,) + tuple(
                            (s.verb, s.via_archetype or s.target_id) for s in nsteps)
                        if shape not in seen:
                            seen.add(shape)
                            score = (3.0 if npath[-1] in deck else 0.0) + 2.0 * len(new_cards)
                            score -= sum(0.5 for n in npath[1:] if g.indeg[n] > _HUB_DEGREE)
                            lines.append(ComboLine(
                                steps=nsteps, score=score, loops_to_deck=npath[-1] in deck))
                if len(npath) < max_hops:
                    stack.append((dst, npath, nsteps))
    lines.sort(key=lambda ln: -ln.score)
    return lines[:top]
