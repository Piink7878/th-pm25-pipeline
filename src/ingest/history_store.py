import psycopg
from psycopg.types.json import Jsonb

from src.ingest.history_parse import HistoryHour


def store_history(conn: psycopg.Connection, sync_id: int, hours: list[HistoryHour]) -> dict:
    # caller owns the transaction; same first-wins rule as live._store
    with conn.cursor() as cur:
        inserted = cur.execute(
            "insert into raw.air4thai_history_hour (station_id, hour_utc, payload, sync_id) "
            "select * from unnest(%s::text[], %s::timestamptz[], %s::jsonb[], %s::bigint[]) "
            "on conflict (station_id, hour_utc) do nothing returning station_id, hour_utc",
            (
                [h.station_id for h in hours],
                [h.hour_utc for h in hours],
                [Jsonb(h.payload) for h in hours],
                [sync_id] * len(hours),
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
                    "from raw.air4thai_history_hour s "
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
                    "insert into raw.air4thai_history_revision (station_id, hour_utc, payload, sync_id) "
                    "values (%s, %s, %s, %s) on conflict do nothing",
                    (h.station_id, h.hour_utc, Jsonb(h.payload), sync_id),
                )
    return {"inserted": len(inserted), "existing": existing, "conflicting": conflicting}
