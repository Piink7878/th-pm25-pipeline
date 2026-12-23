import contextlib
import json
from pathlib import Path
from unittest import mock

import psycopg
import pytest
import requests

from src.ingest.air4thai_parse import parse_payload
from src.ingest.live import main, run_once
from src.probe.air4thai import ProbeError, fetch_live

FIXTURE = Path(__file__).parent / "fixtures" / "air4thai_sample.json"


def load():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def raw_md5(conn):
    return conn.execute(
        "select md5(coalesce(string_agg(t::text, '|' order by station_id, hour_utc), '')) "
        "from raw.air4thai_station_hour t"
    ).fetchone()[0]


def raw_count(conn):
    return conn.execute("select count(*) from raw.air4thai_station_hour").fetchone()[0]


def poll_row(conn, poll_id):
    return conn.execute(
        "select status, error_type, rows_inserted, rows_existing, rows_conflicting, "
        "rows_rejected, rejected_by_reason, finished_at is not null "
        "from ops.poll_log where poll_id = %s",
        (poll_id,),
    ).fetchone()


@pytest.mark.integration
def test_first_run_inserts_rows_and_logs_ok(migrated_db):
    result = run_once(migrated_db, load)
    assert result.status == "ok"
    assert result.rows_inserted == 3
    status, error_type, inserted, existing, conflicting, rejected, _, finished = poll_row(
        migrated_db, result.poll_id
    )
    assert (status, error_type, inserted, existing, conflicting, rejected, finished) == (
        "ok", None, 3, 0, 0, 0, True,
    )


@pytest.mark.integration
def test_second_identical_run_inserts_nothing(migrated_db):
    run_once(migrated_db, load)
    before = raw_md5(migrated_db)
    result = run_once(migrated_db, load)
    assert result.rows_inserted == 0
    assert result.rows_existing == 3
    assert raw_md5(migrated_db) == before


@pytest.mark.integration
def test_changed_payload_is_counted_conflicting_original_kept_and_revision_stored_once(
    migrated_db,
):
    run_once(migrated_db, load)
    changed = load()
    changed["stations"][0]["AQILast"]["PM25"]["value"] = "99.9"

    first = run_once(migrated_db, lambda: changed)
    assert first.rows_conflicting == 1
    assert first.rows_existing == 2
    kept = migrated_db.execute(
        "select payload->>'pm25' from raw.air4thai_station_hour where station_id = 'tst01'"
    ).fetchone()[0]
    assert kept == "12.5"

    second = run_once(migrated_db, lambda: changed)
    assert second.rows_conflicting == 1
    revisions = migrated_db.execute("select count(*) from raw.air4thai_revision").fetchone()[0]
    assert revisions == 1


@pytest.mark.integration
def test_counts_add_up_to_hours(migrated_db):
    changed = load()
    changed["stations"][0]["AQILast"]["PM25"]["value"] = "99.9"
    run_once(migrated_db, load)
    result = run_once(migrated_db, lambda: changed)
    total = result.rows_inserted + result.rows_existing + result.rows_conflicting
    assert total == len(parse_payload(changed).hours)


@pytest.mark.integration
def test_failed_fetch_logs_failed_row_and_inserts_nothing(migrated_db):
    def boom():
        raise ProbeError("request failed: ConnectionError")

    with pytest.raises(ProbeError):
        run_once(migrated_db, boom)
    status, error_type, _, _, _, _, _, finished = migrated_db.execute(
        "select status, error_type, rows_inserted, rows_existing, rows_conflicting, "
        "rows_rejected, rejected_by_reason, finished_at is not null from ops.poll_log"
    ).fetchone()
    assert (status, error_type, finished) == ("failed", "ProbeError", True)
    assert raw_count(migrated_db) == 0


@pytest.mark.integration
def test_request_error_logged_as_probe_error_with_cause_type_only(migrated_db):
    err = requests.exceptions.SSLError("host=zz-fake.invalid certificate verify failed")
    with mock.patch("src.probe.air4thai.requests.get", side_effect=err):
        with pytest.raises(ProbeError):
            run_once(migrated_db, lambda: fetch_live("https://example.invalid/feed"))
    error_type = migrated_db.execute("select error_type from ops.poll_log").fetchone()[0]
    assert error_type == "ProbeError:SSLError"
    logged = migrated_db.execute("select row_to_json(p)::text from ops.poll_log p").fetchone()[0]
    assert "zz-fake" not in logged


@pytest.mark.integration
def test_rejected_rows_counted_by_reason_and_poll_ok(migrated_db):
    payload = load()
    payload["stations"][1]["AQILast"]["time"] = "24:00"
    del payload["stations"][2]["stationID"]
    result = run_once(migrated_db, lambda: payload)
    assert result.status == "ok"
    assert result.rows_rejected == 2
    assert result.rejected_by_reason == {"no_station_id": 1, "bad_timestamp": 1}
    assert result.rows_inserted == 1
    row = poll_row(migrated_db, result.poll_id)
    assert row[5] == 2
    assert row[6] == {"no_station_id": 1, "bad_timestamp": 1}


@pytest.mark.integration
def test_ref_station_keeps_first_seen_at_on_second_run(migrated_db):
    run_once(migrated_db, load)
    first_seen, first_last = migrated_db.execute(
        "select first_seen_at, last_seen_at from ref.station where station_id = 'tst01'"
    ).fetchone()
    renamed = load()
    renamed["stations"][0]["nameEN"] = "Renamed Station"
    run_once(migrated_db, lambda: renamed)
    seen, last, name = migrated_db.execute(
        "select first_seen_at, last_seen_at, name_en from ref.station where station_id = 'tst01'"
    ).fetchone()
    assert seen == first_seen
    assert last >= first_last
    assert name == "Renamed Station"


@pytest.mark.integration
def test_main_success_prints_counts_only(monkeypatch, capsys, migrated_db):
    monkeypatch.setattr("src.ingest.live.fetch_live", lambda url, verify: load())
    assert main(["--target", "local"]) == 0
    out = capsys.readouterr().out
    assert "inserted=3" in out
    assert "tst01" not in out


@pytest.mark.integration
def test_main_failure_prints_type_only(monkeypatch, capsys, migrated_db):
    def unreachable(url, verify):
        raise requests.ConnectionError("host=zz-fake.invalid")

    monkeypatch.setattr("src.ingest.live.fetch_live", unreachable)
    assert main(["--target", "local"]) == 1
    captured = capsys.readouterr()
    assert "failed: ConnectionError" in captured.out
    assert "zz-fake.invalid" not in captured.out + captured.err
    logged = migrated_db.execute("select row_to_json(p)::text from ops.poll_log p").fetchall()
    assert logged and all("zz-fake.invalid" not in r[0] for r in logged)


class _FailingBookkeepingConn:
    """Fake connection: the failed-status write and rollback both raise, so only the original error can surface."""

    def transaction(self):
        return contextlib.nullcontext()

    def rollback(self):
        raise psycopg.OperationalError("connection is closed")

    def execute(self, sql, params=None):
        if "status = 'failed'" in sql:
            raise OSError("bookkeeping write failed")
        return _Cursor()


class _Cursor:
    def fetchone(self):
        return (1,)


def test_bookkeeping_failure_does_not_mask_original_error():
    conn = _FailingBookkeepingConn()

    def broken_fetch():
        raise ValueError("original fetch error")

    with pytest.raises(ValueError, match="original fetch error"):
        run_once(conn, broken_fetch)


def test_missing_pem_ends_with_failed_type_and_exit_1(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr("src.tls.PINNED_CERTS", tmp_path / "missing.pem")
    assert main(["--target", "local"]) == 1
    assert capsys.readouterr().out.strip() == "failed: FileNotFoundError"


@pytest.mark.integration
def test_phase3_failure_leaves_no_partial_rows_and_poll_failed(monkeypatch, migrated_db):
    from src.ingest import live

    real_store = live._store

    def store_then_fail(conn, poll_id, parsed):
        real_store(conn, poll_id, parsed)
        raise RuntimeError("injected write failure")

    monkeypatch.setattr(live, "_store", store_then_fail)
    with pytest.raises(RuntimeError):
        run_once(migrated_db, load)
    assert raw_count(migrated_db) == 0
    assert migrated_db.execute("select count(*) from ref.station").fetchone()[0] == 0
    status, error_type, _, _, _, _, _, finished = migrated_db.execute(
        "select status, error_type, rows_inserted, rows_existing, rows_conflicting, "
        "rows_rejected, rejected_by_reason, finished_at is not null from ops.poll_log"
    ).fetchone()
    assert (status, error_type, finished) == ("failed", "RuntimeError", True)


@pytest.mark.integration
def test_conflicting_payload_stores_first_in_raw_and_later_in_revision(migrated_db):
    run_once(migrated_db, load)
    changed = load()
    changed["stations"][0]["AQILast"]["PM25"]["value"] = "99.9"
    run_once(migrated_db, lambda: changed)
    kept = migrated_db.execute(
        "select payload->>'pm25' from raw.air4thai_station_hour where station_id = 'tst01'"
    ).fetchone()[0]
    revised = migrated_db.execute(
        "select payload->>'pm25' from raw.air4thai_revision where station_id = 'tst01'"
    ).fetchone()[0]
    assert (kept, revised) == ("12.5", "99.9")


@pytest.mark.integration
def test_main_removes_ca_bundle_after_run(monkeypatch, migrated_db, tmp_path):
    from src.ingest import live

    bundles = []

    def make_bundle():
        path = tmp_path / f"bundle{len(bundles)}.pem"
        path.write_text("", encoding="utf-8")
        bundles.append(path)
        return str(path)

    monkeypatch.setattr(live, "ca_bundle", make_bundle)
    monkeypatch.setattr(live, "fetch_live", lambda url, verify: load())
    assert main(["--target", "local"]) == 0
    assert len(bundles) == 1
    assert not bundles[0].exists()


@pytest.mark.integration
def test_poll_log_records_trigger(migrated_db):
    scheduled = run_once(migrated_db, load, trigger="schedule")
    default = run_once(migrated_db, lambda: load())
    rows = dict(
        migrated_db.execute("select poll_id, trigger from ops.poll_log").fetchall()
    )
    assert rows[scheduled.poll_id] == "schedule"
    assert rows[default.poll_id] is None
