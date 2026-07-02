import pytest

from ygo_graph import api, cli, sync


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


def test_no_subcommand_errors():
    with pytest.raises(SystemExit):
        cli.main([])
