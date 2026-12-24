from datetime import date, datetime, timedelta, timezone

import pytest

import src.ingest.history as history
from src.ingest.history import (
    HISTORY_URL,
    MAX_DAYS_PER_REQUEST,
    USER_AGENT,
    HistoryFetchError,
    auto_hours,
    chunk_windows,
    fetch_history,
    main,
    plan_requests,
    run_sync,
    stalest_first,
    window_dates,
)

NOW = datetime(2026, 12, 23, 10, 0, tzinfo=timezone.utc)  # 17:00 Bangkok


class FakeFetch:
    """Returns 24 hourly rows per day for the window; raises for ids in `fail`."""

    def __init__(self, fail=()):
        self.fail = set(fail)
        self.calls = []

    def __call__(self, station_id, sdate, edate):
        self.calls.append((station_id, sdate, edate))
        if station_id in self.fail:
            raise HistoryFetchError("request failed: OSError")
        data = []
        day = sdate
        while day <= edate:
            for hour in range(24):
                data.append({"DATETIMEDATA": f"{day.isoformat()} {hour:02d}:00:00", "PM25": 12.0})
            day += timedelta(days=1)
        return {"result": "success", "error": None,
                "stations": [{"stationID": station_id, "data": data}]}


def _no_sleep(_seconds):
    return None


def _add_stations(conn, ids, station_type="AIR4THAI"):
    for sid in ids:
        conn.execute(
            "insert into ref.station (station_id, station_type, first_seen_at, last_seen_at) "
            "values (%s, %s, now(), now())",
            (sid, station_type),
        )


def _sync_row(conn, sync_id):
    return conn.execute(
        "select status, error_type, github_run_id, trigger, mode, requests_made, requests_failed, "
        "rows_inserted, stations_requested, hit_request_cap, finished_at is not null "
        "from ops.history_sync_log where sync_id = %s",
        (sync_id,),
    ).fetchone()


def test_plan_requests_newest_window_first_and_caps():
    windows = [(date(2026, 12, 18), date(2026, 12, 19)), (date(2026, 12, 20), date(2026, 12, 21))]
    plan, capped = plan_requests(["A", "B"], windows, max_requests=3)
    assert plan == [
        ("A", date(2026, 12, 20), date(2026, 12, 21)),
        ("B", date(2026, 12, 20), date(2026, 12, 21)),
        ("A", date(2026, 12, 18), date(2026, 12, 19)),
    ]
    assert capped is True
    plan, capped = plan_requests(["A", "B"], windows, max_requests=10)
    assert len(plan) == 4
    assert capped is False


def test_plan_requests_oldest_first_for_since_backfill():
    windows = [(date(2026, 12, 18), date(2026, 12, 19)), (date(2026, 12, 20), date(2026, 12, 21))]
    plan, _ = plan_requests(["A"], windows, max_requests=10, oldest_first=True)
    assert [p[1] for p in plan] == [date(2026, 12, 18), date(2026, 12, 20)]


def test_chunk_windows_respects_max_days():
    chunks = chunk_windows(date(2026, 12, 1), date(2026, 12, 20), MAX_DAYS_PER_REQUEST)
    assert chunks == [
        (date(2026, 12, 1), date(2026, 12, 7)),
        (date(2026, 12, 8), date(2026, 12, 14)),
        (date(2026, 12, 15), date(2026, 12, 20)),
    ]
    assert all((e - s).days + 1 <= MAX_DAYS_PER_REQUEST for s, e in chunks)
    assert chunk_windows(date(2026, 12, 5), date(2026, 12, 5), 7) == [(date(2026, 12, 5), date(2026, 12, 5))]


def test_auto_window_is_one_request_per_station_at_the_cap():
    for offset in range(0, 24 * 8, 5):
        now = NOW + timedelta(hours=offset)
        assert len(window_dates(now, (MAX_DAYS_PER_REQUEST - 1) * 24)) == 1


def test_hours_window_uses_bkk_dates():
    now = datetime(2026, 12, 22, 18, 0, tzinfo=timezone.utc)  # 01:00 on 2026-12-23 in Bangkok
    assert window_dates(now, 24) == [(date(2026, 12, 22), date(2026, 12, 23))]


def test_fetch_history_sends_generic_user_agent_and_no_credentials(monkeypatch):
    seen = {}

    class Resp:
        status_code = 200
        content = b'{"result": "success", "stations": []}'
        headers = {}

    def stub_get(url, **kwargs):
        seen.update(url=url, **kwargs)
        return Resp()

    monkeypatch.setattr(history.requests, "get", stub_get)
    payload = fetch_history("AB1t", "2026-12-20", "2026-12-21", verify="bundle.pem")
    assert payload["result"] == "success"
    assert seen["url"] == HISTORY_URL
    assert seen["headers"] == {"User-Agent": USER_AGENT} == {"User-Agent": "th-pm25-pipeline (portfolio project)"}
    assert set(seen) == {"url", "params", "headers", "timeout", "verify"}
    assert seen["params"] == {
        "stationID": "AB1t", "param": "PM25", "type": "hr",
        "sdate": "2026-12-20", "edate": "2026-12-21", "stime": "00", "etime": "23",
    }
    assert seen["verify"] == "bundle.pem"


def test_fetch_history_errors_carry_type_or_status_only(monkeypatch):
    class Resp:
        status_code = 503
        content = b"<html>zz-fake.invalid</html>"
        headers = {}

    monkeypatch.setattr(history.requests, "get", lambda url, **kw: Resp())
    with pytest.raises(HistoryFetchError) as exc:
        fetch_history("AB1t", "2026-12-20", "2026-12-20", verify=True)
    assert str(exc.value) == "HTTP 503"


@pytest.mark.integration
def test_cap_hit_marks_partial_and_next_run_starts_with_stalest(migrated_db):
    _add_stations(migrated_db, ["AB1t", "AB2t", "AB3t", "AB4t"])
    _add_stations(migrated_db, ["MB9t"], station_type="MOBILE")
    window = [(date(2026, 12, 20), date(2026, 12, 20))]
    result = run_sync(migrated_db, FakeFetch(), ["AB1t", "AB2t", "AB3t", "AB4t"], window,
                      now=NOW, max_requests=2, sleep=_no_sleep)
    assert result.status == "partial"
    assert result.hit_request_cap is True
    assert result.requests_made == 2
    order = stalest_first(migrated_db)
    assert "MB9t" not in order
    assert order[:2] == ["AB3t", "AB4t"]


@pytest.mark.integration
def test_consecutive_failures_abort_the_run(migrated_db):
    ids = [f"AB{i}t" for i in range(10)]
    result = run_sync(migrated_db, FakeFetch(fail=ids), ids,
                      [(date(2026, 12, 20), date(2026, 12, 20))], now=NOW, sleep=_no_sleep)
    assert result.status == "failed"
    assert result.error_type == "HistoryFetchError"
    assert result.requests_made == 8
    assert result.requests_failed == 8
    row = _sync_row(migrated_db, result.sync_id)
    assert row[0:2] == ("failed", "HistoryFetchError")


@pytest.mark.integration
def test_single_station_failure_is_counted_not_fatal(migrated_db):
    ids = ["AB1t", "AB2t", "AB3t"]
    result = run_sync(migrated_db, FakeFetch(fail=["AB2t"]), ids,
                      [(date(2026, 12, 20), date(2026, 12, 20))], now=NOW, sleep=_no_sleep)
    assert result.status == "ok"
    assert result.requests_made == 3
    assert result.requests_failed == 1
    assert result.rows_inserted == 48


@pytest.mark.integration
def test_wall_clock_budget_stops_run_as_partial(migrated_db):
    ticks = iter(range(0, 10_000, 100))
    ids = ["AB1t", "AB2t", "AB3t", "AB4t"]
    result = run_sync(migrated_db, FakeFetch(), ids, [(date(2026, 12, 20), date(2026, 12, 20))],
                      now=NOW, max_seconds=250, sleep=_no_sleep, clock=lambda: next(ticks))
    assert result.status == "partial"
    assert result.hit_request_cap is True
    assert result.requests_made == 2


@pytest.mark.integration
def test_sync_sleeps_between_requests(migrated_db):
    sleeps = []
    ids = ["AB1t", "AB2t", "AB3t"]
    result = run_sync(migrated_db, FakeFetch(), ids, [(date(2026, 12, 20), date(2026, 12, 20))],
                      now=NOW, delay=0.5, sleep=sleeps.append)
    assert sleeps == [0.5, 0.5]
    assert result.requests_made == 3


@pytest.mark.integration
def test_min_gap_skips_when_recent_ok_sync_exists(migrated_db, capsys):
    migrated_db.execute(
        "insert into ops.history_sync_log (status, finished_at) values ('ok', now() - interval '1 hour')"
    )
    before = migrated_db.execute("select count(*) from ops.history_sync_log").fetchone()[0]
    assert main(["--target", "local", "--hours", "24", "--min-gap-hours", "5"]) == 0
    assert capsys.readouterr().out.strip() == "skipped: recent sync"
    assert migrated_db.execute("select count(*) from ops.history_sync_log").fetchone()[0] == before


def test_hours_and_since_are_mutually_exclusive(capsys):
    with pytest.raises(SystemExit):
        main(["--target", "local", "--hours", "24", "--since", "2026-12-01"])
    for bad in ("0", "745"):
        with pytest.raises(SystemExit):
            main(["--target", "local", "--hours", bad])


@pytest.mark.parametrize("bad", ["0", "-1", "251", "1000000", "many"])
def test_max_requests_is_bounded_to_1_250(bad, capsys):
    # a negative value would slice pairs[:-n] and a large one would pass the 250 cap
    with pytest.raises(SystemExit):
        main(["--target", "local", "--max-requests", bad])
    assert "max-requests" in capsys.readouterr().err


def test_explicit_auto_hours_with_since_is_rejected(capsys):
    with pytest.raises(SystemExit):
        main(["--target", "local", "--hours", "auto", "--since", "2026-12-01"])
    assert "mutually exclusive" in capsys.readouterr().err


@pytest.mark.integration
def test_auto_hours_widens_after_a_gap_caps_and_ignores_partial_syncs(migrated_db):
    assert auto_hours(migrated_db, NOW) == 48
    migrated_db.execute(
        "insert into ops.history_sync_log (status, finished_at) values "
        "('ok', %s), ('partial', %s)",
        (NOW - timedelta(hours=30), NOW - timedelta(hours=1)),
    )
    assert auto_hours(migrated_db, NOW) == 54
    migrated_db.execute("delete from ops.history_sync_log")
    migrated_db.execute(
        "insert into ops.history_sync_log (status, finished_at) values ('ok', %s)",
        (NOW - timedelta(days=10),),
    )
    assert auto_hours(migrated_db, NOW) == (MAX_DAYS_PER_REQUEST - 1) * 24


@pytest.mark.integration
def test_capped_since_backfill_resumes_oldest_first(migrated_db):
    _add_stations(migrated_db, ["AB1t", "AB2t"])
    windows = [(date(2026, 12, d), date(2026, 12, d)) for d in (1, 2, 3)]
    first = FakeFetch()
    run_sync(migrated_db, first, ["AB1t", "AB2t"], windows, now=NOW, max_requests=2,
             mode="since", sleep=_no_sleep)
    assert [c[1] for c in first.calls] == [date(2026, 12, 1), date(2026, 12, 1)]
    second = FakeFetch()
    result = run_sync(migrated_db, second, ["AB1t", "AB2t"], windows, now=NOW, max_requests=2,
                      mode="since", sleep=_no_sleep)
    assert second.calls == [
        ("AB1t", date(2026, 12, 2), date(2026, 12, 2)),
        ("AB2t", date(2026, 12, 2), date(2026, 12, 2)),
    ]
    assert result.status == "partial"


@pytest.mark.integration
def test_sync_log_row_has_counts_and_trigger(migrated_db):
    ids = ["AB1t", "AB2t"]
    result = run_sync(migrated_db, FakeFetch(), ids, [(date(2026, 12, 20), date(2026, 12, 20))],
                      now=NOW, sleep=_no_sleep, github_run_id="4242", trigger="schedule")
    assert result.status == "ok"
    assert _sync_row(migrated_db, result.sync_id) == (
        "ok", None, "4242", "schedule", "window", 2, 0, 48, 2, False, True,
    )


@pytest.mark.integration
def test_main_success_prints_counts_line(migrated_db, monkeypatch, capsys):
    _add_stations(migrated_db, ["AB1t", "AB2t"])

    def empty(station_id, sdate, edate, verify, timeout=20):
        return {"stations": [{"stationID": station_id, "data": []}]}

    monkeypatch.setattr(history, "fetch_history", empty)
    assert main(["--target", "local", "--hours", "24", "--delay", "0"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("ok: requests=2 failed=0 inserted=0 existing=0 conflicting=0 rejected=0")


@pytest.mark.integration
def test_main_failure_prints_type_only(migrated_db, monkeypatch, capsys):
    _add_stations(migrated_db, [f"AB{i}t" for i in range(9)])

    def refuse(station_id, sdate, edate, verify, timeout=20):
        raise OSError("zz-fake.invalid")

    monkeypatch.setattr(history, "fetch_history", refuse)
    assert main(["--target", "local", "--hours", "24", "--delay", "0"]) == 1
    captured = capsys.readouterr()
    assert captured.out.strip() == "failed: OSError"
    assert "zz-fake" not in captured.out + captured.err


def test_hours_auto_alone_resolves_through_auto_hours(monkeypatch, capsys):
    # regression: "--hours auto" used to reach window_dates() as the string "auto"
    seen = {}

    class FakeConn:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    class Result:
        status, error_type = "ok", None
        requests_made = requests_failed = rows_inserted = rows_existing = 0
        rows_conflicting = rows_rejected = 0

    monkeypatch.setattr(history, "ca_bundle", lambda: None)
    monkeypatch.setattr(history, "connect_target", lambda target: FakeConn())
    monkeypatch.setattr(history, "auto_hours", lambda conn, now: 48)
    monkeypatch.setattr(history, "stalest_first", lambda conn: [])
    monkeypatch.setattr(
        history, "window_dates", lambda now, hours: seen.setdefault("hours", hours) and []
    )
    monkeypatch.setattr(history, "run_sync", lambda *a, **k: Result())
    assert main(["--target", "local", "--hours", "auto"]) == 0
    assert seen["hours"] == 48


@pytest.mark.integration
def test_run_sync_marks_running_row_failed_on_base_exception(migrated_db):
    def interrupted(sid, start, end):
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        run_sync(migrated_db, interrupted, ["AB1t"], [(date(2026, 12, 20), date(2026, 12, 20))],
                 now=NOW, sleep=_no_sleep)
    row = migrated_db.execute(
        "select status, error_type, finished_at is not null from ops.history_sync_log "
        "order by sync_id desc limit 1"
    ).fetchone()
    assert row == ("failed", "KeyboardInterrupt", True)


@pytest.mark.integration
def test_stations_requested_counts_only_requested_stations_when_capped(migrated_db):
    ids = ["AB1t", "AB2t", "AB3t", "AB4t"]
    _add_stations(migrated_db, ids)
    result = run_sync(migrated_db, FakeFetch(), ids, [(date(2026, 12, 20), date(2026, 12, 20))],
                      now=NOW, max_requests=2, sleep=_no_sleep)
    assert result.hit_request_cap is True
    assert _sync_row(migrated_db, result.sync_id)[8] == 2
