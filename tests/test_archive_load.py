from datetime import date

import pytest

from src.ingest.archive_load import load_archive
from src.ingest.archive_parse import ParsedArchive, StationDay


def _parsed(days):
    return ParsedArchive(
        days=days, encoding="utf-8", date_order="DMY", rows_read=0, blank_rows=0,
        duplicate_dates=0, code_merge_conflicts=0, non_numeric_cells=0, out_of_range_cells=0,
    )


def _days(n):
    return [StationDay(f"s{i % 3}", date(2023, 1, 1 + i), float(i)) for i in range(n)]


def _md5(conn):
    return conn.execute(
        "select md5(coalesce(string_agg(t::text, '|' order by station_id, date_bkk), '')) "
        "from raw.archive_station_day t"
    ).fetchone()[0]


@pytest.mark.integration
def test_load_inserts_then_second_run_changes_nothing(migrated_db):
    parsed = _parsed(_days(6))
    assert load_archive(migrated_db, parsed, "a.csv") == {"inserted": 6, "updated": 0, "unchanged": 0}
    before = _md5(migrated_db)
    assert load_archive(migrated_db, parsed, "a.csv") == {"inserted": 0, "updated": 0, "unchanged": 6}
    assert _md5(migrated_db) == before


@pytest.mark.integration
def test_corrected_value_is_updated_and_counted(migrated_db):
    load_archive(migrated_db, _parsed(_days(3)), "a.csv")
    corrected = _days(3)
    corrected[1] = StationDay(corrected[1].station_id, corrected[1].date_bkk, 99.5)
    assert load_archive(migrated_db, _parsed(corrected), "a.csv") == {
        "inserted": 0, "updated": 1, "unchanged": 2,
    }
    value = migrated_db.execute(
        "select pm25 from raw.archive_station_day where station_id = %s and date_bkk = %s",
        (corrected[1].station_id, corrected[1].date_bkk),
    ).fetchone()[0]
    assert value == pytest.approx(99.5)


@pytest.mark.integration
def test_out_of_range_value_is_stored_not_dropped(migrated_db):
    days = [StationDay("s9", date(2023, 6, 1), 5000.0)]
    assert load_archive(migrated_db, _parsed(days), "a.csv")["inserted"] == 1
    stored = migrated_db.execute("select pm25 from raw.archive_station_day").fetchone()[0]
    assert stored == pytest.approx(5000.0)
