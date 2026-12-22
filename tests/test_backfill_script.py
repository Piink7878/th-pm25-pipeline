import pytest
import requests

from scripts.backfill_archive import pick_resource


def _package(*resources):
    return {"resources": [{"name": n, "url": u, "format": "CSV"} for n, u in resources]}


def test_pick_resource_matches_ce_year_in_url():
    package = _package(
        ("bkk 2564", "https://example.invalid/download/pm2.52021.csv"),
        ("bkk 2566", "https://example.invalid/download/pm2.52023.csv"),
    )
    assert pick_resource(package, 2566).endswith("pm2.52023.csv")


def test_pick_resource_not_found_raises():
    package = _package(("bkk 2564", "https://example.invalid/download/pm2.52021.csv"))
    with pytest.raises(ValueError, match="NOT FOUND 2566"):
        pick_resource(package, 2566)


def test_pick_resource_ambiguous_raises():
    package = _package(
        ("a", "https://example.invalid/download/pm2.52023.csv"),
        ("b", "https://example.invalid/download/pm2.52023-copy.csv"),
    )
    with pytest.raises(ValueError, match="ambiguous 2566"):
        pick_resource(package, 2566)


def _resources(*resources):
    return {"resources": [dict(r) for r in resources]}


def test_pick_resource_matches_be_year_in_name():
    package = _resources({"name": "PM2.5 daily 2566", "url": "https://example.invalid/download/data.csv", "format": "CSV"})
    assert pick_resource(package, 2566).endswith("data.csv")


def test_pick_resource_excludes_non_csv():
    package = _resources({"name": "PM2.5 daily 2566", "url": "https://example.invalid/download/pm2.52023.xlsx", "format": "XLSX"})
    with pytest.raises(ValueError, match="NOT FOUND 2566"):
        pick_resource(package, 2566)


def test_main_network_error_prints_type_and_exits_1(monkeypatch, capsys):
    import contextlib

    import scripts.backfill_archive as backfill

    def unreachable(*args, **kwargs):
        raise requests.ConnectionError("host=zz-fake.invalid")

    monkeypatch.setattr(backfill, "connect_target", lambda target: contextlib.nullcontext(object()))
    monkeypatch.setattr(requests, "get", unreachable)
    assert backfill.main(["--years", "2566"]) == 1
    captured = capsys.readouterr()
    assert captured.out.strip() == "failed: ConnectionError"
    assert "zz-fake.invalid" not in captured.out + captured.err


def test_main_missing_year_prints_fixed_message(monkeypatch, capsys, tmp_path):
    import contextlib

    import scripts.backfill_archive as backfill

    class _Response:
        def json(self):
            return {"result": _resources({"name": "bkk 2564", "url": "https://example.invalid/pm2.52021.csv", "format": "CSV"})}

    monkeypatch.setattr(backfill, "connect_target", lambda target: contextlib.nullcontext(object()))
    monkeypatch.setattr(requests, "get", lambda *a, **k: _Response())
    assert backfill.main(["--years", "2566"]) == 1
    assert capsys.readouterr().out.strip() == "failed: NOT FOUND 2566"
