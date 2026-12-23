import os

import pytest

from src.db import connect
from src.migrate import apply_migrations

LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
LOCAL_ADDRS = {"127.0.0.1", "::1"}


def _guard(host, hostaddr, port, dbname, in_ci) -> str | None:
    """Return a refusal reason for a destructive test run, or None when it may proceed."""
    if host not in LOCAL_HOSTS:
        return "host is not local"
    if hostaddr and hostaddr not in LOCAL_ADDRS:
        return "hostaddr is not local"
    # 5432 is another project's database on this machine; CI's service container uses it
    if str(port) == "5432" and not in_ci:
        return "port 5432 is another project's database"
    # pm25_test: the separate scratch database for integration runs (never the shared pm25 one)
    if dbname not in {"pm25", "pm25_test"}:
        return "database is not pm25 or pm25_test"
    return None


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
        reason = _guard(
            conn.info.host,
            conn.info.hostaddr,
            conn.info.port,
            db_name,
            os.environ.get("GITHUB_ACTIONS") == "true",
        )
        if reason:
            pytest.fail(f"migrated_db refused: {reason}")
        with conn.transaction():
            conn.execute("drop schema if exists raw, ref, ops cascade")
        apply_migrations(conn)
        yield conn
    finally:
        conn.close()
