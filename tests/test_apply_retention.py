import datetime as dt

import psycopg
import pytest

from scripts.apply_retention import apply_retention

pytestmark = pytest.mark.integration

SCRATCH_CLEAN = "retention_scratch.clean_station_hour"
# bound as parameters: a matched history/clean key must be the exact same timestamp value
NOW = dt.datetime.now(dt.timezone.utc)
OLD = NOW - dt.timedelta(days=100)
RECENT = NOW - dt.timedelta(days=1)


@pytest.fixture
def clean(migrated_db):
    # scratch clean relation: the real clean.clean_station_hour is never touched by these tests
    migrated_db.execute("drop schema if exists retention_scratch cascade")
    migrated_db.execute("create schema retention_scratch")
    migrated_db.execute(
        "create table retention_scratch.clean_station_hour (station_id text not null, hour_utc timestamptz not null)"
    )
    yield migrated_db
    migrated_db.execute("drop schema if exists retention_scratch cascade")


def _history(conn, table, station, when):
    conn.execute(
        f"insert into raw.{table} (station_id, hour_utc, payload, sync_id) values (%s, %s, '{{}}', 1)",
        (station, when),
    )


def _live(conn, table, station, when):
    conn.execute(
        f"insert into raw.{table} (station_id, hour_utc, payload, poll_id) values (%s, %s, '{{}}', 1)",
        (station, when),
    )


def _clean(conn, station, when):
    conn.execute(f"insert into {SCRATCH_CLEAN} (station_id, hour_utc) values (%s, %s)", (station, when))


def _count(conn, table):
    return conn.execute(f"select count(*) from {table}").fetchone()[0]


def test_retention_dry_run_changes_nothing(clean):
    _history(clean, "air4thai_history_hour", "s1", OLD)
    _clean(clean, "s1", OLD)
    _live(clean, "air4thai_station_hour", "s1", OLD)

    counts = apply_retention(clean, 60, execute=False, clean_relation=SCRATCH_CLEAN)

    assert counts["history_hour"] == 1
    assert counts["station_hour"] == 1
    assert _count(clean, "raw.air4thai_history_hour") == 1
    assert _count(clean, "raw.air4thai_station_hour") == 1


def test_retention_never_deletes_history_rows_missing_from_clean(clean):
    _history(clean, "air4thai_history_hour", "s1", OLD)  # old, but no clean row for this key

    counts = apply_retention(clean, 60, execute=True, clean_relation=SCRATCH_CLEAN)

    assert counts["history_hour"] == 0
    assert _count(clean, "raw.air4thai_history_hour") == 1


def test_retention_deletes_old_history_rows_present_in_clean(clean):
    _history(clean, "air4thai_history_hour", "s1", OLD)
    _history(clean, "air4thai_history_revision", "s1", OLD)
    _clean(clean, "s1", OLD)
    _history(clean, "air4thai_history_hour", "s1", RECENT)
    _clean(clean, "s1", RECENT)

    counts = apply_retention(clean, 60, execute=True, clean_relation=SCRATCH_CLEAN)

    assert counts["history_hour"] == 1
    assert counts["history_revision"] == 1
    assert _count(clean, "raw.air4thai_history_hour") == 1
    assert _count(clean, "raw.air4thai_history_revision") == 0
    assert _count(clean, SCRATCH_CLEAN) == 2  # clean is never deleted from


def test_retention_deletes_old_live_rows_by_age(clean):
    _live(clean, "air4thai_station_hour", "s1", OLD)  # no clean row: live rows go by age alone
    _live(clean, "air4thai_revision", "s1", OLD)
    _live(clean, "air4thai_station_hour", "s1", RECENT)

    counts = apply_retention(clean, 60, execute=True, clean_relation=SCRATCH_CLEAN)

    assert counts["station_hour"] == 1
    assert counts["revision"] == 1
    assert _count(clean, "raw.air4thai_station_hour") == 1
    assert _count(clean, "raw.air4thai_revision") == 0


def test_retention_is_idempotent(clean):
    _history(clean, "air4thai_history_hour", "s1", OLD)
    _clean(clean, "s1", OLD)
    _live(clean, "air4thai_station_hour", "s1", OLD)

    apply_retention(clean, 60, execute=True, clean_relation=SCRATCH_CLEAN)
    second = apply_retention(clean, 60, execute=True, clean_relation=SCRATCH_CLEAN)

    assert all(n == 0 for n in second.values())


def test_retention_min_days_is_enforced(clean):
    with pytest.raises(ValueError):
        apply_retention(clean, 29, execute=False, clean_relation=SCRATCH_CLEAN)
    with pytest.raises(ValueError):
        apply_retention(clean, 29, execute=True, clean_relation=SCRATCH_CLEAN)
    assert apply_retention(clean, 30, execute=False, clean_relation=SCRATCH_CLEAN)["station_hour"] == 0


def test_retention_missing_clean_table_fails_and_deletes_nothing(clean):
    _live(clean, "air4thai_station_hour", "s1", OLD)

    with pytest.raises(psycopg.errors.UndefinedTable):
        apply_retention(clean, 60, execute=True, clean_relation="retention_scratch.no_such_table")

    assert _count(clean, "raw.air4thai_station_hour") == 1


def test_retention_matches_mixed_case_raw_ids_to_lower_case_clean(clean):
    # raw keeps the id as received; clean holds the lower-cased id (the join rule is lower() on both sides)
    _history(clean, "air4thai_history_hour", "S1", OLD)
    _history(clean, "air4thai_history_revision", "S1", OLD)
    _clean(clean, "s1", OLD)

    counts = apply_retention(clean, 60, execute=True, clean_relation=SCRATCH_CLEAN)

    assert counts["history_hour"] == 1
    assert counts["history_revision"] == 1
    assert _count(clean, "raw.air4thai_history_hour") == 0
    assert _count(clean, "raw.air4thai_history_revision") == 0


def test_retention_keeps_history_revision_rows_missing_from_clean(clean):
    _history(clean, "air4thai_history_revision", "s1", OLD)  # old revision, key not in clean

    counts = apply_retention(clean, 60, execute=True, clean_relation=SCRATCH_CLEAN)

    assert counts["history_revision"] == 0
    assert _count(clean, "raw.air4thai_history_revision") == 1
