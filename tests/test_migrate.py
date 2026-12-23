import psycopg
import pytest

from src.migrate import DEFAULT_DIR, apply_migrations, main

EXPECTED_TABLES = {
    "raw.air4thai_station_hour",
    "raw.air4thai_revision",
    "raw.archive_station_day",
    "raw.air4thai_history_hour",
    "raw.air4thai_history_revision",
    "ops.history_sync_log",
    "ref.station",
    "ops.poll_log",
    "ops.schema_version",
    "ops.dbt_run",
}
MIGRATION_FILES = sorted(p.name for p in DEFAULT_DIR.glob("[0-9][0-9][0-9]_*.sql"))


@pytest.mark.integration
def test_apply_migrations_creates_tables(migrated_db):
    rows = migrated_db.execute(
        "select table_schema || '.' || table_name from information_schema.tables "
        "where table_schema in ('raw', 'ref', 'ops')"
    ).fetchall()
    assert {r[0] for r in rows} == EXPECTED_TABLES


@pytest.mark.integration
def test_apply_migrations_is_idempotent(migrated_db):
    assert apply_migrations(migrated_db) == []


@pytest.mark.integration
def test_raw_primary_key_rejects_duplicate_station_hour(migrated_db):
    insert = (
        "insert into raw.air4thai_station_hour (station_id, hour_utc, payload, poll_id) "
        "values ('s1', '2026-01-01T00:00:00Z', '{}', 1)"
    )
    with migrated_db.transaction():
        migrated_db.execute(insert)
    with pytest.raises(psycopg.errors.UniqueViolation):
        with migrated_db.transaction():
            migrated_db.execute(insert)


@pytest.mark.integration
def test_apply_first_run_returns_001_and_releases_lock(migrated_db):
    with migrated_db.transaction():
        migrated_db.execute("drop schema if exists raw, ref, ops cascade")
    assert apply_migrations(migrated_db) == MIGRATION_FILES
    held = migrated_db.execute(
        "select count(*) from pg_locks where locktype = 'advisory' and objid = 4242"
    ).fetchone()[0]
    assert held == 0


def test_migrate_cli_failure_prints_type_only(monkeypatch, capsys):
    # 127.0.0.1 on an unused port fails fast (no DNS); the user and db names must not leak
    monkeypatch.setenv(
        "DATABASE_URL", "postgresql://fakeuser:pw@127.0.0.1:1/fakedb?connect_timeout=2"
    )
    assert main(["--target", "local"]) == 1
    out = capsys.readouterr()
    assert "failed:" in out.out
    assert "fakeuser" not in out.out + out.err
    assert "fakedb" not in out.out + out.err
