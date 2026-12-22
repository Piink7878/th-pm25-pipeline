from pathlib import Path

import pytest

from src.db import DbError, connect

ROOT = Path(__file__).resolve().parent.parent


@pytest.mark.integration
def test_connect_returns_select_1():
    with connect() as conn:
        assert conn.execute("SELECT 1").fetchone() == (1,)


def test_connect_error_hides_host():
    host = "zz-distinct-host.invalid"
    with pytest.raises(DbError) as exc_info:
        connect(f"postgresql://u:p@{host}:5432/db?connect_timeout=2")
    assert host not in str(exc_info.value)
    assert "postgresql://" not in str(exc_info.value)


def test_gitignore_protects_secrets():
    lines = {
        line.strip()
        for line in (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    }
    assert ".env" in lines
    assert "samples/" in lines
