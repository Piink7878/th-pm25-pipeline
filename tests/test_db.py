from src.db import connect_kwargs


def test_local_url_gets_no_extra_params():
    assert connect_kwargs("postgresql://pm25:pm25@localhost:5432/pm25") == {}
    assert connect_kwargs("postgresql://pm25:pm25@127.0.0.1:5433/pm25") == {}


def test_remote_url_without_sslmode_requires_tls():
    url = "postgresql://u:p@db.example.com:5432/postgres"
    assert connect_kwargs(url) == {"sslmode": "require"}


def test_remote_url_with_explicit_sslmode_is_unchanged():
    url = "postgresql://u:p@db.example.com:5432/postgres?sslmode=verify-full"
    assert connect_kwargs(url) == {}
