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
from tests.conftest import _guard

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
PLAN_COLUMNS = {
    "app_province_day": ["province", "date_bkk", "source", "pm25_mean", "status", "hours_behind",
                         "stations_used", "day_closed", "built_at"],
    "app_collection_day": ["date_bkk", "ok_polls", "expected_polls", "history_syncs_ok", "history_syncs_failed",
                           "history_revisions", "live_revisions", "stations_reporting"],
    "app_rejections_day": ["date_bkk", "source", "reason", "rows"],
    "app_source_coverage_day": ["date_bkk", "live_station_hours", "history_station_hours", "both_station_hours",
                                "history_only_station_hours", "live_only_station_hours", "ok_polls",
                                "expected_polls"],
    "app_pipeline_status": ["as_of", "last_ok_poll_at", "last_history_sync_ok_at", "last_dbt_run_ok_at",
                            "last_dbt_run_github_run_id"],
}
LOADERS = {
    "app_province_day": "load_province_day",
    "app_collection_day": "load_collection_day",
    "app_rejections_day": "load_rejections_day",
    "app_source_coverage_day": "load_source_coverage_day",
    "app_pipeline_status": "load_pipeline_status",
}
STATION_COLUMNS = ["station_id", "station_name", "lat", "long", "latitude", "longitude"]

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
        # same refusal rules as the other destructive fixtures (port 5432 only in CI; locally only pm25_test)
        db_name = conn.execute("select current_database()").fetchone()[0]
        in_ci = os.environ.get("GITHUB_ACTIONS") == "true"
        reason = _guard(conn.info.host, conn.info.hostaddr, conn.info.port, db_name, in_ci)
        if reason:
            pytest.fail(f"built_db refused: {reason}")
        # this fixture drops six schemas: locally only the scratch database may be used, never the shared pm25
        if not in_ci and db_name != "pm25_test":
            pytest.fail("built_db refused: locally this fixture runs only on pm25_test")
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
    # has_table_privilege also sees grants made through PUBLIC; has_any_column_privilege sees column-level grants
    leaked = conn.execute(
        """
        select n.nspname || '.' || c.relname
        from pg_class as c
        join pg_namespace as n on n.oid = c.relnamespace
        where n.nspname not in ('app', 'pg_catalog', 'information_schema')
          and n.nspname not like 'pg_toast%'
          and c.relkind in ('r', 'v', 'm', 'p', 'f')
          and (has_table_privilege('pm25_reader', c.oid, 'select')
               or has_any_column_privilege('pm25_reader', c.oid, 'select'))
        """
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
            "insert into ops.poll_log (started_at, finished_at, status) values "
            "('2026-12-20 12:20+00', '2026-12-20 12:30+00', 'running')"
        )
        conn.execute(
            "insert into ops.history_sync_log (started_at, finished_at, status) values "
            "('2026-12-20 08:55+00', '2026-12-20 09:00+00', 'partial'),"
            "('2026-12-20 09:35+00', '2026-12-20 09:40+00', 'failed'),"
            "('2026-12-20 09:45+00', '2026-12-20 09:50+00', 'running')"
        )
        conn.execute(
            "insert into ops.dbt_run (recorded_at, github_run_id, target, status, seeded_fault) values "
            "('2026-12-20 08:00+00', 'real-run', 'local', 'ok', false),"
            "('2026-12-20 11:00+00', 'seeded-run', 'local', 'ok', true),"
            "('2026-12-20 12:00+00', 'error-run', 'local', 'error', false),"
            "('2026-12-20 12:30+00', 'blocked-run', 'local', 'blocked', false)"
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
    conn = built_db
    sql = MIGRATION.read_text(encoding="utf-8")
    # apply_migrations skips files already applied, so the text is executed directly, twice
    conn.execute(sql)
    # a LOGIN set by the owner between two applications must survive (role attribute only, no password);
    # the whole step is rolled back, so the cluster-wide role is never left changed
    with conn.transaction(force_rollback=True):
        conn.execute("alter role pm25_reader login")
        conn.execute(sql)
        assert conn.execute("select rolcanlogin from pg_roles where rolname = 'pm25_reader'").fetchone()[0]


def test_app_loaders_match_the_views(built_db, monkeypatch):
    from app import data

    # the loaders read through connect_app, which takes APP_DB_URL; pm25_test is the database the fixture built
    monkeypatch.setenv("APP_DB_URL", os.environ["DATABASE_URL"])
    for view, columns in PLAN_COLUMNS.items():
        actual = [r[0] for r in built_db.execute(
            "select column_name from information_schema.columns where table_schema = 'app' and table_name = %s "
            "order by ordinal_position", (view,)).fetchall()]
        assert actual == columns, view
        frame = getattr(data, LOADERS[view])()
        assert list(frame.columns) == columns, view
