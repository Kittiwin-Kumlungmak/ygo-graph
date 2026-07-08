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

Legality validation (deck sizes, per-region copy caps, extra-deck typing) is
T6b and does not live here yet.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

_SECTIONS = {"#main": "main", "#extra": "extra", "!side": "side"}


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
