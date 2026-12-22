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


#: design options (follow-up): live feed is latest-only, so horizons start now
LIVE_HORIZONS_H = {"3 months": 2190, "6 months": 4380, "12 months": 8760}
RETENTIONS_H = {"no retention": None, "60-day retention": 60 * 24, "90-day retention": 90 * 24}
ARCHIVE_CODES = 90  # daily nationwide CSV, about 90 station columns per year
ARCHIVE_DAYS_2Y = 365 * 2
ARCHIVE_DAYS_14Y = 365 * 14


def trimmed_payload(rng, sid, hour):
    # only the fields the pipeline uses; the feed has no unit field, so unit is a constant
    return json.dumps(
        {
            "station_id": sid,
            "ts": hour.isoformat(),
            "pm25": {
                "value": round(rng.uniform(0, 120), 2),
                "aqi": rng.randint(0, 200),
                "color_id": rng.randint(1, 6),
                "unit": "ug/m3",
            },
        }
    )


def load_hourly(cur, name, cols, make_row, indexed):
    cur.execute(f"create table {SCHEMA}.{name} ({cols})")
    if indexed:
        cur.execute(f"create unique index {name}_uq on {SCHEMA}.{name} (station_id, hour_utc)")
    stmt = f"copy {SCHEMA}.{name} ({', '.join(c.split()[0] for c in cols.split(', '))}) from stdin"
    with cur.copy(stmt) as cp:
        for h in range(HOURS_LOADED):
            hour = BASE + dt.timedelta(hours=h)
            for st in STATIONS:
                cp.write_row(make_row(st, hour))


def design_main():
    global STATIONS
    STATIONS = json.loads(SAMPLE.read_text(encoding="utf-8"))["stations"]
    assert len(STATIONS) == STATIONS_PER_HOUR, len(STATIONS)
    rng = random.Random(10)

    with connect() as conn:
        conn.autocommit = True
        cur = conn.cursor()
        try:
            cur.execute(f"drop schema if exists {SCHEMA} cascade")
            cur.execute(f"create schema {SCHEMA}")

            # A: trimmed raw, with and without the dedupe index
            raw_cols = "station_id text not null, hour_utc timestamptz not null, payload jsonb not null, ingested_at timestamptz not null"
            trim = lambda st, hour: (st["stationID"], hour, trimmed_payload(rng, st["stationID"], hour), INGESTED)
            load_hourly(cur, "raw_trim", raw_cols, trim, indexed=True)
            load_hourly(cur, "raw_trim_noidx", raw_cols, trim, indexed=False)
            avg_payload = cur.execute(f"select avg(octet_length(payload::text)) from {SCHEMA}.raw_trim").fetchone()[0]

            # B: clean, full (numeric, text) vs narrow (real, smallint)
            clean_full_cols = "station_id text not null, hour_utc timestamptz not null, pm25 numeric(6,2), flags text, ingested_at timestamptz not null"
            clean_narrow_cols = "station_id text not null, hour_utc timestamptz not null, pm25 real, flags smallint, ingested_at timestamptz not null"
            load_hourly(cur, "clean_full", clean_full_cols,
                        lambda st, hour: (st["stationID"], hour, round(rng.uniform(0, 120), 2), "ok", INGESTED), indexed=True)
            load_hourly(cur, "clean_narrow", clean_narrow_cols,
                        lambda st, hour: (st["stationID"], hour, rng.uniform(0, 120), 0, INGESTED), indexed=True)

            # C: mart province-day (same shape as baseline) and archive station-day
            cur.execute(f"create table {SCHEMA}.mart (province text not null, date_bkk date not null, pm25_mean numeric(6,2), hours smallint, status text)")
            cur.execute(f"create unique index mart_uq on {SCHEMA}.mart (province, date_bkk)")
            with cur.copy(f"copy {SCHEMA}.mart (province, date_bkk, pm25_mean, hours, status) from stdin") as cp:
                for p in range(PROVINCES):
                    for d in range(MART_DAYS_LOADED):
                        cp.write_row((f"P{p:02d}", BKK_START + dt.timedelta(days=d), round(rng.uniform(0, 120), 2), 24, "ok"))
            cur.execute(f"create table {SCHEMA}.arch_sd (station_code text not null, date_bkk date not null, pm25 numeric(6,2), flags smallint)")
            cur.execute(f"create unique index arch_sd_uq on {SCHEMA}.arch_sd (station_code, date_bkk)")
            with cur.copy(f"copy {SCHEMA}.arch_sd (station_code, date_bkk, pm25, flags) from stdin") as cp:
                for c in range(ARCHIVE_CODES):
                    for d in range(ARCHIVE_DAYS_2Y):
                        cp.write_row((f"A{c:02d}", BKK_START + dt.timedelta(days=d), round(rng.uniform(0, 120), 2), 0))

            for t in ("raw_trim", "raw_trim_noidx", "clean_full", "clean_narrow", "mart", "arch_sd"):
                cur.execute(f"vacuum analyze {SCHEMA}.{t}")
            m = {t: sizes(cur, t) for t in ("raw_trim", "raw_trim_noidx", "clean_full", "clean_narrow", "mart", "arch_sd")}
        finally:
            cur.execute(f"drop schema if exists {SCHEMA} cascade")

    print(f"trimmed payload: avg {avg_payload:.1f} B JSON per row")
    for t, s in m.items():
        share = 100 * s["indexes"] / s["total"] if s["total"] else 0
        print(
            f"{t}: rows {s['rows']}, total {s['total']} B, table {s['table']} B, "
            f"indexes {s['indexes']} B ({share:.1f}% of total), per row {s['per_row']:.1f} B"
        )

    limit = GATE_FRACTION * CAP_BYTES
    pct = lambda b: 100 * b / CAP_BYTES
    mb = lambda b: b / 1e6
    raw_bpr = m["raw_trim"]["per_row"]
    clean_n = m["clean_narrow"]["per_row"]
    clean_f = m["clean_full"]["per_row"]
    mart_b = m["mart"]["per_row"] * PROVINCES * 365 * 2
    arch_2y = m["arch_sd"]["per_row"] * ARCHIVE_CODES * ARCHIVE_DAYS_2Y
    arch_14y = m["arch_sd"]["per_row"] * ARCHIVE_CODES * ARCHIVE_DAYS_14Y
    print(f"mart 2 yr (77 x 365 x 2 = {PROVINCES * 365 * 2} rows): {mb(mart_b):.2f} MB")
    print(f"archive station-day 2 yr ({ARCHIVE_CODES} x 730 = {ARCHIVE_CODES * ARCHIVE_DAYS_2Y} rows): {mb(arch_2y):.2f} MB; "
          f"14 yr ({ARCHIVE_CODES * ARCHIVE_DAYS_14Y} rows): {mb(arch_14y):.2f} MB")

    print("A/B: layer size by live horizon (182 stations, hourly, latest-only from now)")
    for hl, hh in LIVE_HORIZONS_H.items():
        for rl, rh in RETENTIONS_H.items():
            kept = hh if rh is None else min(hh, rh)
            raw_b = raw_bpr * STATIONS_PER_HOUR * kept
            print(f"  raw trimmed, {hl}, {rl}: {STATIONS_PER_HOUR * kept} rows, {mb(raw_b):.1f} MB = {pct(raw_b):.1f}% of cap")
        for lab, bpr in (("clean narrow", clean_n), ("clean full", clean_f)):
            b = bpr * STATIONS_PER_HOUR * hh
            print(f"  {lab}, {hl}: {STATIONS_PER_HOUR * hh} rows, {mb(b):.1f} MB = {pct(b):.1f}% of cap")

    print("D: recommended combination (raw trimmed, 60-day retention; clean narrow; mart 2 yr; archive station-day 2 yr)")
    for hl in ("6 months", "12 months"):
        hh = LIVE_HORIZONS_H[hl]
        raw_b = raw_bpr * STATIONS_PER_HOUR * min(hh, 60 * 24)
        clean_b = clean_n * STATIONS_PER_HOUR * hh
        total = raw_b + clean_b + mart_b + arch_2y
        verdict = "PASS" if total <= limit else "FAIL"
        print(f"  {hl}: raw {mb(raw_b):.1f} + clean {mb(clean_b):.1f} + mart {mb(mart_b):.2f} + archive {mb(arch_2y):.2f} "
              f"= {mb(total):.1f} MB = {pct(total):.1f}% of cap, gate (d) {verdict} (limit {mb(limit):.0f} MB)")
        full_b = raw_bpr * STATIONS_PER_HOUR * min(hh, 60 * 24) + clean_f * STATIONS_PER_HOUR * hh + mart_b + arch_2y
        print(f"  {hl} with clean full instead: {mb(full_b):.1f} MB = {pct(full_b):.1f}% of cap, "
              f"{'PASS' if full_b <= limit else 'FAIL'}")


if __name__ == "__main__":
    design_main() if "--design" in sys.argv else main()
