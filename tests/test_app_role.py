"""Reader role pm25_reader and the app schema: least privilege, no station-level columns, dbt freshness filters.

Runs only on the disposable pm25_test database (CI: the service container). Builds the whole dbt project first.
"""

import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest
from psycopg import errors

from src.db import connect
from src.migrate import apply_migrations

ROOT = Path(__file__).resolve().parents[1]
MIGRATION = ROOT / "sql" / "005_app_reader_role.sql"
APP_VIEWS = {
    "app_province_day",
    "app_collection_day",
    "app_rejections_day",
    "app_source_coverage_day",
    "app_pipeline_status",
}
OUTSIDE_APP = ["raw.air4thai_history_hour", "ref.station", "ops.poll_log", "clean.clean_station_hour",
               "mart.mart_province_day", "vault.decrypted_secrets", "net.http_request_queue", "cron.job"]
PRIVATE_SCHEMAS = ["raw", "ref", "ops", "clean", "mart", "staging", "vault", "net"]
STATION_COLUMNS = ["station_id", "station_name", "lat", "long", "latitude", "longitude"]
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}

pytestmark = [pytest.mark.integration, pytest.mark.needs_dbt]


def _run_dbt(*args: str) -> None:
    # run_dbt.py redacts hosts and passwords from dbt output; only the exit code is asserted here
    proc = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "run_dbt.py"), "--", *args],
        capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=ROOT,
    )
    assert proc.returncode == 0, f"dbt {' '.join(args)} exited {proc.returncode}"


@pytest.fixture(scope="module")
def built_db():
    url = os.environ.get("DATABASE_URL")
    if not url:
        pytest.fail("DATABASE_URL is empty (this test needs the disposable pm25_test database)")
    conn = connect(url)
    conn.autocommit = True
    try:
        name = conn.execute("select current_database()").fetchone()[0]
        in_ci = os.environ.get("GITHUB_ACTIONS") == "true"
        # the CI service container is the only other allowed target; the shared local pm25 database never is
        if name != "pm25_test" and not (in_ci and name == "pm25"):
            pytest.fail("refused: this test wipes raw/ref/ops and runs only on pm25_test")
        if not in_ci and conn.info.host not in LOCAL_HOSTS:
            pytest.fail("refused: host is not local")
        conn.execute("drop schema if exists raw, ref, ops, staging, clean, mart cascade")
        apply_migrations(conn)
        _run_dbt("seed")
        _run_dbt("build")
        yield conn
    finally:
        conn.close()


def _is_superuser(conn) -> bool:
    return conn.execute("select rolsuper from pg_roles where rolname = current_user").fetchone()[0]


def test_reader_role_is_least_privilege(built_db):
    conn = built_db
    assert conn.execute("select has_schema_privilege('pm25_reader', 'app', 'usage')").fetchone()[0]
    for view in APP_VIEWS:
        assert conn.execute(
            "select has_table_privilege('pm25_reader', %s, 'select')", (f"app.{view}",)
        ).fetchone()[0], view
    for relation in OUTSIDE_APP:
        exists = conn.execute("select to_regclass(%s) is not null", (relation,)).fetchone()[0]
        if exists:
            granted = conn.execute(
                "select has_table_privilege('pm25_reader', %s, 'select')", (relation,)
            ).fetchone()[0]
            assert not granted, relation
    for schema in ("app", "public"):
        assert not conn.execute(
            "select has_schema_privilege('pm25_reader', %s, 'create')", (schema,)
        ).fetchone()[0], schema
    if _is_superuser(conn):
        conn.execute("set role pm25_reader")
        try:
            assert conn.execute("select count(*) from app.app_pipeline_status").fetchone()[0] == 1
            with pytest.raises(errors.InsufficientPrivilege):
                conn.execute("select 1 from ops.poll_log limit 1")
        finally:
            conn.execute("reset role")


def test_reader_role_has_no_privilege_outside_app(built_db):
    conn = built_db
    # has_table_privilege also sees grants made through PUBLIC
    leaked = conn.execute(
        """
        select n.nspname || '.' || c.relname
        from pg_class as c
        join pg_namespace as n on n.oid = c.relnamespace
        where n.nspname = any(%s)
          and c.relkind in ('r', 'v', 'm', 'p', 'f')
          and has_table_privilege('pm25_reader', c.oid, 'select')
        """,
        (PRIVATE_SCHEMAS,),
    ).fetchall()
    assert leaked == []
    app_relations = {
        r[0] for r in conn.execute(
            "select c.relname from pg_class as c join pg_namespace as n on n.oid = c.relnamespace "
            "where n.nspname = 'app' and c.relkind in ('r', 'v', 'm', 'p', 'f')"
        ).fetchall()
    }
    assert app_relations == APP_VIEWS


def test_pipeline_status_matches_dbt_freshness_filters(built_db):
    conn = built_db
    conn.execute("begin")
    try:
        conn.execute(
            "insert into ops.poll_log (started_at, finished_at, status) values "
            "('2026-12-20 09:59+00', '2026-12-20 10:00+00', 'ok'),"
            "('2026-12-20 11:59+00', '2026-12-20 12:00+00', 'failed')"
        )
        conn.execute(
            "insert into ops.history_sync_log (started_at, finished_at, status) values "
            "('2026-12-20 08:55+00', '2026-12-20 09:00+00', 'partial')"
        )
        conn.execute(
            "insert into ops.dbt_run (recorded_at, github_run_id, target, status, seeded_fault) values "
            "('2026-12-20 08:00+00', 'real-run', 'local', 'ok', false),"
            "('2026-12-20 11:00+00', 'seeded-run', 'local', 'ok', true)"
        )
        row = conn.execute(
            "select last_ok_poll_at, last_history_sync_ok_at, last_dbt_run_ok_at, last_dbt_run_github_run_id "
            "from app.app_pipeline_status"
        ).fetchone()
    finally:
        conn.execute("rollback")
    assert row[0] == datetime(2026, 12, 20, 10, 0, tzinfo=timezone.utc)
    assert row[1] == datetime(2026, 12, 20, 9, 0, tzinfo=timezone.utc)
    assert row[2] == datetime(2026, 12, 20, 8, 0, tzinfo=timezone.utc)
    assert row[3] == "real-run"


def test_app_schema_has_no_station_level_columns(built_db):
    found = built_db.execute(
        "select table_name, column_name from information_schema.columns "
        "where table_schema = 'app' and column_name = any(%s)",
        (STATION_COLUMNS,),
    ).fetchall()
    assert found == []


def test_reader_role_has_timeout_and_connection_limit(built_db):
    conn_limit, config = built_db.execute(
        "select rolconnlimit, rolconfig from pg_roles where rolname = 'pm25_reader'"
    ).fetchone()
    assert conn_limit == 5
    assert "statement_timeout=10s" in config


def test_migration_is_idempotent(built_db):
    sql = MIGRATION.read_text(encoding="utf-8")
    # apply_migrations skips files already applied, so the text is executed directly, twice
    built_db.execute(sql)
    built_db.execute(sql)
