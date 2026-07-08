"""T6c: `ygo-graph serve` — a THIN FastAPI layer over the library.

Architecture rule (eng review): no logic lives here. Search, advising, and
legality are library calls (`advise.py`, `deck.py`, `store.py`); this module
is adapters only — request parsing, JSON shaping, image file serving. That
keeps one source of truth and makes the API a stable contract for every
future client (htmx dogfood UI now; Next.js web + React Native later).

    request ──▶ FastAPI endpoint ──▶ library call ──▶ dataclass ──▶ JSON

Images: GET /images/{variant}/{art_id}.jpg serves the local mirror, with the
documented cropped→full fallback (196 cards have no cropped variant on the
source CDN; every card has full, so no client ever sees a broken tile).
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import asdict
from pathlib import Path
from typing import Iterator, Literal

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel, Field

from . import advise as advise_mod
from . import deck as deck_mod
from . import store

DEFAULT_DB = "./ygo-graph.sqlite"
DEFAULT_IMAGES = "./images"

_CARD_FIELDS = ("id", "name", "type", "race", "attribute", "level",
                "archetype", "desc", "banlist_tcg", "banlist_ocg")

_SHELL = """<!DOCTYPE html><html><head><meta charset="utf-8"><title>ygo-graph</title></head>
<body style="font-family:sans-serif;max-width:640px;margin:3rem auto;">
<h1>ygo-graph API</h1>
<p>The deck-builder UI lands in T6d. Until then:</p>
<ul>
<li><code>GET /api/search?q=blue-eyes</code></li>
<li><code>GET /api/cards/89631139</code></li>
<li><code>POST /api/advise</code> {"deck_ids": [...], "region": "tcg"}</li>
<li><code>POST /api/validate</code> {"main": [...], "extra": [...], "side": [...], "region": "tcg"}</li>
<li><code>GET /images/small/89631139.jpg</code></li>
<li><a href="/docs">/docs</a> — interactive OpenAPI</li>
</ul></body></html>"""


class AdviseRequest(BaseModel):
    deck_ids: list[int]
    region: Literal["tcg", "ocg"] = "tcg"


class ValidateRequest(BaseModel):
    main: list[int] = Field(default_factory=list)
    extra: list[int] = Field(default_factory=list)
    side: list[int] = Field(default_factory=list)
    region: Literal["tcg", "ocg"] = "tcg"


def _card_json(row: sqlite3.Row) -> dict:
    out = {k: row[k] for k in _CARD_FIELDS}
    try:  # display-only extras from raw_json
        info = (json.loads(row["raw_json"]).get("misc_info") or [{}])[0]
        out["views"] = int(info.get("views") or 0)
        out["tcg_date"] = info.get("tcg_date") or ""
    except (json.JSONDecodeError, TypeError, KeyError):
        out["views"], out["tcg_date"] = 0, ""
    return out


def create_app(db_path: str = DEFAULT_DB, images_dir: str = DEFAULT_IMAGES) -> FastAPI:
    app = FastAPI(title="ygo-graph", version="0.2.0")
    images = Path(images_dir)

    def get_conn() -> Iterator[sqlite3.Connection]:
        conn = store.connect(db_path)  # per-request: sqlite conns are thread-bound
        try:
            yield conn
        finally:
            conn.close()

    @app.get("/", response_class=HTMLResponse)
    def root() -> str:
        return _SHELL

    @app.get("/api/search")
    def search(
        q: str = Query(min_length=1),
        limit: int = Query(default=20, ge=1, le=100),
        conn: sqlite3.Connection = Depends(get_conn),
    ) -> list[dict]:
        rows = conn.execute(
            "SELECT * FROM cards WHERE name LIKE ? ORDER BY name LIMIT ?",
            (f"%{q}%", limit),
        ).fetchall()
        return [_card_json(r) for r in rows]

    @app.get("/api/cards/{card_id}")
    def card_detail(card_id: int, conn: sqlite3.Connection = Depends(get_conn)) -> dict:
        row = conn.execute("SELECT * FROM cards WHERE id = ?", (card_id,)).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail=f"card {card_id} not found")
        return _card_json(row)

    @app.post("/api/advise")
    def advise(req: AdviseRequest, conn: sqlite3.Connection = Depends(get_conn)) -> dict:
        result = advise_mod.advise_conn(conn, req.deck_ids, region=req.region)
        return asdict(result)

    @app.post("/api/validate")
    def validate(req: ValidateRequest, conn: sqlite3.Connection = Depends(get_conn)) -> dict:
        d = deck_mod.Deck(main=req.main, extra=req.extra, side=req.side)
        result = deck_mod.validate(conn, d, region=req.region)
        return asdict(result)

    @app.get("/images/{variant}/{art_id}.jpg")
    def image(variant: Literal["small", "cropped", "full"], art_id: int) -> FileResponse:
        path = images / variant / f"{art_id}.jpg"
        if not path.is_file() and variant == "cropped":
            path = images / "full" / f"{art_id}.jpg"  # documented CDN-gap fallback
        if not path.is_file():
            raise HTTPException(status_code=404, detail=f"no {variant} image for art {art_id}")
        return FileResponse(path, media_type="image/jpeg")

    return app


def run(db_path: str = DEFAULT_DB, images_dir: str = DEFAULT_IMAGES,
        host: str = "127.0.0.1", port: int = 8400) -> None:  # pragma: no cover - process entry
    import uvicorn

    uvicorn.run(create_app(db_path, images_dir), host=host, port=port)
