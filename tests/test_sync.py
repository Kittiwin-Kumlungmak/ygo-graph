import pytest

from ygo_graph import api, store, sync


def _patch_api(monkeypatch, version, cards):
    monkeypatch.setattr(
        api, "check_db_version",
        lambda: api.DbVersion(database_version=version, last_update="ts"),
    )
    monkeypatch.setattr(api, "fetch_all_cards", lambda: cards)


def _count(db_path):
    conn = store.connect(db_path)
    try:
        return conn.execute("SELECT COUNT(*) FROM cards").fetchone()[0]
    finally:
        conn.close()


def test_fresh_db_all_new(monkeypatch, db_path, sample_cards):
    _patch_api(monkeypatch, "v1", sample_cards)
    result = sync.sync(db_path)
    assert result.status == "synced"
    assert result.new == 5
    assert result.modified == 0
    assert result.unchanged == 0
    assert _count(db_path) == 5


def test_rerun_same_version_is_up_to_date(monkeypatch, db_path, sample_cards):
    _patch_api(monkeypatch, "v1", sample_cards)
    sync.sync(db_path)

    # Second run, same version: must short-circuit before pulling cards.
    def _boom():  # pragma: no cover - must never be called
        raise AssertionError("fetch_all_cards should not run when version is unchanged")

    monkeypatch.setattr(api, "fetch_all_cards", _boom)
    result = sync.sync(db_path)
    assert result.status == "up_to_date"
    assert result.database_version == "v1"


def test_modified_card_only_reupserted(monkeypatch, db_path, sample_cards):
    _patch_api(monkeypatch, "v1", sample_cards)
    sync.sync(db_path)

    changed = dict(sample_cards[1], desc="new effect text")
    new_cards = [changed if c["id"] == changed["id"] else c for c in sample_cards]
    _patch_api(monkeypatch, "v2", new_cards)
    result = sync.sync(db_path)
    assert result.new == 0
    assert result.modified == 1
    assert result.unchanged == 4

    conn = store.connect(db_path)
    desc = conn.execute("SELECT desc FROM cards WHERE id=?", (changed["id"],)).fetchone()["desc"]
    conn.close()
    assert desc == "new effect text"


def test_new_card_added(monkeypatch, db_path, sample_cards):
    _patch_api(monkeypatch, "v1", sample_cards)
    sync.sync(db_path)
    extra = {"id": 777, "name": "Brand New Card", "type": "Effect Monster",
             "race": "Warrior", "attribute": "WIND", "level": 4, "desc": "new"}
    _patch_api(monkeypatch, "v2", sample_cards + [extra])
    result = sync.sync(db_path)
    assert result.new == 1
    assert result.unchanged == 5
    assert _count(db_path) == 6


# --- CRITICAL safety tests (regression-tier) ---

def test_empty_pull_aborts_without_touching_store(monkeypatch, db_path, sample_cards):
    _patch_api(monkeypatch, "v1", sample_cards)
    sync.sync(db_path)
    assert _count(db_path) == 5

    # Empty pull on a new version must raise and leave the store intact.
    monkeypatch.setattr(api, "check_db_version",
                        lambda: api.DbVersion("v2", "ts"))
    monkeypatch.setattr(api, "fetch_all_cards", lambda: [])
    with pytest.raises(sync.SyncAbort, match="empty"):
        sync.sync(db_path)
    assert _count(db_path) == 5


def test_suspicious_shrink_aborts_no_wipe(monkeypatch, db_path, sample_cards):
    _patch_api(monkeypatch, "v1", sample_cards)
    sync.sync(db_path)
    assert _count(db_path) == 5

    # A pull of 2 cards vs 5 stored (< 50%) must refuse and preserve the store.
    _patch_api(monkeypatch, "v2", sample_cards[:2])
    with pytest.raises(sync.SyncAbort, match="suspicious"):
        sync.sync(db_path)
    assert _count(db_path) == 5


def test_exception_mid_write_rolls_back(monkeypatch, db_path, sample_cards):
    _patch_api(monkeypatch, "v1", sample_cards)
    sync.sync(db_path)
    original_count = _count(db_path)

    # New version with a genuinely new card, but write_sync_state blows up
    # mid-transaction. The upsert of the new card must roll back too.
    extra = {"id": 888, "name": "Doomed Insert", "type": "Effect Monster",
             "race": "Fiend", "attribute": "DARK", "level": 1, "desc": "x"}
    _patch_api(monkeypatch, "v2", sample_cards + [extra])

    def _explode(*a, **k):
        raise RuntimeError("simulated write failure")

    monkeypatch.setattr(store, "write_sync_state", _explode)
    with pytest.raises(RuntimeError, match="simulated write failure"):
        sync.sync(db_path)

    # Store must be exactly as before: new card not present, version still v1.
    assert _count(db_path) == original_count
    conn = store.connect(db_path)
    assert conn.execute("SELECT COUNT(*) FROM cards WHERE id=888").fetchone()[0] == 0
    assert store.read_sync_state(conn).database_version == "v1"
    conn.close()


def test_removed_card_reported_not_deleted(monkeypatch, db_path, sample_cards):
    _patch_api(monkeypatch, "v1", sample_cards)
    sync.sync(db_path)

    # Drop one card from the pull (4 of 5 — above the 50% shrink threshold).
    _patch_api(monkeypatch, "v2", sample_cards[:4])
    result = sync.sync(db_path)
    assert result.removed_reported == 1
    # The removed card is still in the store (reported, never deleted).
    assert _count(db_path) == 5


def test_summary_strings(monkeypatch, db_path, sample_cards):
    _patch_api(monkeypatch, "v1", sample_cards)
    synced = sync.sync(db_path)
    assert "synced version v1" in synced.summary()
    monkeypatch.setattr(api, "fetch_all_cards",
                        lambda: (_ for _ in ()).throw(AssertionError))
    up = sync.sync(db_path)
    assert "up-to-date" in up.summary()
