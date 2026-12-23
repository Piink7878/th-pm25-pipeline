import argparse
import os
from dataclasses import dataclass, field
from typing import Callable
from datetime import datetime

import psycopg
from psycopg.types.json import Jsonb

from src.ingest.air4thai_parse import ParsedPoll, parse_payload
from src.probe.air4thai import AIR4THAI_URL, ProbeError, fetch_live
from src.target import add_target_argument, connect_target
from src.tls import ca_bundle


@dataclass
class PollResult:
    poll_id: int
    status: str
    stations_in_payload: int
    rows_inserted: int
    rows_existing: int
    rows_conflicting: int
    rows_rejected: int
    rejected_by_reason: dict[str, int] = field(default_factory=dict)
    feed_max_hour_utc: datetime | None = None


def _store(conn: psycopg.Connection, poll_id: int, parsed: ParsedPoll) -> dict:
    hours = parsed.hours
    with conn.cursor() as cur:
        inserted = cur.execute(
            "insert into raw.air4thai_station_hour (station_id, hour_utc, payload, poll_id) "
            "select * from unnest(%s::text[], %s::timestamptz[], %s::jsonb[], %s::bigint[]) "
            "on conflict (station_id, hour_utc) do nothing returning station_id, hour_utc",
            (
                [h.station_id for h in hours],
                [h.hour_utc for h in hours],
                [Jsonb(h.payload) for h in hours],
                [poll_id] * len(hours),
            ),
        ).fetchall()
        inserted_keys = {(r[0], r[1]) for r in inserted}
        existing = conflicting = 0
        others = [h for h in hours if (h.station_id, h.hour_utc) not in inserted_keys]
        if others:
            stored = {
                (r[0], r[1]): r[2]
                for r in cur.execute(
                    "select s.station_id, s.hour_utc, s.payload "
                    "from raw.air4thai_station_hour s "
                    "join unnest(%s::text[], %s::timestamptz[]) as u(station_id, hour_utc) "
                    "on s.station_id = u.station_id and s.hour_utc = u.hour_utc",
                    ([h.station_id for h in others], [h.hour_utc for h in others]),
                ).fetchall()
            }
            for h in others:
                if stored.get((h.station_id, h.hour_utc)) == h.payload:
                    existing += 1
                    continue
                conflicting += 1
                cur.execute(
                    "insert into raw.air4thai_revision (station_id, hour_utc, payload, poll_id) "
                    "values (%s, %s, %s, %s) on conflict do nothing",
                    (h.station_id, h.hour_utc, Jsonb(h.payload), poll_id),
                )
        cur.executemany(
            "insert into ref.station (station_id, name_th, name_en, area_en, province_label, "
            "lat, lon, station_type, first_seen_at, last_seen_at) "
            "values (%s, %s, %s, %s, %s, %s, %s, %s, now(), now()) "
            "on conflict (station_id) do update set name_th = excluded.name_th, "
            "name_en = excluded.name_en, area_en = excluded.area_en, "
            "province_label = excluded.province_label, lat = excluded.lat, lon = excluded.lon, "
            "station_type = excluded.station_type, last_seen_at = now()",
            [
                (s.station_id, s.name_th, s.name_en, s.area_en, s.province_label,
                 s.lat, s.lon, s.station_type)
                for s in parsed.stations
            ],
        )
    return {
        "inserted": len(inserted),
        "existing": existing,
        "conflicting": conflicting,
        "rejected": sum(parsed.rejected.values()),
        "rejected_by_reason": dict(parsed.rejected),
    }


def _error_type(exc: BaseException) -> str:
    # fixed type names only: exception messages can carry the host or DSN
    cause = exc.__cause__ or exc.__context__
    if isinstance(exc, ProbeError) and cause is not None:
        return f"ProbeError:{type(cause).__name__}"
    return type(exc).__name__


def run_once(
    conn: psycopg.Connection,
    fetch: Callable[[], dict],
    github_run_id: str | None = None,
    trigger: str | None = None,
) -> PollResult:
    with conn.transaction():
        poll_id = conn.execute(
            "insert into ops.poll_log (status, github_run_id, trigger) values ('running', %s, %s) "
            "returning poll_id",
            (github_run_id, trigger),
        ).fetchone()[0]
    try:
        payload = fetch()
        parsed = parse_payload(payload)
        with conn.transaction():
            c = _store(conn, poll_id, parsed)
            conn.execute(
                "update ops.poll_log set status = 'ok', finished_at = now(), "
                "stations_in_payload = %s, rows_inserted = %s, rows_existing = %s, "
                "rows_conflicting = %s, rows_rejected = %s, rejected_by_reason = %s, "
                "feed_max_hour_utc = %s where poll_id = %s",
                (
                    len(payload["stations"]),
                    c["inserted"],
                    c["existing"],
                    c["conflicting"],
                    c["rejected"],
                    Jsonb(c["rejected_by_reason"]),
                    parsed.feed_max_hour_utc,
                    poll_id,
                ),
            )
    except Exception as exc:
        try:
            with conn.transaction():
                conn.execute(
                    "update ops.poll_log set status = 'failed', error_type = %s, "
                    "finished_at = now() where poll_id = %s",
                    (_error_type(exc), poll_id),
                )
        except Exception:
            pass  # a bookkeeping failure must not replace the original error
        raise
    return PollResult(
        poll_id=poll_id,
        status="ok",
        stations_in_payload=len(payload["stations"]),
        rows_inserted=c["inserted"],
        rows_existing=c["existing"],
        rows_conflicting=c["conflicting"],
        rows_rejected=c["rejected"],
        rejected_by_reason=c["rejected_by_reason"],
        feed_max_hour_utc=parsed.feed_max_hour_utc,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m src.ingest.live")
    add_target_argument(parser)
    args = parser.parse_args(argv)
    bundle = None
    try:
        bundle = ca_bundle()
        with connect_target(args.target) as conn:
            result = run_once(
                conn,
                lambda: fetch_live(AIR4THAI_URL, verify=bundle),
                os.environ.get("GITHUB_RUN_ID"),
                os.environ.get("GITHUB_EVENT_NAME"),
            )
    except Exception as exc:
        # exception text can contain the host or DSN, so only the type is printed
        print(f"failed: {type(exc).__name__}")
        return 1
    finally:
        if bundle:
            os.remove(bundle)
    print(
        f"ok: stations={result.stations_in_payload} inserted={result.rows_inserted} "
        f"existing={result.rows_existing} conflicting={result.rows_conflicting} "
        f"rejected={result.rows_rejected}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
