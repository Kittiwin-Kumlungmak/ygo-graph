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
        lambda db: extract.ExtractResult(cards=5, archetype_edges=2, mention_edges=3, isolated=1),
    )
    rc = cli.main(["extract", "--db", str(tmp_path / "x.sqlite")])
    assert rc == 0
    assert "extracted 5 edges" in capsys.readouterr().out


def test_stats_command(monkeypatch, capsys):
    monkeypatch.setattr(
        cli.extract_mod, "stats",
        lambda db: extract.GraphStats(
            total_edges=5, by_type={"mentions": 3, "archetype_member": 2},
            isolated=1, archetypes=1, top_mentioned=[("Alpha", 2)],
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


def test_no_subcommand_errors():
    with pytest.raises(SystemExit):
        cli.main([])
