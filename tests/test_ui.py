"""T6d UI tests — htmx fragment endpoints (deck state round-trips through forms)."""

import pytest
from fastapi.testclient import TestClient

from ygo_graph import extract, serve, store


CARDS = [
    {"id": 1, "name": "Alpha Dragon", "archetype": "Alphas", "type": "Effect Monster",
     "desc": "x"},
    {"id": 2, "name": "Alpha Searcher", "archetype": "Alphas", "type": "Effect Monster",
     "desc": 'Add 1 "Alpha Dragon" from your Deck.'},
    {"id": 3, "name": "Fusion Guy", "type": "Fusion Monster", "desc": "x"},
    {"id": 4, "name": "Banned One", "type": "Effect Monster", "desc": "x",
     "banlist_info": {"ban_tcg": "Forbidden"}},
]


@pytest.fixture
def client(db_path, tmp_path):
    conn = store.connect(db_path)
    with conn:
        store.upsert_cards(conn, CARDS)
    extract.extract_conn(conn)
    conn.close()
    return TestClient(serve.create_app(db_path=db_path, images_dir=str(tmp_path)))


def test_root_serves_builder_page(client):
    r = client.get("/")
    assert r.status_code == 200
    assert "deck builder" in r.text
    assert "/static/htmx.min.js" in r.text
    assert 'id="deck-form"' in r.text          # empty builder rendered inline
    assert "not a meta oracle" in r.text       # honest header


def test_static_htmx_served(client):
    r = client.get("/static/htmx.min.js")
    assert r.status_code == 200 and "htmx" in r.text[:200]


def test_ui_search_results_have_add_buttons(client):
    r = client.get("/ui/search", params={"q": "alpha"})
    assert "Alpha Dragon" in r.text and "Alpha Searcher" in r.text
    assert 'hx-post="/ui/deck"' in r.text and '"add": 1' in r.text
    # banlist badge shown in search
    r2 = client.get("/ui/search", params={"q": "banned"})
    assert "Forbidden" in r2.text
    # blank query -> hint, not a crash
    assert "type to search" in client.get("/ui/search", params={"q": " "}).text


def test_add_auto_routes_main_vs_extra(client):
    r = client.post("/ui/deck", data={"add": "1", "add_zone": "auto"})
    assert '<input type="hidden" name="main" value="1">' in r.text
    r2 = client.post("/ui/deck", data={"add": "3", "add_zone": "auto"})
    assert '<input type="hidden" name="extra" value="3">' in r2.text


def test_add_to_side_and_remove_one_copy(client):
    r = client.post("/ui/deck", data={"main": ["1", "1"], "add": "1", "add_zone": "side"})
    assert '<input type="hidden" name="side" value="1">' in r.text
    r2 = client.post("/ui/deck", data={"main": ["1", "1"], "remove": "1", "remove_zone": "main"})
    assert r2.text.count('name="main" value="1"') == 1  # exactly one copy removed


def test_clear_resets_deck(client):
    r = client.post("/ui/deck", data={"main": ["1", "2"], "clear": "1"})
    assert 'name="main" value=' not in r.text


def test_legality_and_advisor_render_live(client):
    r = client.post("/ui/deck", data={"main": ["1"]})
    assert "issue(s)" in r.text and "must be 40-60" in r.text   # legality bar
    assert "Alpha Searcher" in r.text                            # advisor suggestion
    assert "mentions your" in r.text                             # with its reason
    assert "Alphas roster" in r.text                             # roster section


def test_export_downloads_ydk(client):
    r = client.post("/ui/export", data={"main": ["1", "1"], "extra": ["3"], "side": ["2"]})
    assert r.status_code == 200
    assert r.headers["content-disposition"].startswith("attachment")
    assert r.text == "#main\n1\n1\n#extra\n3\n!side\n2\n"


def test_import_ydk_file(client):
    r = client.post(
        "/ui/import",
        data={"region": "tcg"},
        files={"ydk_file": ("deck.ydk", b"#main\n1\n2\n#extra\n3\n!side\n", "text/plain")},
    )
    assert '<input type="hidden" name="main" value="1">' in r.text
    assert '<input type="hidden" name="extra" value="3">' in r.text
    assert "Alpha Searcher" in r.text  # advisor ran on the imported deck
