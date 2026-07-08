"""T6c API tests — thin-layer contract over the library (TestClient, no network)."""

import pytest
from fastapi.testclient import TestClient

from ygo_graph import extract, serve, store


CARDS = [
    {"id": 1, "name": "Alpha Dragon", "archetype": "Alphas", "type": "Effect Monster",
     "desc": "x", "misc_info": [{"views": 42, "tcg_date": "2020-01-01"}]},
    {"id": 2, "name": "Alpha Searcher", "archetype": "Alphas", "type": "Effect Monster",
     "desc": 'Add 1 "Alpha Dragon" from your Deck.'},
    {"id": 3, "name": "Fusion Guy", "type": "Fusion Monster", "desc": "x"},
]


@pytest.fixture
def client(db_path, tmp_path):
    conn = store.connect(db_path)
    with conn:
        store.upsert_cards(conn, CARDS)
    extract.extract_conn(conn)
    conn.close()
    # image fixtures: art 1 has small+full; art 2 has full ONLY (fallback case)
    for variant, art in (("small", 1), ("full", 1), ("full", 2)):
        p = tmp_path / variant / f"{art}.jpg"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(f"{variant}-{art}".encode())
    app = serve.create_app(db_path=db_path, images_dir=str(tmp_path))
    return TestClient(app)


def test_root_shell(client):
    r = client.get("/")
    assert r.status_code == 200 and "ygo-graph" in r.text


def test_search(client):
    r = client.get("/api/search", params={"q": "alpha"})
    assert r.status_code == 200
    assert [c["name"] for c in r.json()] == ["Alpha Dragon", "Alpha Searcher"]
    assert r.json()[0]["views"] == 42
    # limit respected
    assert len(client.get("/api/search", params={"q": "alpha", "limit": 1}).json()) == 1
    # empty q rejected by validation
    assert client.get("/api/search", params={"q": ""}).status_code == 422


def test_card_detail_and_404(client):
    r = client.get("/api/cards/1")
    assert r.status_code == 200 and r.json()["name"] == "Alpha Dragon"
    assert client.get("/api/cards/999").status_code == 404


def test_advise_endpoint(client):
    r = client.post("/api/advise", json={"deck_ids": [1], "region": "tcg"})
    assert r.status_code == 200
    body = r.json()
    assert body["deck_cards"] == [[1, "Alpha Dragon"]]
    assert body["connected"][0]["name"] == "Alpha Searcher"
    assert 'mentions your "Alpha Dragon"' in body["connected"][0]["reasons"]
    # invalid region rejected at the model layer
    assert client.post("/api/advise", json={"deck_ids": [1], "region": "md"}).status_code == 422


def test_validate_endpoint(client):
    r = client.post("/api/validate", json={"main": [1] * 40, "region": "tcg"})
    body = r.json()
    assert r.status_code == 200 and body["legal"] is False  # 40x same card -> copy cap
    assert any(i["code"] == "copy_cap" for i in body["issues"])


def test_image_serving_and_cropped_fallback(client):
    assert client.get("/images/small/1.jpg").content == b"small-1"
    # art 2 has no cropped file -> documented fallback serves the full image
    assert client.get("/images/cropped/2.jpg").content == b"full-2"
    assert client.get("/images/small/999.jpg").status_code == 404
    # unknown variant is a validation error, not a path lookup
    assert client.get("/images/huge/1.jpg").status_code == 422
