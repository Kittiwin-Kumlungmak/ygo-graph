"""Deck I/O — the .ydk format used by EDOPro / YGO Omega / YGOPRODeck.

Format:

    #created by ...      <- optional comment lines
    #main
    89631139             <- one passcode per line, duplicates = copies
    ...
    #extra
    ...
    !side
    ...

Parsing is deliberately forgiving (real exported files carry comments, blank
lines, CRLF, stray whitespace): junk lines are *skipped and reported*, never
fatal. Serialization writes the canonical three-section layout so a
parse -> serialize round-trip is stable.

Legality (`validate`) covers the structural rules a builder must never get
wrong: section sizes (main 40-60, extra <=15, side <=15), per-region banlist
copy caps (Forbidden=0 / Limited=1 / Semi-Limited=2 / else 3, counted across
main+extra+side by CANONICAL card id, so alt-art copies can't dodge the cap),
zone typing (Fusion/Synchro/Xyz/Link belong in extra, everything else in
main/side), and non-playable card types (Tokens, Skill Cards).

Freshness caveat: banlist status is as of the last `sync` — surfaced by
callers, not silently assumed.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
import sqlite3

from . import store

_SECTIONS = {"#main": "main", "#extra": "extra", "!side": "side"}

# cards.type substrings that mean "this monster lives in the Extra Deck"
_EXTRA_MARKERS = ("fusion", "synchro", "xyz", "link")
# cards.type substrings that mean "not a playable deck card at all"
_UNPLAYABLE_MARKERS = ("token", "skill")

_COPY_CAPS = {"Forbidden": 0, "Limited": 1, "Semi-Limited": 2, None: 3}


@dataclass
class Deck:
    main: list[int] = field(default_factory=list)
    extra: list[int] = field(default_factory=list)
    side: list[int] = field(default_factory=list)
    skipped_lines: list[str] = field(default_factory=list)  # junk we tolerated

    @property
    def all_ids(self) -> list[int]:
        return self.main + self.extra + self.side


def parse_ydk(text: str) -> Deck:
    """Parse .ydk text. Unparseable lines are recorded, not fatal."""
    deck = Deck()
    section: list[int] | None = None
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        key = _SECTIONS.get(line.lower())
        if key is not None:
            section = getattr(deck, key)
            continue
        if line.startswith("#") or line.startswith("!"):
            continue  # comments ("#created by ...") / unknown markers
        if section is not None and line.isdigit():
            section.append(int(line))
        else:
            deck.skipped_lines.append(raw_line)
    return deck


def load_ydk(path: str | Path) -> Deck:
    return parse_ydk(Path(path).read_text(encoding="utf-8"))


def serialize_ydk(deck: Deck) -> str:
    lines = ["#main"]
    lines += [str(i) for i in deck.main]
    lines.append("#extra")
    lines += [str(i) for i in deck.extra]
    lines.append("!side")
    lines += [str(i) for i in deck.side]
    return "\n".join(lines) + "\n"


# --- legality validation (T6b) ---------------------------------------------

@dataclass(frozen=True)
class Issue:
    code: str      # machine-checkable category, see validate()
    message: str   # human-readable, names the card where applicable


@dataclass(frozen=True)
class ValidationResult:
    legal: bool
    issues: tuple[Issue, ...]

    def summary(self) -> str:
        if self.legal:
            return "deck is legal"
        lines = [f"deck is ILLEGAL — {len(self.issues)} issue(s):"]
        lines += [f"  [{i.code}] {i.message}" for i in self.issues]
        return "\n".join(lines)


def _is_extra_type(card_type: str) -> bool:
    t = card_type.lower()
    return any(m in t for m in _EXTRA_MARKERS)


def _is_unplayable(card_type: str) -> bool:
    t = card_type.lower()
    return any(m in t for m in _UNPLAYABLE_MARKERS)


def validate(conn: sqlite3.Connection, deck: Deck, region: str = "tcg") -> ValidationResult:
    """Structural + banlist legality for one region. Issue codes:

    main_size / extra_size / side_size — section size out of bounds
    copy_cap       — more copies (across all sections, by canonical id)
                     than the region's banlist allows
    extra_in_main  — Extra Deck monster placed in main/side
    main_in_extra  — non-Extra card placed in extra
    unplayable     — Token / Skill Card in the deck
    unknown_id     — passcode not resolvable to any card
    """
    if region not in store.REGION_COLUMNS:
        raise ValueError(f"unknown region {region!r}; choose from {sorted(store.REGION_COLUMNS)}")
    region_col = store.REGION_COLUMNS[region]
    issues: list[Issue] = []

    if not 40 <= len(deck.main) <= 60:
        issues.append(Issue("main_size", f"main deck has {len(deck.main)} cards (must be 40-60)"))
    if len(deck.extra) > 15:
        issues.append(Issue("extra_size", f"extra deck has {len(deck.extra)} cards (max 15)"))
    if len(deck.side) > 15:
        issues.append(Issue("side_size", f"side deck has {len(deck.side)} cards (max 15)"))

    id_map, unknown = store.resolve_ids(conn, list(dict.fromkeys(deck.all_ids)))
    for i in unknown:
        issues.append(Issue("unknown_id", f"passcode {i} not found in the card database"))

    rows = {
        cid: conn.execute(
            f"SELECT name, type, {region_col} AS status FROM cards WHERE id = ?", (cid,)
        ).fetchone()
        for cid in set(id_map.values())
    }

    # copy caps: count by canonical id across every section (alt arts collapse)
    counts = Counter(id_map[i] for i in deck.all_ids if i in id_map)
    for cid, n in counts.items():
        row = rows[cid]
        cap = _COPY_CAPS.get(row["status"], 3)
        if n > cap:
            label = row["status"] or "Unlimited"
            issues.append(Issue(
                "copy_cap",
                f'{n}x "{row["name"]}" exceeds the {region.upper()} limit of {cap} ({label})',
            ))

    # zone typing + unplayable types
    for section, ids, must_be_extra in (("main", deck.main, False),
                                        ("extra", deck.extra, True),
                                        ("side", deck.side, False)):
        for i in ids:
            cid = id_map.get(i)
            if cid is None:
                continue
            row = rows[cid]
            if _is_unplayable(row["type"] or ""):
                issues.append(Issue("unplayable",
                                    f'"{row["name"]}" ({row["type"]}) is not a playable deck card'))
            elif must_be_extra and not _is_extra_type(row["type"] or ""):
                issues.append(Issue("main_in_extra",
                                    f'"{row["name"]}" does not belong in the extra deck'))
            elif not must_be_extra and _is_extra_type(row["type"] or ""):
                issues.append(Issue("extra_in_main",
                                    f'"{row["name"]}" is an Extra Deck monster (found in {section})'))

    # de-dup identical messages (a 3x unplayable card would otherwise repeat)
    seen: set[tuple[str, str]] = set()
    unique = [i for i in issues if (k := (i.code, i.message)) not in seen and not seen.add(k)]
    return ValidationResult(legal=not unique, issues=tuple(unique))
