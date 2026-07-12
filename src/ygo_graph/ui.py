"""T6d: the deck-builder UI — server-rendered htmx fragments.

Zero-build frontend (eng review): htmx is vendored at static/htmx.min.js, all
HTML is rendered here, and `serve.py` stays a thin router. No Node, no bundler
— `pip install` + `ygo-graph serve` is the whole toolchain.

State model: the deck lives in the DOM as hidden inputs inside `#deck-form`
(one input per copy, zones = field names main/extra/side). Every interaction
(add / remove / region change / import / clear) posts the WHOLE form to
`/ui/deck`, which re-renders the builder — deck zones, live legality, and the
advisor panel — in one swap. The server holds no session state; refresh-safe
and trivially correct.

    search / advisor "+" ──POST /ui/deck (form + add=id)──▶ render_builder()
    zone tile click      ──POST /ui/deck (form + remove=id)─▶      │
    .ydk file picked     ──POST /ui/import (multipart)──────▶      │
                                                    #builder ◀─────┘
"""

from __future__ import annotations

import html
import sqlite3

from . import advise as advise_mod
from . import deck as deck_mod
from . import store

MAX_CONNECTED_SHOWN = 30

_CSS = """
:root{--bg:#fff;--surface:#f6f5f1;--surface2:#efeee8;--text:#1a1a18;--muted:#6b6a63;
--border:#e3e1d9;--chip:#EEEDFE;--chip-text:#26215C;--staple:#E1F5EE;--staple-text:#04342C;
--ok:#C0DD97;--ok-text:#2A4C0F;--bad:#FBC0C0;--bad-text:#750E0C;--accent:#185FA5;}
@media(prefers-color-scheme:dark){:root{--bg:#262624;--surface:#302f2c;--surface2:#37362f;
--text:#f2f1ec;--muted:#b0afa6;--border:#45443f;--chip:#3C3489;--chip-text:#CECBF6;
--staple:#085041;--staple-text:#9FE1CB;--ok:#3B6D11;--ok-text:#D5E8BB;--bad:#8F1B1B;
--bad-text:#FBD3D3;--accent:#85B7EB;}}
*{box-sizing:border-box}
body{font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif;
background:var(--bg);color:var(--text);margin:0;line-height:1.45}
header{padding:12px 18px;border-bottom:0.5px solid var(--border);display:flex;gap:10px;align-items:baseline}
header h1{font-size:16px;font-weight:600;margin:0}header .sub{color:var(--muted);font-size:12px}
.cols{display:flex;gap:0;align-items:stretch;min-height:calc(100vh - 49px)}
#search-col{width:320px;flex-shrink:0;border-right:0.5px solid var(--border);padding:12px;
overflow-y:auto;max-height:calc(100vh - 49px);position:sticky;top:0}
#builder-col{flex:1;padding:14px 18px;min-width:0}
input[type=search]{width:100%;font-size:14px;padding:8px 10px;border-radius:8px;
border:0.5px solid var(--border);background:var(--surface);color:var(--text)}
.srow{display:flex;gap:8px;padding:6px;border-radius:8px;align-items:center;font-size:12.5px}
.srow:hover{background:var(--surface)}
.srow img{width:38px;border-radius:3px;flex-shrink:0}
.srow .nm{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.srow .meta{color:var(--muted);font-size:11px;display:block}
button{font-size:11.5px;padding:3px 8px;border-radius:6px;border:0.5px solid var(--border);
background:var(--surface);color:var(--text);cursor:pointer;font-family:inherit}
button:hover{background:var(--surface2)}
.toolbar{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-bottom:10px}
.toolbar select,.toolbar input[type=file]{font-size:12.5px;padding:4px 6px;border-radius:6px;
border:0.5px solid var(--border);background:var(--surface);color:var(--text)}
.legality{padding:8px 12px;border-radius:8px;font-size:12.5px;margin-bottom:12px}
.legality.ok{background:var(--ok);color:var(--ok-text)}
.legality.bad{background:var(--bad);color:var(--bad-text)}
.legality ul{margin:4px 0 0;padding-left:18px}
h2{font-size:13px;font-weight:600;margin:14px 0 6px;color:var(--muted);text-transform:uppercase;letter-spacing:.03em}
.zone{display:flex;flex-wrap:wrap;gap:4px;min-height:46px;background:var(--surface);
border-radius:8px;padding:6px;border:0.5px dashed var(--border)}
.zone .tile{padding:0;border:none;background:none;cursor:pointer;position:relative}
.zone .tile img{width:44px;border-radius:3px;display:block}
.zone .tile:hover img{outline:2px solid var(--bad);outline-offset:-2px}
.hint{color:var(--muted);font-size:12px;align-self:center;padding-left:6px}
.badge{display:inline-block;font-size:10.5px;padding:1px 7px;border-radius:20px;margin-right:3px}
.b-reason{background:var(--chip);color:var(--chip-text)}
.b-staple{background:var(--staple);color:var(--staple-text)}
.b-ban{background:var(--bad);color:var(--bad-text)}
.score{font-weight:600;font-size:13px;min-width:30px;text-align:right;color:var(--accent)}
details{margin:6px 0}summary{cursor:pointer;font-size:12.5px;color:var(--muted)}
#advisor{margin-top:6px}
.htmx-request{opacity:.6}
"""


def _e(s: object) -> str:
    return html.escape(str(s))


def _img(card_id: int) -> str:
    return (f'<img src="/images/small/{card_id}.jpg" loading="lazy" '
            'onerror="this.style.visibility=\'hidden\'" alt="">')


def _add_buttons(card_id: int) -> str:
    return (
        f'<button hx-post="/ui/deck" hx-vals=\'{{"add": {card_id}, "add_zone": "auto"}}\' '
        'hx-include="#deck-form" hx-target="#builder" title="Add to deck">+</button>'
        f'<button hx-post="/ui/deck" hx-vals=\'{{"add": {card_id}, "add_zone": "side"}}\' '
        'hx-include="#deck-form" hx-target="#builder" title="Add to side">side</button>'
    )


def render_search_results(rows: list[sqlite3.Row], region_col: str) -> str:
    if not rows:
        return '<p class="hint">no matches</p>'
    out = []
    for r in rows:
        status = r[region_col]
        ban = f'<span class="badge b-ban">{_e(status)}</span>' if status else ""
        meta = " · ".join(x for x in (r["type"], r["archetype"]) if x)
        out.append(
            f'<div class="srow">{_img(r["id"])}'
            f'<span class="nm" title="{_e(r["name"])}">{_e(r["name"])}{ban}'
            f'<span class="meta">{_e(meta)}</span></span>'
            f"{_add_buttons(r['id'])}</div>"
        )
    return "".join(out)


def _zone_tiles(ids: list[int], zone: str, names: dict[int, str]) -> str:
    if not ids:
        return f'<span class="hint">empty — add cards from search or the advisor</span>' \
            if zone == "main" else '<span class="hint">empty</span>'
    tiles = []
    for i in ids:
        nm = names.get(i, f"unknown ({i})")
        tiles.append(
            f'<button type="button" class="tile" title="{_e(nm)} — click to remove" '
            f'hx-post="/ui/deck" hx-vals=\'{{"remove": {i}, "remove_zone": "{zone}"}}\' '
            f'hx-include="#deck-form" hx-target="#builder">{_img(i)}</button>'
        )
    return "".join(tiles)


def _advisor_row(s: advise_mod.Suggestion, staple: bool = False, score: bool = True) -> str:
    cls = "b-staple" if staple else "b-reason"
    badges = "".join(f'<span class="badge {cls}">{_e(r)}</span>' for r in s.reasons[:2])
    if len(s.reasons) > 2:
        badges += f'<span class="badge {cls}">+{len(s.reasons) - 2}</span>'
    if s.banlist_status:
        badges += f'<span class="badge b-ban">{_e(s.banlist_status)}</span>'
    score_html = f'<span class="score">{s.score:g}</span>' if score else ""
    return (
        f'<div class="srow">{_img(s.card_id)}'
        f'<span class="nm" title="{_e(s.name)}">{_e(s.name)}<span class="meta">{badges}</span></span>'
        f"{score_html}{_add_buttons(s.card_id)}</div>"
    )


def _advisor_panel(result: advise_mod.AdviseResult) -> str:
    parts = ['<div id="advisor">']
    if not result.deck_cards:
        parts.append('<p class="hint">add cards to see suggestions</p></div>')
        return "".join(parts)

    parts.append(f"<h2>Connected cards ({len(result.connected)})</h2>")
    if result.connected:
        parts += [_advisor_row(s) for s in result.connected[:MAX_CONNECTED_SHOWN]]
        if len(result.connected) > MAX_CONNECTED_SHOWN:
            parts.append(f'<p class="hint">…and {len(result.connected) - MAX_CONNECTED_SHOWN} more '
                         '(export an advise report for the full list)</p>')
    else:
        parts.append('<p class="hint">no mention-connected cards for this deck</p>')

    for arch, members in result.archetype_roster.items():
        parts.append(f'<details><summary>{_e(arch)} roster ({len(members)})</summary>')
        parts += [_advisor_row(s, score=False) for s in members]
        parts.append("</details>")

    staple_total = sum(len(v) for v in result.staples.values())
    parts.append(f'<details><summary>staples ({staple_total}) — curated, not graph-derived</summary>')
    for category, entries in result.staples.items():
        parts.append(f'<p class="hint" style="margin:6px 0 2px">{_e(category)}</p>')
        parts += [_advisor_row(s, staple=True, score=False) for s in entries]
    parts.append("</details></div>")
    return "".join(parts)


def render_builder(conn: sqlite3.Connection, deck: deck_mod.Deck, region: str) -> str:
    """The full right-hand panel: form state + zones + legality + advisor."""
    validation = deck_mod.validate(conn, deck, region=region)
    result = advise_mod.advise_conn(conn, deck.all_ids, region=region)
    names: dict[int, str] = {}
    for i in set(deck.all_ids):
        row = conn.execute(
            "SELECT c.name FROM cards c WHERE c.id = ? "
            "UNION SELECT c.name FROM cards c, json_each(c.raw_json,'$.card_images') je "
            "WHERE je.value ->> '$.id' = ?", (i, i),
        ).fetchone()
        if row:
            names[i] = row["name"]

    state = "".join(
        f'<input type="hidden" name="{zone}" value="{i}">'
        for zone, ids in (("main", deck.main), ("extra", deck.extra), ("side", deck.side))
        for i in ids
    )
    sync_note = f" · banlist as of sync {result.synced_at}" if result.synced_at else ""

    if validation.legal:
        legality = '<div class="legality ok">deck is legal' + sync_note + "</div>"
    else:
        items = "".join(f"<li>{_e(i.message)}</li>" for i in validation.issues)
        legality = (f'<div class="legality bad">{len(validation.issues)} issue(s)'
                    f"{sync_note}<ul>{items}</ul></div>")

    regions = "".join(
        f'<option value="{r}"{" selected" if r == region else ""}>{r.upper()}</option>'
        for r in sorted(store.REGION_COLUMNS)
    )
    return f"""
<form id="deck-form" enctype="multipart/form-data">
{state}
<div class="toolbar">
  <select name="region" hx-post="/ui/deck" hx-include="#deck-form" hx-target="#builder">{regions}</select>
  <input type="file" name="ydk_file" accept=".ydk" title="Import .ydk"
    hx-post="/ui/import" hx-include="#deck-form" hx-target="#builder" hx-encoding="multipart/form-data">
  <button formaction="/ui/export" formmethod="post">export .ydk</button>
  <button hx-post="/ui/deck" hx-vals='{{"clear": 1}}' hx-include="#deck-form"
    hx-target="#builder" hx-confirm="Clear the whole deck?">clear</button>
</div>
{legality}
<h2>Main ({len(deck.main)})</h2><div class="zone">{_zone_tiles(deck.main, "main", names)}</div>
<h2>Extra ({len(deck.extra)})</h2><div class="zone">{_zone_tiles(deck.extra, "extra", names)}</div>
<h2>Side ({len(deck.side)})</h2><div class="zone">{_zone_tiles(deck.side, "side", names)}</div>
{_advisor_panel(result)}
</form>"""


def render_page(builder_html: str) -> str:
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>ygo-graph deck builder</title>
<script src="/static/htmx.min.js"></script>
<style>{_CSS}</style></head>
<body>
<header><h1>ygo-graph deck builder</h1>
<span class="sub">synergy = named mentions + archetype + curated staples · not a meta oracle</span></header>
<div class="cols">
  <div id="search-col">
    <input type="search" name="q" placeholder="Search cards…" autocomplete="off"
      hx-get="/ui/search" hx-trigger="input changed delay:250ms" hx-target="#search-results"
      hx-include="#deck-form">
    <div id="search-results"><p class="hint">type to search 14k cards</p></div>
  </div>
  <div id="builder-col"><div id="builder">{builder_html}</div></div>
</div>
</body></html>"""
