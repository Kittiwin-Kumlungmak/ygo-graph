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

from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import advise as advise_mod
from . import deck as deck_mod
from . import store, trace as trace_mod, ui

DEFAULT_DB = "./ygo-graph.sqlite"
DEFAULT_IMAGES = "./images"

_CARD_FIELDS = ("id", "name", "type", "race", "attribute", "level",
                "archetype", "desc", "banlist_tcg", "banlist_ocg")


class AdviseRequest(BaseModel):
    deck_ids: list[int]
    region: Literal["tcg", "ocg"] = "tcg"


class ValidateRequest(BaseModel):
    main: list[int] = Field(default_factory=list)
    extra: list[int] = Field(default_factory=list)
    side: list[int] = Field(default_factory=list)
    region: Literal["tcg", "ocg"] = "tcg"


class CombosRequest(BaseModel):
    deck_ids: list[int]
    region: Literal["tcg", "ocg"] = "ocg"


class DeckPayload(BaseModel):
    name: str
    ydk: str
    region: Literal["tcg", "ocg"] = "ocg"


def _card_json(row: sqlite3.Row) -> dict:
    out = {k: row[k] for k in _CARD_FIELDS}
    try:  # display-only extras from raw_json
        info = (json.loads(row["raw_json"]).get("misc_info") or [{}])[0]
        out["views"] = int(info.get("views") or 0)
        out["tcg_date"] = info.get("tcg_date") or ""
    except (json.JSONDecodeError, TypeError, KeyError):
        out["views"], out["tcg_date"] = 0, ""
    return out


def create_app(db_path: str = DEFAULT_DB, images_dir: str = DEFAULT_IMAGES,
               cors_origins: list[str] | None = None) -> FastAPI:
    app = FastAPI(title="ygo-graph", version="0.3.0")
    images = Path(images_dir)
    app.mount("/static", StaticFiles(directory=Path(__file__).parent / "static"), name="static")
    # CORS covers ALL routes incl. /images — the Cytoscape canvas draws card
    # images with crossOrigin, so the future Next.js client at another origin
    # needs ACAO headers on image responses too, not just the JSON API.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cors_origins or ["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    def get_conn() -> Iterator[sqlite3.Connection]:
        conn = store.connect(db_path)  # per-request: sqlite conns are thread-bound
        try:
            yield conn
        finally:
            conn.close()

    # ---- deck-builder UI (T6d): htmx fragments, rendering lives in ui.py ----

    @app.get("/", response_class=HTMLResponse)
    def root(conn: sqlite3.Connection = Depends(get_conn)) -> str:
        return ui.render_page(ui.render_builder(conn, deck_mod.Deck(), region="tcg"))

    @app.get("/ui/search", response_class=HTMLResponse)
    def ui_search(
        q: str = "",
        region: str = Query(default="tcg"),
        conn: sqlite3.Connection = Depends(get_conn),
    ) -> str:
        if not q.strip():
            return '<p class="hint">type to search 14k cards</p>'
        region_col = store.REGION_COLUMNS.get(region, "banlist_tcg")
        rows = conn.execute(
            "SELECT * FROM cards WHERE name LIKE ? ORDER BY name LIMIT 30",
            (f"%{q.strip()}%",),
        ).fetchall()
        return ui.render_search_results(rows, region_col)

    def _deck_from_form(main: list[int], extra: list[int], side: list[int]) -> deck_mod.Deck:
        return deck_mod.Deck(main=list(main), extra=list(extra), side=list(side))

    @app.post("/ui/deck", response_class=HTMLResponse)
    def ui_deck(
        main: list[int] = Form(default=[]),
        extra: list[int] = Form(default=[]),
        side: list[int] = Form(default=[]),
        region: str = Form(default="tcg"),
        add: int | None = Form(default=None),
        add_zone: str = Form(default="auto"),
        remove: int | None = Form(default=None),
        remove_zone: str | None = Form(default=None),
        clear: int | None = Form(default=None),
        conn: sqlite3.Connection = Depends(get_conn),
    ) -> str:
        d = _deck_from_form(main, extra, side)
        if clear:
            d = deck_mod.Deck()
        if add is not None:
            if add_zone == "side":
                d.side.append(add)
            else:  # auto-route by card type: Extra Deck monsters go to extra
                row = conn.execute("SELECT type FROM cards WHERE id = ?", (add,)).fetchone()
                if row is not None and deck_mod.is_extra_type(row["type"] or ""):
                    d.extra.append(add)
                else:
                    d.main.append(add)
        if remove is not None and remove_zone in ("main", "extra", "side"):
            zone = getattr(d, remove_zone)
            if remove in zone:
                zone.remove(remove)  # one copy per click
        return ui.render_builder(conn, d, region=region)

    @app.post("/ui/import", response_class=HTMLResponse)
    def ui_import(
        ydk_file: UploadFile = File(...),
        region: str = Form(default="tcg"),
        conn: sqlite3.Connection = Depends(get_conn),
    ) -> str:
        # sync on purpose: the sqlite conn from get_conn is thread-bound, and a
        # sync endpoint runs in the same threadpool thread as its dependency.
        text = ydk_file.file.read().decode("utf-8", errors="replace")
        return ui.render_builder(conn, deck_mod.parse_ydk(text), region=region)

    @app.post("/ui/export")
    def ui_export(
        main: list[int] = Form(default=[]),
        extra: list[int] = Form(default=[]),
        side: list[int] = Form(default=[]),
    ) -> PlainTextResponse:
        text = deck_mod.serialize_ydk(_deck_from_form(main, extra, side))
        return PlainTextResponse(
            text, media_type="application/octet-stream",
            headers={"Content-Disposition": 'attachment; filename="deck.ydk"'},
        )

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

    # ---- discovery graph (T8c): explore neighbors + combo lines --------------

    @app.get("/api/explore")
    def explore(
        card_id: int = Query(...),
        region: Literal["tcg", "ocg"] = "ocg",
        limit: int = Query(default=12, ge=1, le=40),
        conn: sqlite3.Connection = Depends(get_conn),
    ) -> dict:
        if conn.execute("SELECT 1 FROM cards WHERE id=?", (card_id,)).fetchone() is None:
            raise HTTPException(status_code=404, detail=f"card {card_id} not found")
        return asdict(trace_mod.explore(conn, card_id, region=region, limit=limit))

    @app.post("/api/combos")
    def combos(req: CombosRequest, conn: sqlite3.Connection = Depends(get_conn)) -> dict:
        lines = trace_mod.combos(conn, req.deck_ids, region=req.region)
        return {"lines": [asdict(ln) for ln in lines]}

    # ---- saved decks (T8c) ---------------------------------------------------

    @app.get("/api/decks")
    def decks_list(conn: sqlite3.Connection = Depends(get_conn)) -> list[dict]:
        return [asdict(d) for d in store.list_decks(conn)]

    @app.post("/api/decks")
    def decks_create(p: DeckPayload, conn: sqlite3.Connection = Depends(get_conn)) -> dict:
        return {"id": store.save_deck(conn, p.name, p.ydk, p.region)}

    @app.get("/api/decks/{deck_id}")
    def decks_get(deck_id: int, conn: sqlite3.Connection = Depends(get_conn)) -> dict:
        d = store.get_deck(conn, deck_id)
        if d is None:
            raise HTTPException(status_code=404, detail=f"deck {deck_id} not found")
        return asdict(d)

    @app.put("/api/decks/{deck_id}")
    def decks_update(deck_id: int, p: DeckPayload,
                     conn: sqlite3.Connection = Depends(get_conn)) -> dict:
        if not store.update_deck(conn, deck_id, p.name, p.ydk, p.region):
            raise HTTPException(status_code=404, detail=f"deck {deck_id} not found")
        return {"ok": True}

    @app.delete("/api/decks/{deck_id}")
    def decks_delete(deck_id: int, conn: sqlite3.Connection = Depends(get_conn)) -> dict:
        if not store.delete_deck(conn, deck_id):
            raise HTTPException(status_code=404, detail=f"deck {deck_id} not found")
        return {"ok": True}

    @app.get("/api/status")
    def status(conn: sqlite3.Connection = Depends(get_conn)) -> dict:
        st = store.read_sync_state(conn)
        return {
            "synced_at": st.synced_at if st else None,
            "database_version": st.database_version if st else None,
            "card_count": st.card_count if st else 0,
        }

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
