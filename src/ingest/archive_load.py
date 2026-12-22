import psycopg

from src.ingest.archive_parse import ParsedArchive


def load_archive(conn: psycopg.Connection, parsed: ParsedArchive, source_file: str) -> dict[str, int]:
    rows = parsed.days
    if not rows:
        return {"inserted": 0, "updated": 0, "unchanged": 0}
    # the archive is the source of record: a corrected upstream value is updated and counted
    with conn.transaction():
        returned = conn.execute(
            "insert into raw.archive_station_day (station_id, date_bkk, pm25, source_file) "
            "select s, d, p, %s from unnest(%s::text[], %s::date[], %s::real[]) as u(s, d, p) "
            "on conflict (station_id, date_bkk) do update set pm25 = excluded.pm25, loaded_at = now() "
            "where raw.archive_station_day.pm25 is distinct from excluded.pm25 "
            "returning (xmax = 0) as inserted",
            (
                source_file,
                [r.station_id for r in rows],
                [r.date_bkk for r in rows],
                [r.pm25 for r in rows],
            ),
        ).fetchall()
    inserted = sum(1 for (was_insert,) in returned if was_insert)
    return {
        "inserted": inserted,
        "updated": len(returned) - inserted,
        "unchanged": len(rows) - len(returned),
    }
