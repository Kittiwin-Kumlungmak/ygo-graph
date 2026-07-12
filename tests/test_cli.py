import pytest

from ygo_graph import api, cli, extract, images, sync


def test_sync_success(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(
        cli.sync_mod, "sync",
        lambda db: sync.SyncResult(status="synced", new=3, database_version="v1"),
    )
    rc = cli.main(["sync", "--db", str(tmp_path / "x.sqlite")])
    assert rc == 0
    assert "synced version v1" in capsys.readouterr().out


def test_sync_api_error_returns_1(monkeypatch, capsys):
    def _boom(db):
        raise api.ApiError("network down")

    monkeypatch.setattr(cli.sync_mod, "sync", _boom)
    rc = cli.main(["sync"])
    assert rc == 1
    assert "network down" in capsys.readouterr().err


def test_sync_abort_returns_1(monkeypatch, capsys):
    def _boom(db):
        raise sync.SyncAbort("suspicious pull")

    monkeypatch.setattr(cli.sync_mod, "sync", _boom)
    rc = cli.main(["sync"])
    assert rc == 1
    assert "suspicious pull" in capsys.readouterr().err


def test_extract_command(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(
        cli.extract_mod, "extract",
        lambda db: extract.ExtractResult(
            cards=5, archetype_edges=2, mention_edges=3, archetype_ref_edges=0,
            verb_coverage=0.5, isolated=1),
    )
    rc = cli.main(["extract", "--db", str(tmp_path / "x.sqlite")])
    assert rc == 0
    assert "extracted 5 edges" in capsys.readouterr().out


def test_stats_command(monkeypatch, capsys):
    monkeypatch.setattr(
        cli.extract_mod, "stats",
        lambda db: extract.GraphStats(
            total_edges=5, by_type={"mentions": 3, "archetype_member": 2},
            by_verb={"searches": 2, None: 1}, isolated=1, archetypes=1,
            top_mentioned=[("Alpha", 2)],
        ),
    )
    rc = cli.main(["stats"])
    assert rc == 0
    assert "edges: 5" in capsys.readouterr().out


def test_fetch_images_command(monkeypatch, capsys, tmp_path):
    def _fake(db, dest_dir, variants, delay, progress):
        progress(200, 200, 200, 0, 0)  # exercise the progress callback path
        return images.FetchResult(total=200, downloaded=200, skipped=0, failed=0)

    monkeypatch.setattr(cli.images_mod, "fetch_images", _fake)
    rc = cli.main(["fetch-images", "--db", str(tmp_path / "x.sqlite"),
                   "--variants", "small", "--dir", str(tmp_path / "imgs")])
    assert rc == 0
    assert "200 downloaded" in capsys.readouterr().out


def test_advise_command_end_to_end(capsys, db_path, tmp_path):
    # Full integration: seed cards, extract edges, advise a .ydk, write report.
    from ygo_graph import extract as extract_mod_real, store

    conn = store.connect(db_path)
    with conn:
        store.upsert_cards(conn, [
            {"id": 1, "name": "Alpha Dragon", "archetype": "Alphas", "desc": "x",
             "type": "Effect Monster"},
            {"id": 2, "name": "Alpha Searcher", "archetype": "Alphas",
             "type": "Effect Monster",
             "desc": 'Add 1 "Alpha Dragon" from your Deck.'},
        ])
    extract_mod_real.extract_conn(conn)
    conn.close()

    ydk = tmp_path / "mydeck.ydk"
    ydk.write_text("#main\n1\n", encoding="utf-8")
    out = tmp_path / "r.html"
    rc = cli.main(["advise", "--deck", str(ydk), "--db", db_path, "--out", str(out)])
    assert rc == 0
    assert "connected cards: 1" in capsys.readouterr().out
    assert "Alpha Searcher" in out.read_text(encoding="utf-8")


def test_advise_missing_deck_file_errors(capsys):
    rc = cli.main(["advise", "--deck", "/nonexistent/deck.ydk"])
    assert rc == 1
    assert "not found" in capsys.readouterr().err


def test_validate_command(capsys, db_path, tmp_path):
    from ygo_graph import store

    conn = store.connect(db_path)
    with conn:
        store.upsert_cards(conn, [
            {"id": 1000 + i, "name": f"F{i}", "type": "Effect Monster", "desc": "x"}
            for i in range(40)
        ])
    conn.close()
    ydk = tmp_path / "d.ydk"
    ydk.write_text("#main\n" + "\n".join(str(1000 + i) for i in range(40)) + "\n",
                   encoding="utf-8")
    assert cli.main(["validate", "--deck", str(ydk), "--db", db_path]) == 0
    assert "legal" in capsys.readouterr().out
    # 39 cards -> illegal, rc 1
    ydk.write_text("#main\n" + "\n".join(str(1000 + i) for i in range(39)) + "\n",
                   encoding="utf-8")
    assert cli.main(["validate", "--deck", str(ydk), "--db", db_path]) == 1
    assert "main_size" in capsys.readouterr().out


def test_validate_missing_deck_file_errors(capsys):
    assert cli.main(["validate", "--deck", "/nonexistent/deck.ydk"]) == 1
    assert "not found" in capsys.readouterr().err


def test_no_subcommand_errors():
    with pytest.raises(SystemExit):
        cli.main([])
