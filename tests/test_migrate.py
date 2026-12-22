import psycopg
import pytest

from src.migrate import apply_migrations, main

EXPECTED_TABLES = {
    "raw.air4thai_station_hour",
    "raw.air4thai_revision",
    "raw.archive_station_day",
    "ref.station",
    "ops.poll_log",
    "ops.schema_version",
}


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


def test_migrate_cli_failure_prints_type_only(monkeypatch, capsys):
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:p@zz-fake.invalid:5432/db?connect_timeout=2")
    assert main(["--target", "local"]) == 1
    out = capsys.readouterr()
    assert "failed:" in out.out
    assert "zz-fake.invalid" not in out.out + out.err
