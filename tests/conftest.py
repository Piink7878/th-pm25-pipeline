import os

import pytest

from src.db import connect
from src.migrate import apply_migrations

LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}


@pytest.fixture
def migrated_db():
    url = os.environ.get("DATABASE_URL")
    if not url:
        pytest.fail("DATABASE_URL is empty (integration tests need the local pm25 database)")
    conn = connect(url)
    conn.autocommit = True
    try:
        # refuse before any drop: never run destructive fixtures against a remote or other database
        db_name = conn.execute("select current_database()").fetchone()[0]
        if conn.info.host not in LOCAL_HOSTS or db_name != "pm25":
            pytest.fail("migrated_db refuses non-local or non-pm25 databases")
        with conn.transaction():
            conn.execute("drop schema if exists raw, ref, ops cascade")
        apply_migrations(conn)
        yield conn
    finally:
        conn.close()
