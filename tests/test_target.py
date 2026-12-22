import argparse

import pytest

from src.target import add_target_argument, connect_target


def _no_connect(*args, **kwargs):
    raise AssertionError("connect_target must not connect when the URL is empty")


def test_local_target_requires_database_url(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setattr("src.target.connect", _no_connect)
    with pytest.raises(SystemExit, match="DATABASE_URL is empty"):
        connect_target("local")


def test_supabase_target_requires_secret(monkeypatch):
    monkeypatch.delenv("SUPABASE_DB_URL", raising=False)
    monkeypatch.setattr("src.target.connect", _no_connect)
    with pytest.raises(SystemExit, match="SUPABASE_DB_URL is empty"):
        connect_target("supabase")


def test_target_never_falls_back_to_default_url(monkeypatch):
    # an empty DATABASE_URL must not fall back to src.db.DEFAULT_URL (port 5432, another project)
    monkeypatch.setenv("DATABASE_URL", "")
    monkeypatch.setattr("src.target.connect", _no_connect)
    with pytest.raises(SystemExit, match="DATABASE_URL is empty"):
        connect_target("local")


def test_add_target_argument_defaults_to_local():
    parser = argparse.ArgumentParser()
    add_target_argument(parser)
    assert parser.parse_args([]).target == "local"
    assert parser.parse_args(["--target", "supabase"]).target == "supabase"
    with pytest.raises(SystemExit):
        parser.parse_args(["--target", "prod"])


@pytest.mark.integration
def test_connect_target_local_is_autocommit(monkeypatch):
    import os

    monkeypatch.setenv("DATABASE_URL", os.environ["DATABASE_URL"])
    with connect_target("local") as conn:
        assert conn.autocommit is True
