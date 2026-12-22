import os

import psycopg

DEFAULT_URL = "postgresql://pm25:pm25@localhost:5432/pm25"


class DbError(Exception):
    pass


def connect(url: str | None = None) -> psycopg.Connection:
    dsn = url or os.environ.get("DATABASE_URL") or DEFAULT_URL
    try:
        return psycopg.connect(dsn)
    except psycopg.Error as exc:
        # driver messages can echo the DSN, so only the error type and SQLSTATE are kept
        detail = f" (sqlstate {exc.sqlstate})" if exc.sqlstate is not None else ""
        raise DbError(f"database connect failed: {type(exc).__name__}{detail}") from None
