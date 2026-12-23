from datetime import datetime, timezone
from pathlib import Path

import pytest

from src.ingest.history_parse import HistoryHour
from src.ingest.history_store import store_history

SQL_003 = Path(__file__).resolve().parents[1] / "sql" / "003_history_and_trigger.sql"


def _hour(station, hour, value):
    return HistoryHour(
        station_id=station,
        hour_utc=datetime(2026, 12, 22, hour, tzinfo=timezone.utc),
        payload={"pm25": value},
    )


def _sync(conn):
    return conn.execute(
        "insert into ops.history_sync_log (status) values ('running') returning sync_id"
    ).fetchone()[0]


def _raw_md5(conn):
    return conn.execute(
        "select md5(coalesce(string_agg(t::text, '|' order by station_id, hour_utc), '')) "
        "from raw.air4thai_history_hour t"
    ).fetchone()[0]


def _store(conn, sync_id, hours):
    with conn.transaction():
        return store_history(conn, sync_id, hours)


@pytest.mark.integration
def test_first_load_inserts_rows(migrated_db):
    hours = [_hour("s1", 0, 12.5), _hour("s1", 1, None)]
    result = _store(migrated_db, _sync(migrated_db), hours)
    assert result == {"inserted": 2, "existing": 0, "conflicting": 0}
    count = migrated_db.execute("select count(*) from raw.air4thai_history_hour").fetchone()[0]
    assert count == 2


@pytest.mark.integration
def test_second_identical_sync_inserts_nothing(migrated_db):
    hours = [_hour("s1", 0, 12.5), _hour("s1", 1, None)]
    _store(migrated_db, _sync(migrated_db), hours)
    before = _raw_md5(migrated_db)
    result = _store(migrated_db, _sync(migrated_db), hours)
    assert result == {"inserted": 0, "existing": 2, "conflicting": 0}
    assert _raw_md5(migrated_db) == before


@pytest.mark.integration
def test_changed_value_goes_to_revision_and_is_counted(migrated_db):
    _store(migrated_db, _sync(migrated_db), [_hour("s1", 0, 12.5), _hour("s1", 1, 3.0)])
    result = _store(migrated_db, _sync(migrated_db), [_hour("s1", 0, 99.9), _hour("s1", 1, 3.0)])
    assert result == {"inserted": 0, "existing": 1, "conflicting": 1}
    kept = migrated_db.execute(
        "select payload->'pm25' from raw.air4thai_history_hour where hour_utc = '2026-12-22T00:00Z'"
    ).fetchone()[0]
    assert float(kept) == 12.5
    revisions = migrated_db.execute(
        "select count(*) from raw.air4thai_history_revision"
    ).fetchone()[0]
    assert revisions == 1


@pytest.mark.integration
def test_partial_day_inserts_only_returned_hours(migrated_db):
    result = _store(migrated_db, _sync(migrated_db), [_hour("s1", 5, 1.0), _hour("s1", 9, 2.0)])
    assert result["inserted"] == 2
    hours = migrated_db.execute(
        "select count(*) from raw.air4thai_history_hour where station_id = 's1'"
    ).fetchone()[0]
    assert hours == 2


@pytest.mark.integration
def test_migration_003_is_idempotent(migrated_db):
    sql = SQL_003.read_text(encoding="utf-8")
    migrated_db.execute(sql)
    migrated_db.execute(sql)


@pytest.mark.integration
def test_load_runs_inside_a_transaction(migrated_db):
    sync_id = _sync(migrated_db)
    with pytest.raises(RuntimeError):
        with migrated_db.transaction():
            store_history(migrated_db, sync_id, [_hour("s1", 0, 1.0)])
            raise RuntimeError("forced failure after first insert")
    count = migrated_db.execute("select count(*) from raw.air4thai_history_hour").fetchone()[0]
    assert count == 0
