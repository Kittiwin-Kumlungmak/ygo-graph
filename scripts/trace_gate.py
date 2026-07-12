"""T8b GATE (throwaway): does the discovery graph produce sensible combo lines
on real decks? Run BEFORE building the production tracer / any frontend.

    python scripts/trace_gate.py data/dracotail.ydk [--region ocg] [--db ...]

A "line" is a 2-3 step verb-narrated path starting at a deck card, introducing
at least one NEW card (not already in the deck). Lines are ranked to prefer
loop closure (ends back at a deck card) and new-card discovery, damped for hub
nodes. This is the instrument the user judges pass/fail with; it is NOT the
production tracer (that is T8c, direction-aware + tested).

Pass criteria (per the eng-review plan): >=5 lines/deck, user judges >=50%
"sensible/playable", every step verb-labeled.
"""

from __future__ import annotations

import argparse
import sys
from collections import defaultdict

sys.path.insert(0, "src")
from ygo_graph import store  # noqa: E402

VERB_PHRASE = {
    "searches": "searches", "summons": "Special Summons", "revives": "revives from GY",
    "discards": "discards", "material": "is material for", "treated_as": "is treated as",
}
_MEMBER_CAP = 20     # don't expand a whole 60-card archetype per step
_HUB_DEGREE = 25     # damp nodes more connected than this (Polymerization-class)


def build(conn):
    names = {r["id"]: r["name"] for r in conn.execute("SELECT id, name FROM cards")}
    arch_of = {r["id"]: r["archetype"] for r in conn.execute("SELECT id, archetype FROM cards")}
    members = defaultdict(list)
    for cid, a in arch_of.items():
        if a:
            members[a].append(cid)
    # verb-classified outgoing steps only (rail is verb-only)
    out = defaultdict(list)   # src -> list of (dst_id, verb, via_archetype_or_None)
    indeg = defaultdict(int)
    for r in conn.execute("SELECT src, dst, verb FROM edges "
                          "WHERE type='mentions' AND verb IS NOT NULL AND dst IS NOT NULL"):
        out[r["src"]].append((r["dst"], r["verb"], None))
        indeg[r["dst"]] += 1
    for r in conn.execute("SELECT src, dst_label, verb FROM edges "
                          "WHERE type='archetype_ref' AND verb IS NOT NULL"):
        for m in members.get(r["dst_label"], [])[:_MEMBER_CAP]:
            out[r["src"]].append((m, r["verb"], r["dst_label"]))
            indeg[m] += 1
    return names, out, indeg


def trace(deck, out, indeg, max_hops=3):
    lines = []
    seen = set()
    for start in deck:
        stack = [(start, [start], [])]  # node, path, edges(verb, via, dst)
        while stack:
            node, path, edges = stack.pop()
            if len(path) > max_hops:
                continue
            for dst, verb, via in out.get(node, []):
                if dst in path:
                    continue
                nedges = edges + [(verb, via, dst)]
                npath = path + [dst]
                if len(nedges) >= 2:  # a line is >=2 steps
                    new_cards = [n for n in npath[1:] if n not in deck]
                    if not new_cards:
                        continue
                    # Dedup by SHAPE: when a step goes via an archetype, collapse
                    # the specific member so "summons a Dracotail card" counts
                    # once, not per-member (the archetype-expansion flood).
                    key = (start,) + tuple(
                        (v, via_) if via_ else (v, d) for (v, via_, d) in nedges)
                    if key in seen:
                        continue
                    seen.add(key)
                    score = (3 if npath[-1] in deck else 0) + 2 * len(new_cards)
                    score -= sum(0.5 for n in npath[1:] if indeg[n] > _HUB_DEGREE)
                    lines.append((score, npath, nedges))
                if len(npath) < max_hops:
                    stack.append((dst, npath, nedges))
    lines.sort(key=lambda x: -x[0])
    return lines


def narrate(names, deck, path, edges):
    parts = []
    for i, (verb, via, dst) in enumerate(edges):
        src_name = names.get(path[i], f"#{path[i]}")
        dst_name = names.get(dst, f"#{dst}")
        star = " ★NEW" if dst not in deck else ""
        obj = f'a "{via}" card ({dst_name}{star})' if via else f'{dst_name}{star}'
        parts.append(f"{src_name} {VERB_PHRASE.get(verb, verb)} {obj}")
    return "  →  ".join(parts)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("deck")
    ap.add_argument("--db", default="ygo-graph.sqlite")
    ap.add_argument("--top", type=int, default=12)
    args = ap.parse_args()

    conn = store.connect(args.db)
    ids = [int(t) for t in open(args.deck).read().split() if t.isdigit()]
    id_map, _ = store.resolve_ids(conn, ids)
    deck = set(id_map.values())
    names, out, indeg = build(conn)
    lines = trace(deck, out, indeg)

    print(f"\n=== {args.deck} — {len(deck)} cards, {len(lines)} combo lines ===\n")
    for score, path, edges in lines[:args.top]:
        loop = " ↺ loops back to deck" if path[-1] in deck else ""
        print(f"[{score:>4.1f}]{loop}\n   {narrate(names, deck, path, edges)}\n")


if __name__ == "__main__":
    main()
