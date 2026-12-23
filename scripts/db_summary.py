"""Print aggregates only about the pipeline database: row counts, hour range, recent polls, size.

Run: python scripts/db_summary.py [--target local|supabase]
Never prints hosts, URLs, DSNs or raw data rows; on any error prints only the exception type.
"""

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.target import add_target_argument, connect_target  # noqa: E402

COUNT_TABLES = (
    "raw.air4thai_station_hour",
    "raw.air4thai_revision",
    "raw.air4thai_history_hour",
    "raw.air4thai_history_revision",
    "raw.archive_station_day",
    "ref.station",
)


def summarise(conn) -> list[str]:
    lines = []
    for table in COUNT_TABLES:
        n = conn.execute(f"select count(*) from {table}").fetchone()[0]
        lines.append(f"{table} rows: {n}")
    lo, hi, stations = conn.execute(
        "select min(hour_utc), max(hour_utc), count(distinct station_id) "
        "from raw.air4thai_station_hour"
    ).fetchone()
    lines.append(f"air4thai hour_utc min: {lo}")
    lines.append(f"air4thai hour_utc max: {hi}")
    lines.append(f"air4thai distinct stations: {stations}")
    lines.append("last 5 polls (poll_id, status, error_type, stations, inserted, existing, conflicting, rejected, started_at):")
    for row in conn.execute(
        "select poll_id, status, error_type, stations_in_payload, rows_inserted, rows_existing, "
        "rows_conflicting, "
        "rows_rejected, started_at from ops.poll_log order by poll_id desc limit 5"
    ).fetchall():
        lines.append("  " + " ".join(str(v) for v in row))
    size = conn.execute("select pg_database_size(current_database())").fetchone()[0]
    lines.append(f"database size bytes: {size}")
    return lines


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python scripts/db_summary.py")
    add_target_argument(parser)
    args = parser.parse_args(argv)
    try:
        with connect_target(args.target) as conn:
            lines = summarise(conn)
    except Exception as exc:
        # driver messages can echo the DSN or host, so only the type is printed
        print(f"failed: {type(exc).__name__}")
        return 1
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
