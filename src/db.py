import os

import psycopg
from psycopg.conninfo import conninfo_to_dict

DEFAULT_URL = "postgresql://pm25:pm25@localhost:5432/pm25"
LOCAL_HOSTS = {"", "localhost", "127.0.0.1", "::1"}


class DbError(Exception):
    pass


def connect_kwargs(dsn: str) -> dict:
    """Extra connect() arguments: a remote host without an explicit sslmode gets TLS."""
    params = conninfo_to_dict(dsn)
    hosts = str(params.get("host", "")).split(",")
    remote = any(h not in LOCAL_HOSTS and not h.startswith("/") for h in hosts)
    if remote and "sslmode" not in params:
        return {"sslmode": "require"}
    return {}


def connect(url: str | None = None) -> psycopg.Connection:
    dsn = url or os.environ.get("DATABASE_URL") or DEFAULT_URL
    try:
        return psycopg.connect(dsn, **connect_kwargs(dsn))
    except psycopg.Error as exc:
        # driver messages can echo the DSN, so only the error type and SQLSTATE are kept
        detail = f" (sqlstate {exc.sqlstate})" if exc.sqlstate is not None else ""
        raise DbError(f"database connect failed: {type(exc).__name__}{detail}") from None
