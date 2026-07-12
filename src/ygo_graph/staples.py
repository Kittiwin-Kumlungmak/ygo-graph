"""Curated staples list — the advisor signal for graph-isolated cards.

Universal staples (hand traps, board breakers, generic extra-deck monsters)
rarely name another card, so they have no mention edges and belong to no
archetype: they are invisible to the graph. This hand-curated list makes them
an explicit advisor signal, always labeled "staple" so a suggestion's origin
is honest (curation, not graph evidence).

Names must match YGOPRODeck card names exactly; `resolve()` reports any that
don't so a typo or a rename surfaces instead of silently vanishing. Region
legality is NOT handled here — the advisor's banlist gate applies to staples
like any other suggestion (e.g. Maxx "C" stays listed but is gated out for
TCG). Edit freely; this is data, not code.
"""

from __future__ import annotations

import sqlite3

# category -> card names (categories render as report sub-sections, in order)
STAPLES: dict[str, tuple[str, ...]] = {
    "hand trap": (
        "Ash Blossom & Joyous Spring",
        "Infinite Impermanence",
        "Effect Veiler",
        "Ghost Ogre & Snow Rabbit",
        "Ghost Belle & Haunted Mansion",
        "Ghost Mourner & Moonlit Chill",
        "Droll & Lock Bird",
        "Nibiru, the Primal Being",
        "D.D. Crow",
        'Maxx "C"',
        "Mulcharmy Fuwalos",
        "Mulcharmy Purulia",
    ),
    "counter / protection": (
        "Called by the Grave",
        "Crossout Designator",
        "Solemn Judgment",
        "Solemn Strike",
        "Forbidden Droplet",
        "Book of Moon",
    ),
    "board breaker / removal": (
        "Lightning Storm",
        "Harpie's Feather Duster",
        "Evenly Matched",
        "Raigeki",
        "Dark Hole",
        "Change of Heart",
        "Triple Tactics Talent",
        "Triple Tactics Thrust",
    ),
    "draw / consistency": (
        "Pot of Prosperity",
        "Pot of Desires",
        "Pot of Extravagance",
    ),
    "floodgate / trap": (
        "Skill Drain",
        "Anti-Spell Fragrance",
        "Dimensional Barrier",
        "Ice Dragon's Prison",
    ),
    "generic extra deck": (
        "Accesscode Talker",
        "I:P Masquerena",
        "S:P Little Knight",
        "Knightmare Phoenix",
        "Knightmare Unicorn",
        "Apollousa, Bow of the Goddess",
        "Underworld Goddess of the Closed World",
        "Baronne de Fleur",
        "Chaos Angel",
    ),
}


def resolve(
    conn: sqlite3.Connection,
    staples: dict[str, tuple[str, ...]] | None = None,
) -> tuple[dict[str, list[sqlite3.Row]], list[str]]:
    """Map staple names to card rows: ({category: [row, ...]}, [unmatched names]).

    Unmatched names are returned, never dropped — a typo or an upstream rename
    should be visible, not a silent hole in the signal.
    """
    staples = STAPLES if staples is None else staples
    resolved: dict[str, list[sqlite3.Row]] = {}
    unmatched: list[str] = []
    for category, names in staples.items():
        rows: list[sqlite3.Row] = []
        for name in names:
            row = conn.execute(
                "SELECT * FROM cards WHERE name = ?", (name,)
            ).fetchone()
            if row is None:
                unmatched.append(name)
            else:
                rows.append(row)
        if rows:
            resolved[category] = rows
    return resolved, unmatched
