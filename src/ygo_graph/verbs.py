"""T8a: verb classification for mention / archetype-ref edges.

The discovery graph's edges must say what a card DOES, not "mentions". This
classifies the relationship a quoted span expresses, from the SENTENCE the span
sits in (Yu-Gi-Oh text is sentence-structured PSCT — fixed character windows
bleed across adjacent effects, which is where most misclassification comes from,
so we scope to the sentence/line containing the span).

Returns one of the VERBS, or None when nothing classifies (rendered as an
unlabeled edge; never narrated in a combo rail).

Within one span's sentence, precedence is (first match wins):

    treated_as   identity text ("name is treated as X") — must NOT read as an
                 action; poisons narration otherwise (e.g. Umi's huge in-degree).
    material     Extra-Deck first-line material list, or "as material" wording.
                 The action flows dst->src for these (you USE the material) — the
                 tracer applies that orientation; classification only tags it.
    (negation)   a clause carrying cannot / except / can only -> None. Better to
                 drop than mislabel "Cannot be Special Summoned except..." as a
                 summon.
    revives      Special Summon ... from the GY/Graveyard (more specific — beats
                 plain summon).
    summons      Special Summon / Summon.
    searches     add ... from ... Deck ... to ... hand.
    discards     discard.

When the SAME (src -> target) pair is expressed by multiple occurrences with
different verbs, the caller keeps the most useful one via `best_verb` (actions
preferred over material/identity).
"""

from __future__ import annotations

import re

SEARCHES = "searches"
SUMMONS = "summons"
REVIVES = "revives"
DISCARDS = "discards"
MATERIAL = "material"          # src (extra-deck) is SUMMONED USING dst (its material)
MATERIAL_FOR = "material_for"  # src is USED AS material to make dst — opposite arrow
TREATED_AS = "treated_as"

VERBS = (SEARCHES, SUMMONS, REVIVES, DISCARDS, MATERIAL, MATERIAL_FOR, TREATED_AS)

# Across occurrences of one pair, prefer the most narration-useful verb.
# (searches/summon/revive are the discovery money-verbs; identity is least useful.)
_RANK = {SEARCHES: 0, SUMMONS: 1, REVIVES: 2, DISCARDS: 3,
         MATERIAL: 4, MATERIAL_FOR: 5, TREATED_AS: 6}

_NEGATION = ("cannot", "except", "can only")
_CLAUSE_SPLIT = re.compile(r"[,;:]")
_SUMMON_FROM_GY = re.compile(r"special summon.*?from[^.]*?(gy|graveyard|banish)")


def _sentence_bounds(text: str, start: int, end: int) -> tuple[int, int]:
    """[lo, hi) of the sentence/line containing text[start:end]."""
    lo = 0
    for b in (". ", "\n", "\r"):
        p = text.rfind(b, 0, start)
        if p != -1:
            lo = max(lo, p + len(b))
    hi = len(text)
    for b in (". ", "\n", "\r"):
        p = text.find(b, end)
        if p != -1:
            hi = min(hi, p)
    return lo, hi


def classify(text: str, start: int, end: int, is_extra: bool = False) -> str | None:
    """Classify the verb for a quoted span at text[start:end].

    `start` is the opening-quote index, `end` the index after the closing quote.
    `is_extra` = the SOURCE card is an Extra-Deck monster (enables first-line
    material detection).
    """
    lo, hi = _sentence_bounds(text, start, end)
    sentence = text[lo:hi]
    low = sentence.lower()
    pre = text[lo:start].rstrip().lower()  # text of this sentence before the span

    # 1. identity — span is what something's name "is treated as / becomes"
    if pre.endswith("treated as") or pre.endswith("becomes"):
        return TREATED_AS

    # 2. material — two opposite orientations, disambiguated by context:
    #    first line of an Extra-Deck monster = its material list (made FROM dst);
    #    "as material" in effect text = src is used to MAKE dst.
    if is_extra and lo == 0:
        return MATERIAL
    if "material" in low:
        return MATERIAL_FOR

    # 3. negation guard — scope to the clause the span sits in
    clause_start = lo
    for m in _CLAUSE_SPLIT.finditer(text, lo, start):
        clause_start = m.end()
    clause = text[clause_start:start].lower()
    if any(neg in clause for neg in _NEGATION):
        return None

    # 4-7. action verbs, most-specific first
    if _SUMMON_FROM_GY.search(low):
        return REVIVES
    if "special summon" in low or re.search(r"\bsummon", low):
        return SUMMONS
    if "add" in low and "deck" in low and "hand" in low:
        return SEARCHES
    if "discard" in low:
        return DISCARDS
    return None


def best_verb(verbs: list[str | None]) -> str | None:
    """Pick the most narration-useful verb among a pair's occurrences."""
    present = [v for v in verbs if v is not None]
    if not present:
        return None
    return min(present, key=lambda v: _RANK[v])
