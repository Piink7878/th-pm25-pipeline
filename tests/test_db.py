import pytest

from src.db import DbError, connect_kwargs, tls_kwargs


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


@pytest.mark.parametrize(
    "url",
    [
        "postgresql://u:p@localhost/postgres?hostaddr=203.0.113.5&sslmode=disable",
        "postgresql://u:p@/postgres?hostaddr=203.0.113.5&sslmode=disable",
        "postgresql://u:p@/postgres?sslmode=DISABLE",
    ],
)
def test_remote_hostaddr_or_pghost_is_treated_as_remote(monkeypatch, url):
    monkeypatch.setenv("PGHOST", "db.example.com")
    with pytest.raises(DbError):
        connect_kwargs(url)


def test_pghost_only_applies_when_host_is_empty(monkeypatch):
    monkeypatch.setenv("PGHOST", "db.example.com")
    assert connect_kwargs("postgresql://u:p@localhost/postgres?sslmode=disable") == {}


def test_hostaddr_remote_forced_to_verify_full(monkeypatch):
    kwargs = tls_kwargs(
        "postgresql://u:p@localhost/postgres?hostaddr=203.0.113.5&sslmode=disable",
        "ca.pem",
        force_verify=True,
    )
    assert kwargs == {"sslmode": "verify-full", "sslrootcert": "ca.pem"}


def test_loopback_hostaddr_stays_local(monkeypatch):
    monkeypatch.delenv("PGHOST", raising=False)
    assert connect_kwargs("postgresql://u:p@localhost/postgres?hostaddr=127.0.0.1&sslmode=disable") == {}


def test_service_file_dsn_is_treated_as_remote(monkeypatch):
    # libpq fills host and sslmode from pg_service.conf: the check cannot see them, so it fails closed
    monkeypatch.delenv("PM25_SSLMODE", raising=False)
    monkeypatch.delenv("PGSERVICE", raising=False)
    assert tls_kwargs("service=foo", rootcert="/c.crt", force_verify=True) == {
        "sslmode": "verify-full",
        "sslrootcert": "/c.crt",
    }
    monkeypatch.setenv("PGSERVICE", "foo")
    assert tls_kwargs("dbname=x", rootcert="/c.crt", force_verify=True)["sslmode"] == "verify-full"
    with pytest.raises(DbError):
        tls_kwargs("service=foo sslmode=disable")
