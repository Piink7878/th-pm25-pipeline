import os

import psycopg
from psycopg.conninfo import conninfo_to_dict

DEFAULT_URL = "postgresql://pm25:pm25@localhost:5432/pm25"
LOCAL_HOSTS = {"", "localhost", "127.0.0.1", "::1"}


class DbError(Exception):
    pass


def connect_kwargs(dsn: str) -> dict:
    """Extra connect() arguments for a remote host: TLS, verified when PM25_SSLROOTCERT is set.

    PM25_SSLMODE overrides a DSN sslmode; build_env in scripts/run_dbt.py uses the same rule.
    """
    params = conninfo_to_dict(dsn)
    hosts = str(params.get("host", "")).split(",")
    remote = any(h not in LOCAL_HOSTS and not h.startswith("/") for h in hosts)
    if not remote:
        return {}
    rootcert = os.environ.get("PM25_SSLROOTCERT", "")
    kwargs = {}
    if rootcert:
        kwargs["sslrootcert"] = rootcert
    if os.environ.get("PM25_SSLMODE"):
        kwargs["sslmode"] = os.environ["PM25_SSLMODE"]
    elif "sslmode" not in params:
        kwargs["sslmode"] = "verify-full" if rootcert else "require"
    return kwargs


def connect(url: str | None = None) -> psycopg.Connection:
    dsn = url or os.environ.get("DATABASE_URL") or DEFAULT_URL
    try:
        return psycopg.connect(dsn, **connect_kwargs(dsn))
    except psycopg.Error as exc:
        # driver messages can echo the DSN, so only the error type and SQLSTATE are kept
        detail = f" (sqlstate {exc.sqlstate})" if exc.sqlstate is not None else ""
        raise DbError(f"database connect failed: {type(exc).__name__}{detail}") from None
