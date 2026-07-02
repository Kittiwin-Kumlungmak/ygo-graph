import json

from ygo_graph import store


def test_connect_creates_schema_idempotent(db_path):
    conn = store.connect(db_path)
    # Running connect again must not error (schema is IF NOT EXISTS).
    conn.close()
    conn = store.connect(db_path)
    tables = {r["name"] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table'"
    )}
    assert {"cards", "sync_state", "edges"} <= tables
    conn.close()


def test_content_hash_stable(sample_cards):
    card = sample_cards[0]
    assert store.content_hash(card) == store.content_hash(dict(card))


def test_content_hash_changes_on_tracked_field(sample_cards):
    card = sample_cards[0]
    changed = dict(card, desc="a different effect")
    assert store.content_hash(card) != store.content_hash(changed)


def test_content_hash_ignores_untracked_field(sample_cards):
    # Blue-Eyes carries misc_info (views) which must NOT affect the hash.
    card = sample_cards[0]
    changed = dict(card, misc_info=[{"views": 1}], some_price="42.00")
    assert store.content_hash(card) == store.content_hash(changed)


def test_content_hash_changes_on_banlist(sample_cards):
    maxx_c = sample_cards[2]
    lifted = dict(maxx_c)
    lifted.pop("banlist_info")
    assert store.content_hash(maxx_c) != store.content_hash(lifted)


def test_upsert_inserts_then_updates(db_path, sample_cards):
    conn = store.connect(db_path)
    with conn:
        store.upsert_cards(conn, sample_cards)
    assert conn.execute("SELECT COUNT(*) FROM cards").fetchone()[0] == 5

    # Update one card; row count stays 5, field changes.
    changed = dict(sample_cards[1], desc="rewritten")
    with conn:
        store.upsert_cards(conn, [changed])
    assert conn.execute("SELECT COUNT(*) FROM cards").fetchone()[0] == 5
    row = conn.execute("SELECT desc FROM cards WHERE id=?", (changed["id"],)).fetchone()
    assert row["desc"] == "rewritten"
    conn.close()


def test_upsert_flattens_banlist(db_path, sample_cards):
    conn = store.connect(db_path)
    with conn:
        store.upsert_cards(conn, sample_cards)
    # Maxx "C": Forbidden TCG / Limited OCG.
    row = conn.execute("SELECT banlist_tcg, banlist_ocg, banlist_md FROM cards WHERE id=23434538").fetchone()
    assert row["banlist_tcg"] == "Forbidden"
    assert row["banlist_ocg"] == "Limited"
    assert row["banlist_md"] is None
    # Vanilla card with no banlist_info -> all NULL.
    row2 = conn.execute("SELECT banlist_tcg, banlist_ocg FROM cards WHERE id=10000").fetchone()
    assert row2["banlist_tcg"] is None and row2["banlist_ocg"] is None
    conn.close()


def test_upsert_preserves_raw_json(db_path, sample_cards):
    conn = store.connect(db_path)
    with conn:
        store.upsert_cards(conn, sample_cards)
    raw = conn.execute("SELECT raw_json FROM cards WHERE id=89631139").fetchone()["raw_json"]
    assert json.loads(raw)["name"] == "Blue-Eyes White Dragon"
    conn.close()


def test_get_existing_hashes(db_path, sample_cards):
    conn = store.connect(db_path)
    with conn:
        store.upsert_cards(conn, sample_cards)
    hashes = store.get_existing_hashes(conn)
    assert len(hashes) == 5
    assert hashes[89631139] == store.content_hash(sample_cards[0])
    conn.close()


def test_sync_state_roundtrip(db_path):
    conn = store.connect(db_path)
    assert store.read_sync_state(conn) is None
    with conn:
        store.write_sync_state(conn, "2026-06-29", "2026-06-29 18:26:02", 13000)
    state = store.read_sync_state(conn)
    assert state.database_version == "2026-06-29"
    assert state.card_count == 13000
    # Upsert overwrites the single row.
    with conn:
        store.write_sync_state(conn, "2026-06-30", "2026-06-30 09:00:00", 13010)
    state2 = store.read_sync_state(conn)
    assert state2.database_version == "2026-06-30"
    assert conn.execute("SELECT COUNT(*) FROM sync_state").fetchone()[0] == 1
    conn.close()
