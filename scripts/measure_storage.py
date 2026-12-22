"""Gate (d): measure Postgres storage per row for the raw, clean and mart layers, then extrapolate.

Uses a scratch schema `scratch_storage` (dropped at the end). Reads DATABASE_URL via src.db.connect.
Prints aggregates only (byte counts, row counts, percentages). No data rows, hosts or URLs are printed.

Run: python -I scripts/measure_storage.py   (with DATABASE_URL set)
"""

import datetime as dt
import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.db import connect  # noqa: E402

SAMPLE = ROOT / "samples" / "air4thai_live.json"
SCHEMA = "scratch_storage"
HOURS_LOADED = 24 * 30  # 30 days of distinct hours per station, for stable bytes-per-row
PROVINCES = 77
MART_DAYS_LOADED = 365 * 2

STATIONS_PER_HOUR = 182
HOURS_PER_YEAR = 8760
DAYS_PER_YEAR = 365
CAP_BYTES = 0.5e9  # free tier cap, 0.5 GB (decimal)
GATE_FRACTION = 0.5  # gate (d): estimate must be <= 50% of the cap

BASE = dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc)
INGESTED = dt.datetime(2026, 12, 23, tzinfo=dt.timezone.utc)
BKK_START = dt.date(2026, 1, 1)


def sizes(cur, table):
    cur.execute(
        f"select count(*), pg_total_relation_size('{SCHEMA}.{table}'), "
        f"pg_table_size('{SCHEMA}.{table}'), pg_indexes_size('{SCHEMA}.{table}') "
        f"from {SCHEMA}.{table}"
    )
    rows, total, table_b, idx_b = cur.fetchone()
    return {"rows": rows, "total": total, "table": table_b, "indexes": idx_b, "per_row": total / rows}


def build(cur, stations):
    cur.execute(f"drop schema if exists {SCHEMA} cascade")
    cur.execute(f"create schema {SCHEMA}")

    # raw: JSONB payload, one row per station per hour
    for name, varied in (("raw_same", False), ("raw_varied", True)):
        cur.execute(
            f"create table {SCHEMA}.{name} (station_id text not null, hour_utc timestamptz not null, "
            "payload jsonb not null, ingested_at timestamptz not null)"
        )
        cur.execute(f"create unique index {name}_uq on {SCHEMA}.{name} (station_id, hour_utc)")
        rng = random.Random(1)
        with cur.copy(f"copy {SCHEMA}.{name} (station_id, hour_utc, payload, ingested_at) from stdin") as cp:
            for h in range(HOURS_LOADED):
                hour = BASE + dt.timedelta(hours=h)
                for st in stations:
                    doc = st
                    if varied:
                        doc = dict(st, probe_rand=round(rng.random(), 6))
                    cp.write_row((st["stationID"], hour, json.dumps(doc, ensure_ascii=False), INGESTED))

    # clean: typed columns, same key
    cur.execute(
        f"create table {SCHEMA}.clean (station_id text not null, hour_utc timestamptz not null, "
        "pm25 numeric(6,2), flags text, ingested_at timestamptz not null)"
    )
    cur.execute(f"create unique index clean_uq on {SCHEMA}.clean (station_id, hour_utc)")
    rng = random.Random(2)
    with cur.copy(f"copy {SCHEMA}.clean (station_id, hour_utc, pm25, flags, ingested_at) from stdin") as cp:
        for h in range(HOURS_LOADED):
            hour = BASE + dt.timedelta(hours=h)
            for st in stations:
                cp.write_row((st["stationID"], hour, round(rng.uniform(0, 120), 2), "ok", INGESTED))

    # mart: province x Bangkok date, synthetic province labels
    cur.execute(
        f"create table {SCHEMA}.mart (province text not null, date_bkk date not null, "
        "pm25_mean numeric(6,2), hours smallint, status text)"
    )
    cur.execute(f"create unique index mart_uq on {SCHEMA}.mart (province, date_bkk)")
    rng = random.Random(3)
    with cur.copy(f"copy {SCHEMA}.mart (province, date_bkk, pm25_mean, hours, status) from stdin") as cp:
        for p in range(PROVINCES):
            for d in range(MART_DAYS_LOADED):
                cp.write_row((f"P{p:02d}", BKK_START + dt.timedelta(days=d), round(rng.uniform(0, 120), 2), 24, "ok"))

    cur.execute(f"vacuum analyze {SCHEMA}.raw_same")
    cur.execute(f"vacuum analyze {SCHEMA}.raw_varied")
    cur.execute(f"vacuum analyze {SCHEMA}.clean")
    cur.execute(f"vacuum analyze {SCHEMA}.mart")


def main():
    stations = json.loads(SAMPLE.read_text(encoding="utf-8"))["stations"]
    assert len(stations) == STATIONS_PER_HOUR, len(stations)

    with connect() as conn:
        conn.autocommit = True
        cur = conn.cursor()
        try:
            build(cur, stations)
            m = {t: sizes(cur, t) for t in ("raw_same", "raw_varied", "clean", "mart")}
        finally:
            cur.execute(f"drop schema if exists {SCHEMA} cascade")

    for t, s in m.items():
        print(
            f"{t}: rows {s['rows']}, total {s['total']} B, table {s['table']} B, "
            f"indexes {s['indexes']} B, per row {s['per_row']:.1f} B"
        )

    raw_bpr = max(m["raw_same"]["per_row"], m["raw_varied"]["per_row"])
    raw_src = "raw_varied" if m["raw_varied"]["per_row"] >= m["raw_same"]["per_row"] else "raw_same"
    clean_bpr = m["clean"]["per_row"]
    mart_bpr = m["mart"]["per_row"]
    print(f"bytes per row used (larger raw variant = {raw_src}): raw {raw_bpr:.1f}, clean {clean_bpr:.1f}, mart {mart_bpr:.1f}")

    hourly_rows_yr = STATIONS_PER_HOUR * HOURS_PER_YEAR
    mart_rows_yr = PROVINCES * DAYS_PER_YEAR
    print(f"hourly rows per year (182 x 8760): {hourly_rows_yr}; mart rows per year (77 x 365): {mart_rows_yr}")

    for years in (1, 2):
        raw_b = raw_bpr * hourly_rows_yr * years
        clean_b = clean_bpr * hourly_rows_yr * years
        mart_b = mart_bpr * mart_rows_yr * years
        total = raw_b + clean_b + mart_b
        simple3 = 3 * raw_b
        print(
            f"{years} yr: raw {raw_b / 1e6:.1f} MB, clean {clean_b / 1e6:.1f} MB, mart {mart_b / 1e6:.3f} MB, "
            f"total {total / 1e6:.1f} MB = {100 * total / CAP_BYTES:.1f}% of cap"
        )
        print(f"{years} yr: simple rule (3 x raw) {simple3 / 1e6:.1f} MB = {100 * simple3 / CAP_BYTES:.1f}% of cap")
        limit = GATE_FRACTION * CAP_BYTES
        print(f"{years} yr: gate (d) {'PASS' if total <= limit else 'FAIL'} (limit {limit / 1e6:.0f} MB)")


if __name__ == "__main__":
    main()
