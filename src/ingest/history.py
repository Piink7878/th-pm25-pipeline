"""Capped, sequential sync of the Air4Thai history service into raw.air4thai_history_hour.

Run: python -m src.ingest.history --target local|supabase [--hours N | --since YYYY-MM-DD]
     [--max-requests 250] [--delay 0.5] [--min-gap-hours H]
Prints aggregates only (counts and status). Hosts, URLs, station ids and values are never printed.
"""

import argparse
import json
import math
import os
import time
from dataclasses import dataclass, field
from datetime import date, datetime, time as dtime, timedelta, timezone
from typing import Callable

import psycopg
import requests
from psycopg.types.json import Jsonb

from src.ingest.history_parse import BANGKOK, REJECT_REASONS, parse_history
from src.ingest.history_store import store_history
from src.probe.air4thai import AIR4THAI_URL
from src.target import add_target_argument, connect_target
from src.tls import ca_bundle

HISTORY_URL = AIR4THAI_URL.rsplit("/services/", 1)[0] + "/forweb/getHistoryData.php"
USER_AGENT = "th-pm25-pipeline (portfolio project)"
MAX_DAYS_PER_REQUEST = 7  # operational value; the probe measured 60 for one station (docs/findings/history.md)
REQUEST_CAP = 250
CONSECUTIVE_FAILURE_LIMIT = 8
HOURS_PER_DAY = 24
MAX_HOURS = 744
AUTO_MIN_HOURS = 48
AUTO_MARGIN_HOURS = 24
AUTO_MAX_HOURS = (MAX_DAYS_PER_REQUEST - 1) * 24  # one request per station, always


class HistoryFetchError(Exception):
    """A failed history request; the message holds the type or status only."""


@dataclass
class SyncResult:
    sync_id: int
    status: str
    error_type: str | None
    requests_made: int
    requests_failed: int
    rows_inserted: int
    rows_existing: int
    rows_conflicting: int
    rows_rejected: int
    rejected_by_reason: dict[str, int] = field(default_factory=dict)
    hit_request_cap: bool = False
    max_hour_utc: datetime | None = None


def fetch_history(station_id: str, sdate: str, edate: str, verify, timeout: int = 20) -> dict:
    params = {
        "stationID": station_id, "param": "PM25", "type": "hr",
        "sdate": sdate, "edate": edate, "stime": "00", "etime": "23",
    }
    try:
        resp = requests.get(
            HISTORY_URL, params=params, headers={"User-Agent": USER_AGENT},
            timeout=timeout, verify=verify,
        )
    except requests.RequestException as exc:
        # exception text can contain the host, so only the type is kept
        raise HistoryFetchError(f"request failed: {type(exc).__name__}") from None
    if resp.status_code != 200:
        raise HistoryFetchError(f"HTTP {resp.status_code}")
    try:
        return json.loads(resp.content)
    except ValueError as exc:
        raise HistoryFetchError("body is not JSON") from exc


def chunk_windows(start: date, end: date, max_days: int) -> list[tuple[date, date]]:
    """Inclusive date ranges of at most max_days days covering start..end."""
    out = []
    day = start
    while day <= end:
        last = min(day + timedelta(days=max_days - 1), end)
        out.append((day, last))
        day = last + timedelta(days=1)
    return out


def _bkk_date(moment: datetime) -> date:
    return moment.astimezone(BANGKOK).date()


def _bkk_midnight(day: date) -> datetime:
    return datetime.combine(day, dtime(), tzinfo=BANGKOK)


def window_dates(now: datetime, hours: int) -> list[tuple[date, date]]:
    """Bangkok date windows covering the last `hours` hours (one window when hours <= the cap)."""
    return chunk_windows(_bkk_date(now - timedelta(hours=hours)), _bkk_date(now), MAX_DAYS_PER_REQUEST)


def plan_requests(
    stations: list[str],
    windows: list[tuple[date, date]],
    max_requests: int,
    oldest_first: bool = False,
    skip: Callable[[str, date, date], bool] | None = None,
) -> tuple[list[tuple[str, date, date]], bool]:
    ordered = sorted(windows, key=lambda w: w[0], reverse=not oldest_first)
    pairs = [
        (sid, start, end)
        for start, end in ordered
        for sid in stations
        if not (skip and skip(sid, start, end))
    ]
    return pairs[:max_requests], len(pairs) > max_requests


def stalest_first(conn: psycopg.Connection) -> list[str]:
    # history raw stores lower-cased ids (parse_history), so the join is case-insensitive
    return [
        r[0]
        for r in conn.execute(
            "select s.station_id from ref.station s "
            "left join (select lower(station_id) as sid, max(hour_utc) as mh "
            "from raw.air4thai_history_hour group by 1) h on h.sid = lower(s.station_id) "
            "where s.station_type is distinct from 'MOBILE' "
            "order by h.mh asc nulls first, s.station_id"
        ).fetchall()
    ]


def auto_hours(conn: psycopg.Connection, now: datetime) -> int:
    last_ok = conn.execute(
        "select max(finished_at) from ops.history_sync_log where status = 'ok'"
    ).fetchone()[0]
    if last_ok is None:
        return AUTO_MIN_HOURS
    gap = math.ceil((now - last_ok).total_seconds() / 3600) + AUTO_MARGIN_HOURS
    return min(max(AUTO_MIN_HOURS, gap), AUTO_MAX_HOURS)


def _recent_sync(conn: psycopg.Connection, now: datetime, gap_hours: float) -> bool:
    return conn.execute(
        "select exists(select 1 from ops.history_sync_log "
        "where status in ('ok', 'partial') and finished_at > %s)",
        (now - timedelta(hours=gap_hours),),
    ).fetchone()[0]


def _since_skip(conn: psycopg.Connection, windows, now: datetime):
    """A (station, window) pair is done when every day in it is complete in raw; today is never done."""
    lo = _bkk_midnight(min(s for s, _ in windows))
    hi = _bkk_midnight(max(e for _, e in windows) + timedelta(days=1))
    counts = {
        (sid, day): n
        for sid, day, n in conn.execute(
            "select station_id, (hour_utc at time zone 'Asia/Bangkok')::date, count(*) "
            "from raw.air4thai_history_hour where hour_utc >= %s and hour_utc < %s group by 1, 2",
            (lo, hi),
        ).fetchall()
    }
    today = _bkk_date(now)

    # shortcut: a station-day that never reaches 24 rows is never "done", so a capped --since backfill
    # can stall on it; upgrade by tracking per-window completion (one ledger row per station and window)
    def done(sid: str, start: date, end: date) -> bool:
        if end >= today:
            return False
        days = [start + timedelta(days=i) for i in range((end - start).days + 1)]
        return all(counts.get((sid.lower(), d), 0) >= HOURS_PER_DAY for d in days)

    return done


def run_sync(
    conn: psycopg.Connection,
    fetch: Callable[[str, date, date], dict],
    stations: list[str],
    windows: list[tuple[date, date]],
    *,
    now: datetime,
    max_requests: int = REQUEST_CAP,
    delay: float = 0.5,
    max_seconds: float = 900,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
    github_run_id: str | None = None,
    trigger: str | None = None,
    mode: str = "window",
) -> SyncResult:
    oldest_first = mode == "since"
    skip = _since_skip(conn, windows, now) if oldest_first else None
    pairs, capped = plan_requests(stations, windows, max_requests, oldest_first, skip)
    fetched_from = _bkk_midnight(min(s for s, _ in windows))
    fetched_to = _bkk_midnight(max(e for _, e in windows) + timedelta(days=1))
    with conn.transaction():
        sync_id = conn.execute(
            "insert into ops.history_sync_log (status, github_run_id, trigger, mode, "
            "window_start_utc, window_end_utc, stations_requested) "
            "values ('running', %s, %s, %s, %s, %s, %s) returning sync_id",
            (github_run_id, trigger, mode, fetched_from, fetched_to, len({sid for sid, _, _ in pairs})),
        ).fetchone()[0]

    made = failed = inserted = existing = conflicting = 0
    reasons = dict.fromkeys(REJECT_REASONS, 0)
    max_hour = None
    status, error_type = "ok", None
    stopped_for_time = False
    consecutive = 0
    requested: set[str] = set()
    began = clock()

    def finish(status: str, error_type: str | None) -> None:
        hit_cap = capped or stopped_for_time
        rejected = sum(reasons.values())
        with conn.transaction():
            conn.execute(
                "update ops.history_sync_log set status = %s, error_type = %s, finished_at = now(), "
                "requests_made = %s, requests_failed = %s, rows_inserted = %s, rows_existing = %s, "
                "rows_conflicting = %s, rows_rejected = %s, rejected_by_reason = %s, "
                "hit_request_cap = %s, max_hour_utc = %s, stations_requested = %s where sync_id = %s",
                (status, error_type, made, failed, inserted, existing, conflicting, rejected,
                 Jsonb(reasons), hit_cap, max_hour, len(requested), sync_id),
            )

    try:
        for sid, start, end in pairs:
            if clock() - began >= max_seconds:
                stopped_for_time = True
                break
            if made:
                sleep(delay)
            made += 1
            requested.add(sid)
            try:
                parsed = parse_history(fetch(sid, start, end), sid, now)
            except Exception as exc:
                failed += 1
                consecutive += 1
                last_error = type(exc).__name__
                if consecutive >= CONSECUTIVE_FAILURE_LIMIT:
                    status, error_type = "failed", last_error
                    break
                continue
            consecutive = 0
            with conn.transaction():
                counts = store_history(conn, sync_id, parsed.hours)
            inserted += counts["inserted"]
            existing += counts["existing"]
            conflicting += counts["conflicting"]
            for reason, n in parsed.rejected.items():
                reasons[reason] += n
            for h in parsed.hours:
                if max_hour is None or h.hour_utc > max_hour:
                    max_hour = h.hour_utc
    except Exception as exc:
        # a bookkeeping or database error ends the run; only its type is recorded
        status, error_type = "failed", type(exc).__name__
    except BaseException as exc:
        # Ctrl-C or SystemExit must not leave the row 'running'; the interrupt still propagates
        try:
            finish("failed", type(exc).__name__)
        except Exception:
            pass  # a broken connection must not mask the interrupt
        raise

    if status != "failed" and (capped or stopped_for_time):
        status = "partial"
    finish(status, error_type)
    rejected = sum(reasons.values())
    return SyncResult(
        sync_id=sync_id, status=status, error_type=error_type, requests_made=made,
        requests_failed=failed, rows_inserted=inserted, rows_existing=existing,
        rows_conflicting=conflicting, rows_rejected=rejected, rejected_by_reason=reasons,
        hit_request_cap=capped or stopped_for_time, max_hour_utc=max_hour,
    )


def _hours_arg(text: str):
    if text == "auto":
        return text
    try:
        value = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError("hours must be an integer 1..744 or auto") from None
    if not 1 <= value <= MAX_HOURS:
        raise argparse.ArgumentTypeError("hours must be an integer 1..744 or auto")
    return value


def _max_requests_arg(text: str) -> int:
    try:
        value = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"max-requests must be an integer 1..{REQUEST_CAP}") from None
    if not 1 <= value <= REQUEST_CAP:
        raise argparse.ArgumentTypeError(f"max-requests must be an integer 1..{REQUEST_CAP}")
    return value


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m src.ingest.history")
    add_target_argument(parser)
    parser.add_argument("--hours", type=_hours_arg, default=None)  # None means auto
    parser.add_argument("--since", type=date.fromisoformat)
    parser.add_argument("--max-requests", type=_max_requests_arg, default=REQUEST_CAP)
    parser.add_argument("--delay", type=float, default=0.5)
    parser.add_argument("--min-gap-hours", type=float, default=0)
    args = parser.parse_args(argv)
    if args.since is not None and args.hours is not None:
        parser.error("--hours and --since are mutually exclusive")
    now = datetime.now(timezone.utc)
    if args.since is not None and args.since > _bkk_date(now):
        parser.error("--since is after today (Bangkok)")

    bundle = None
    result = None
    try:
        bundle = ca_bundle()
        with connect_target(args.target) as conn:
            if args.min_gap_hours > 0 and _recent_sync(conn, now, args.min_gap_hours):
                print("skipped: recent sync")
                return 0
            if args.since is not None:
                windows = chunk_windows(args.since, _bkk_date(now), MAX_DAYS_PER_REQUEST)
                mode = "since"
            else:
                hours = auto_hours(conn, now) if args.hours in (None, "auto") else args.hours
                windows = window_dates(now, hours)
                mode = "window"
            result = run_sync(
                conn,
                lambda sid, s, e: fetch_history(sid, s.isoformat(), e.isoformat(), verify=bundle),
                stalest_first(conn),
                windows,
                now=now,
                max_requests=args.max_requests,
                delay=args.delay,
                github_run_id=os.environ.get("GITHUB_RUN_ID"),
                trigger=os.environ.get("GITHUB_EVENT_NAME"),
                mode=mode,
            )
    except Exception as exc:
        # exception text can contain the host or DSN, so only the type is printed
        print(f"failed: {type(exc).__name__}")
        return 1
    finally:
        if bundle:
            os.remove(bundle)
    if result.status == "failed":
        print(f"failed: {result.error_type}")
        return 1
    print(
        f"{result.status}: requests={result.requests_made} failed={result.requests_failed} "
        f"inserted={result.rows_inserted} existing={result.rows_existing} "
        f"conflicting={result.rows_conflicting} rejected={result.rows_rejected}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
