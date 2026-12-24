import pytest

from src.db import DbError, connect_kwargs


@pytest.fixture(autouse=True)
def clean_ssl_env(monkeypatch):
    monkeypatch.delenv("PM25_SSLMODE", raising=False)
    monkeypatch.delenv("PM25_SSLROOTCERT", raising=False)


def test_local_url_gets_no_extra_params(monkeypatch):
    monkeypatch.setenv("PM25_SSLROOTCERT", "ca.pem")
    assert connect_kwargs("postgresql://pm25:pm25@localhost:5432/pm25") == {}
    assert connect_kwargs("postgresql://pm25:pm25@127.0.0.1:5433/pm25") == {}


def test_remote_url_without_sslmode_requires_tls():
    url = "postgresql://u:p@db.example.com:5432/postgres"
    assert connect_kwargs(url) == {"sslmode": "require"}


def test_remote_url_with_explicit_sslmode_is_unchanged():
    url = "postgresql://u:p@db.example.com:5432/postgres?sslmode=verify-full"
    assert connect_kwargs(url) == {}


def test_connect_kwargs_verify_full_with_rootcert(monkeypatch):
    monkeypatch.setenv("PM25_SSLROOTCERT", "ca.pem")
    url = "postgresql://u:p@db.example.com:5432/postgres"
    assert connect_kwargs(url) == {"sslmode": "verify-full", "sslrootcert": "ca.pem"}


def test_connect_kwargs_default_stays_require(monkeypatch):
    monkeypatch.delenv("PM25_SSLROOTCERT", raising=False)
    url = "postgresql://u:p@db.example.com:5432/postgres"
    assert connect_kwargs(url) == {"sslmode": "require"}


def test_connect_kwargs_env_sslmode_overrides_dsn(monkeypatch):
    monkeypatch.setenv("PM25_SSLMODE", "verify-ca")
    monkeypatch.setenv("PM25_SSLROOTCERT", "ca.pem")
    url = "postgresql://u:p@db.example.com:5432/postgres?sslmode=require"
    assert connect_kwargs(url) == {"sslmode": "verify-ca", "sslrootcert": "ca.pem"}


@pytest.mark.parametrize("mode", ["disable", "allow", "prefer"])
def test_connect_kwargs_rejects_insecure_sslmode_for_remote_host(monkeypatch, mode):
    url = f"postgresql://u:p@db.example.com:5432/postgres?sslmode={mode}"
    with pytest.raises(DbError):
        connect_kwargs(url)
    monkeypatch.setenv("PM25_SSLMODE", mode)
    with pytest.raises(DbError):
        connect_kwargs("postgresql://u:p@db.example.com:5432/postgres")


def test_connect_kwargs_insecure_sslmode_is_allowed_for_local_host(monkeypatch):
    monkeypatch.setenv("PM25_SSLMODE", "disable")
    assert connect_kwargs("postgresql://pm25:pm25@localhost:5433/pm25") == {}
