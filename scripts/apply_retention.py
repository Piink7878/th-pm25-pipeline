"""Guarded raw retention: delete raw rows older than --days (default 60, minimum 30). Dry run unless --execute.

History tables (raw.air4thai_history_hour, raw.air4thai_history_revision) lose a row only when the clean layer
holds its (station_id, hour_utc); clean keeps every hour, so the mart does not depend on raw history after that.
Live tables go by age only: clean no longer holds live keys, and live raw is just the reconciliation reference.
One transaction; re-running after a delete finds nothing to delete.

Usage: python scripts/apply_retention.py [--target local|supabase] [--days 60] [--execute]
Prints counts only; a missing clean relation prints `failed: UndefinedTable` and deletes nothing.
"""

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import psycopg  # noqa: E402
from psycopg import sql  # noqa: E402

from src.db import DbError  # noqa: E402
from src.target import add_target_argument, connect_target  # noqa: E402

DEFAULT_CLEAN = "clean.clean_station_hour"
MIN_DAYS = 30
DEFAULT_DAYS = 60
# label -> (raw table, guarded by clean?)
TABLES = {
    "history_hour": ("raw.air4thai_history_hour", True),
    "history_revision": ("raw.air4thai_history_revision", True),
    "station_hour": ("raw.air4thai_station_hour", False),
    "revision": ("raw.air4thai_revision", False),
}


def _relation(name: str) -> sql.Composed:
    return sql.SQL(".").join(sql.Identifier(part) for part in name.split("."))


def apply_retention(conn, days: int, execute: bool, clean_relation: str = DEFAULT_CLEAN) -> dict[str, int]:
    if days < MIN_DAYS:
        raise ValueError(f"days must be at least {MIN_DAYS}")
    clean = _relation(clean_relation)
    counts: dict[str, int] = {}
    # one transaction: a failure (e.g. missing clean table) rolls back every delete
    with conn.transaction():
        for label, (table, guarded) in TABLES.items():
            pred = sql.SQL("r.hour_utc < now() - make_interval(days => %s::int)")
            if guarded:
                pred += sql.SQL(
                    " and exists (select 1 from {} as c"
                    " where lower(c.station_id) = lower(r.station_id) and c.hour_utc = r.hour_utc)"
                ).format(clean)
            head = sql.SQL("delete from {} as r where " if execute else "select count(*) from {} as r where ")
            cur = conn.execute(head.format(_relation(table)) + pred, (days,))
            counts[label] = cur.rowcount if execute else cur.fetchone()[0]
    return counts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python scripts/apply_retention.py")
    add_target_argument(parser)
    parser.add_argument("--days", type=int, default=DEFAULT_DAYS)
    parser.add_argument("--execute", action="store_true", help="delete (default: dry run, counts only)")
    args = parser.parse_args(argv)
    try:
        conn = connect_target(args.target)
        try:
            counts = apply_retention(conn, args.days, args.execute)
        finally:
            conn.close()
    except (ValueError, DbError, psycopg.Error) as exc:
        # class name only: driver messages can echo the connection string
        print(f"failed: {type(exc).__name__}")
        return 1
    verb = "deleted" if args.execute else "would delete (dry run)"
    for label, n in counts.items():
        print(f"{label}: {verb} {n} rows")
    return 0


if __name__ == "__main__":
    sys.exit(main())
