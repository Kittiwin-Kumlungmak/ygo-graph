"""T6a: static HTML advise-report — the dogfood validation gate.

One self-contained HTML file per deck: every suggestion with its image, card
text, reason(s), and score, so suggestion quality is judged with full context
(eng-review decision: a bare terminal list of names is a false gate).

Images are referenced from the local self-hosted mirror (`images/small/`),
resolved relative to wherever the report is opened; a missing image hides
itself rather than showing a broken tile.
"""

from __future__ import annotations

import html
import json
import sqlite3
from datetime import date

from .advise import AdviseResult, Suggestion

_CSS = """
:root{--bg:#fff;--surface:#f6f5f1;--text:#1a1a18;--muted:#6b6a63;--border:#e3e1d9;
--chip:#EEEDFE;--chip-text:#26215C;--staple:#E1F5EE;--staple-text:#04342C;
--warn:#FEE7C8;--warn-text:#653D10;}
@media(prefers-color-scheme:dark){:root{--bg:#262624;--surface:#302f2c;--text:#f2f1ec;
--muted:#b0afa6;--border:#45443f;--chip:#3C3489;--chip-text:#CECBF6;
--staple:#085041;--staple-text:#9FE1CB;--warn:#653D10;--warn-text:#FEE7C8;}}
*{box-sizing:border-box}body{font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",
Roboto,Helvetica,Arial,sans-serif;background:var(--bg);color:var(--text);line-height:1.5;
max-width:900px;margin:0 auto;padding:2rem 1.25rem 4rem}
h1{font-size:22px;font-weight:500;margin:0 0 2px}h2{font-size:17px;font-weight:500;margin:2rem 0 .5rem}
.sub{color:var(--muted);font-size:13.5px;margin:0 0 1.25rem}
.deck{display:flex;flex-wrap:wrap;gap:6px;margin:.75rem 0 0}
.deck img{width:54px;border-radius:4px;display:block}
.row{display:flex;gap:12px;padding:10px 12px;border:0.5px solid var(--border);
border-radius:10px;margin-bottom:8px;background:var(--surface);align-items:flex-start}
.row img{width:72px;border-radius:5px;flex-shrink:0}
.row .body{flex:1;min-width:0}.nm{font-weight:600;font-size:14.5px}
.meta{color:var(--muted);font-size:12px;margin:1px 0 4px}
.desc{font-size:12.5px;color:var(--muted);margin:4px 0 6px;line-height:1.45}
.score{font-size:18px;font-weight:600;min-width:44px;text-align:right}
.badge{display:inline-block;font-size:11px;padding:1px 8px;border-radius:20px;margin-right:4px}
.b-reason{background:var(--chip);color:var(--chip-text)}
.b-staple{background:var(--staple);color:var(--staple-text)}
.b-ban{background:var(--warn);color:var(--warn-text)}
details{margin:.4rem 0}summary{cursor:pointer;font-size:14px;color:var(--muted)}
.empty{color:var(--muted);font-size:13.5px}
.warnbox{background:var(--warn);color:var(--warn-text);border-radius:8px;
padding:8px 12px;font-size:12.5px;margin:.75rem 0}
"""


def _desc_of(conn: sqlite3.Connection, card_id: int) -> str:
    row = conn.execute("SELECT desc FROM cards WHERE id=?", (card_id,)).fetchone()
    return row["desc"] or "" if row else ""


def _img(card_id: int, images_dir: str, small: bool = False) -> str:
    return (f'<img src="{images_dir}/small/{card_id}.jpg" loading="lazy" '
            'onerror="this.style.display=\'none\'" alt="">')


def _row(s: Suggestion, conn: sqlite3.Connection, images_dir: str,
         staple: bool = False, show_score: bool = True) -> str:
    badges = "".join(
        f'<span class="badge {"b-staple" if staple else "b-reason"}">{html.escape(r)}</span>'
        for r in s.reasons[:4]
    )
    if len(s.reasons) > 4:
        badges += f'<span class="badge b-reason">+{len(s.reasons) - 4} more</span>'
    if s.banlist_status:
        badges += f'<span class="badge b-ban">{html.escape(s.banlist_status)}</span>'
    desc = html.escape(_desc_of(conn, s.card_id))
    meta_bits = [s.card_type]
    if s.archetype:
        meta_bits.append(s.archetype)
    if s.tcg_date:
        meta_bits.append(f"TCG {s.tcg_date}")
    meta_bits.append(f"{s.views:,} views")
    score_html = f'<div class="score">{s.score:g}</div>' if show_score else ""
    return (
        f'<div class="row">{_img(s.card_id, images_dir)}'
        f'<div class="body"><div class="nm">{html.escape(s.name)}</div>'
        f'<div class="meta">{html.escape(" · ".join(meta_bits))}</div>'
        f'<div>{badges}</div>'
        f'<div class="desc">{desc}</div></div>{score_html}</div>'
    )


def render_html(result: AdviseResult, conn: sqlite3.Connection,
                deck_name: str, images_dir: str = "images") -> str:
    parts = [
        "<!DOCTYPE html><html><head><meta charset='utf-8'>",
        "<meta name='viewport' content='width=device-width, initial-scale=1'>",
        f"<title>advise — {html.escape(deck_name)}</title><style>{_CSS}</style></head><body>",
        f"<h1>Advisor report — {html.escape(deck_name)}</h1>",
        f"<p class='sub'>region: {result.region.upper()}"
        + (f" · banlist as of sync {result.synced_at}" if result.synced_at else "")
        + f" · generated {date.today().isoformat()}"
        + " · synergy = named mentions + archetype + curated staples (not a meta oracle)</p>",
    ]

    if result.unknown_ids:
        ids = ", ".join(str(i) for i in result.unknown_ids)
        parts.append(f"<div class='warnbox'>unresolved passcodes (not in DB): {ids}</div>")
    if result.unmatched_staples:
        names = ", ".join(html.escape(n) for n in result.unmatched_staples)
        parts.append(f"<div class='warnbox'>staples list names not found in DB: {names}</div>")

    parts.append(f"<h2>Your deck ({len(result.deck_cards)})</h2><div class='deck'>")
    parts += [_img(cid, images_dir, small=True) for cid, _ in result.deck_cards]
    parts.append("</div>")

    parts.append(f"<h2>Connected cards ({len(result.connected)})</h2>")
    if result.connected:
        parts += [_row(s, conn, images_dir) for s in result.connected]
    else:
        parts.append("<p class='empty'>No mention-connected cards found. "
                     "Generic/staple-heavy decks are expected to look like this.</p>")

    parts.append("<h2>Archetype roster</h2>")
    if result.archetype_roster:
        for arch, members in result.archetype_roster.items():
            parts.append(f"<details><summary>{html.escape(arch)} ({len(members)})</summary>")
            parts += [_row(s, conn, images_dir, show_score=False) for s in members]
            parts.append("</details>")
    else:
        parts.append("<p class='empty'>No archetypes detected in this deck.</p>")

    staple_total = sum(len(v) for v in result.staples.values())
    parts.append(f"<h2>Staples ({staple_total}) — curated, not graph-derived</h2>")
    for category, entries in result.staples.items():
        parts.append(f"<details><summary>{html.escape(category)} ({len(entries)})</summary>")
        parts += [_row(s, conn, images_dir, staple=True, show_score=False) for s in entries]
        parts.append("</details>")

    parts.append("</body></html>")
    return "".join(parts)
