"""Gate (d): measure Postgres storage per row for the raw, clean and mart layers, then extrapolate.

Uses a scratch schema `scratch_storage` (dropped at the end). Reads DATABASE_URL via src.db.connect.
Prints aggregates only (byte counts, row counts, percentages). No data rows, hosts or URLs are printed.

Run: python -I scripts/measure_storage.py            (baseline, gate (d) as first framed)
     python -I scripts/measure_storage.py --design   (design options that fit)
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
DAYS_PER_YEAR = 365
MART_DAYS_2Y = DAYS_PER_YEAR * 2
ARCHIVE_CODES = 90  # daily nationwide CSV, about 90 station columns per year
ARCHIVE_DAYS_2Y = DAYS_PER_YEAR * 2
ARCHIVE_DAYS_14Y = DAYS_PER_YEAR * 14

STATIONS_PER_HOUR = 182
HOURS_PER_YEAR = 8760
CAP_BYTES = 0.5e9  # free tier cap, 0.5 GB (decimal)
GATE_FRACTION = 0.5  # gate (d): estimate must be <= 50% of the cap
LIMIT_BYTES = GATE_FRACTION * CAP_BYTES

#: design options (follow-up): live feed is latest-only, so horizons start now
LIVE_HORIZONS_H = {"3 months": 2190, "6 months": 4380, "12 months": 8760}
RETENTIONS_H = {"no retention": None, "60-day retention": 60 * 24, "90-day retention": 90 * 24}

BASE = dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc)
INGESTED = dt.datetime(2026, 12, 23, tzinfo=dt.timezone.utc)
BKK_START = dt.date(2026, 1, 1)

RAW_COLS = (
    "station_id text not null, hour_utc timestamptz not null, "
    "payload jsonb not null, ingested_at timestamptz not null"
)
CLEAN_FULL_COLS = (
    "station_id text not null, hour_utc timestamptz not null, "
    "pm25 numeric(6,2), flags text, ingested_at timestamptz not null"
)
CLEAN_NARROW_COLS = (
    "station_id text not null, hour_utc timestamptz not null, "
    "pm25 real, flags smallint, ingested_at timestamptz not null"
)


def sizes(cur, table):
    cur.execute(
        f"select count(*), pg_total_relation_size('{SCHEMA}.{table}'), "
        f"pg_table_size('{SCHEMA}.{table}'), pg_indexes_size('{SCHEMA}.{table}') "
        f"from {SCHEMA}.{table}"
    )
    rows, total, table_b, idx_b = cur.fetchone()
    return {"rows": rows, "total": total, "table": table_b, "indexes": idx_b, "per_row": total / rows}


def load_hourly(cur, stations, name, cols, make_row, indexed):
    """One row per station per hour for HOURS_LOADED hours; optional unique (station_id, hour_utc) index."""
    cur.execute(f"create table {SCHEMA}.{name} ({cols})")
    if indexed:
        cur.execute(f"create unique index {name}_uq on {SCHEMA}.{name} (station_id, hour_utc)")
    names = ", ".join(c.split()[0] for c in cols.split(", "))
    with cur.copy(f"copy {SCHEMA}.{name} ({names}) from stdin") as cp:
        for h in range(HOURS_LOADED):
            hour = BASE + dt.timedelta(hours=h)
            for st in stations:
                cp.write_row(make_row(st, hour))


def load_mart(cur, rng, days):
    """province x Bangkok date, synthetic province labels and values."""
    cur.execute(
        f"create table {SCHEMA}.mart (province text not null, date_bkk date not null, "
        "pm25_mean numeric(6,2), hours smallint, status text)"
    )
    cur.execute(f"create unique index mart_uq on {SCHEMA}.mart (province, date_bkk)")
    with cur.copy(f"copy {SCHEMA}.mart (province, date_bkk, pm25_mean, hours, status) from stdin") as cp:
        for p in range(PROVINCES):
            for d in range(days):
                cp.write_row((f"P{p:02d}", BKK_START + dt.timedelta(days=d), round(rng.uniform(0, 120), 2), 24, "ok"))


def raw_row(rng, varied):
    def make(st, hour):
        doc = dict(st, probe_rand=round(rng.random(), 6)) if varied else st
        return (st["stationID"], hour, json.dumps(doc, ensure_ascii=False), INGESTED)

    return make


def clean_full_row(rng):
    return lambda st, hour: (st["stationID"], hour, round(rng.uniform(0, 120), 2), "ok", INGESTED)


def clean_narrow_row(rng):
    return lambda st, hour: (st["stationID"], hour, rng.uniform(0, 120), 0, INGESTED)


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


def fresh_schema(cur):
    cur.execute(f"drop schema if exists {SCHEMA} cascade")
    cur.execute(f"create schema {SCHEMA}")


def load_stations():
    stations = json.loads(SAMPLE.read_text(encoding="utf-8"))["stations"]
    assert len(stations) == STATIONS_PER_HOUR, len(stations)
    return stations


def baseline(cur, stations):
    fresh_schema(cur)
    load_hourly(cur, stations, "raw_same", RAW_COLS, raw_row(random.Random(1), False), indexed=True)
    load_hourly(cur, stations, "raw_varied", RAW_COLS, raw_row(random.Random(1), True), indexed=True)
    load_hourly(cur, stations, "clean", CLEAN_FULL_COLS, clean_full_row(random.Random(2)), indexed=True)
    load_mart(cur, random.Random(3), MART_DAYS_2Y)
    for t in ("raw_same", "raw_varied", "clean", "mart"):
        cur.execute(f"vacuum analyze {SCHEMA}.{t}")
    return {t: sizes(cur, t) for t in ("raw_same", "raw_varied", "clean", "mart")}


def main():
    stations = load_stations()
    with connect() as conn:
        conn.autocommit = True
        cur = conn.cursor()
        try:
            m = baseline(cur, stations)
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
        print(f"{years} yr: gate (d) {'PASS' if total <= LIMIT_BYTES else 'FAIL'} (limit {LIMIT_BYTES / 1e6:.0f} MB)")


def design_main():
    stations = load_stations()
    rng = random.Random(10)

    with connect() as conn:
        conn.autocommit = True
        cur = conn.cursor()
        try:
            # whole-database size before the scratch schema exists: the empty-database baseline
            base_b = cur.execute("select pg_database_size(current_database())").fetchone()[0]
            fresh_schema(cur)

            # A: trimmed raw, with and without the dedupe index
            trim = lambda st, hour: (st["stationID"], hour, trimmed_payload(rng, st["stationID"], hour), INGESTED)
            load_hourly(cur, stations, "raw_trim", RAW_COLS, trim, indexed=True)
            load_hourly(cur, stations, "raw_trim_noidx", RAW_COLS, trim, indexed=False)
            avg_payload = cur.execute(f"select avg(octet_length(payload::text)) from {SCHEMA}.raw_trim").fetchone()[0]

            # B: clean, full (numeric, text) vs narrow (real, smallint)
            load_hourly(cur, stations, "clean_full", CLEAN_FULL_COLS, clean_full_row(rng), indexed=True)
            load_hourly(cur, stations, "clean_narrow", CLEAN_NARROW_COLS, clean_narrow_row(rng), indexed=True)

            # C: mart province-day and archive station-day (typed, no archive raw JSONB)
            load_mart(cur, rng, MART_DAYS_2Y)
            cur.execute(f"create table {SCHEMA}.arch_sd (station_code text not null, date_bkk date not null, pm25 numeric(6,2), flags smallint)")
            cur.execute(f"create unique index arch_sd_uq on {SCHEMA}.arch_sd (station_code, date_bkk)")
            with cur.copy(f"copy {SCHEMA}.arch_sd (station_code, date_bkk, pm25, flags) from stdin") as cp:
                for c in range(ARCHIVE_CODES):
                    for d in range(ARCHIVE_DAYS_2Y):
                        cp.write_row((f"A{c:02d}", BKK_START + dt.timedelta(days=d), round(rng.uniform(0, 120), 2), 0))

            tables = ("raw_trim", "raw_trim_noidx", "clean_full", "clean_narrow", "mart", "arch_sd")
            for t in tables:
                cur.execute(f"vacuum analyze {SCHEMA}.{t}")
            m = {t: sizes(cur, t) for t in tables}
        finally:
            cur.execute(f"drop schema if exists {SCHEMA} cascade")

    mb = lambda b: b / 1e6
    pct = lambda b: 100 * b / CAP_BYTES

    print(f"empty-database baseline (pg_database_size before scratch schema): {base_b} B = {mb(base_b):.2f} MB")
    print(f"trimmed payload: avg {avg_payload:.1f} B JSON per row")
    for t, s in m.items():
        share = 100 * s["indexes"] / s["total"] if s["total"] else 0
        print(
            f"{t}: rows {s['rows']}, total {s['total']} B, table {s['table']} B, "
            f"indexes {s['indexes']} B ({share:.1f}% of total), per row {s['per_row']:.1f} B"
        )

    raw_bpr = m["raw_trim"]["per_row"]
    raw_noidx_bpr = m["raw_trim_noidx"]["per_row"]
    clean_n = m["clean_narrow"]["per_row"]
    clean_f = m["clean_full"]["per_row"]
    mart_2y = m["mart"]["per_row"] * PROVINCES * MART_DAYS_2Y
    arch_2y = m["arch_sd"]["per_row"] * ARCHIVE_CODES * ARCHIVE_DAYS_2Y
    arch_14y = m["arch_sd"]["per_row"] * ARCHIVE_CODES * ARCHIVE_DAYS_14Y
    print(f"mart 2 yr ({PROVINCES} x {DAYS_PER_YEAR} x 2 = {PROVINCES * MART_DAYS_2Y} rows): {mb(mart_2y):.2f} MB")
    print(f"archive station-day 2 yr ({ARCHIVE_CODES} x {ARCHIVE_DAYS_2Y} = {ARCHIVE_CODES * ARCHIVE_DAYS_2Y} rows): {mb(arch_2y):.2f} MB; "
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

    def scenario(label, raw_bpr_used, raw_hours, clean_bpr, live_hours):
        """Total of all layers plus the empty-database baseline, against the gate."""
        parts = {
            "raw": raw_bpr_used * STATIONS_PER_HOUR * raw_hours,
            "clean": clean_bpr * STATIONS_PER_HOUR * live_hours,
            "mart": mart_2y,
            "archive": arch_2y,
            "baseline": base_b,
        }
        total = sum(parts.values())
        detail = " + ".join(f"{k} {mb(v):.1f}" for k, v in parts.items())
        verdict = "PASS" if total <= LIMIT_BYTES else "FAIL"
        print(f"  {label}: {detail} = {mb(total):.1f} MB = {pct(total):.1f}% of cap, gate (d) {verdict} "
              f"(limit {mb(LIMIT_BYTES):.0f} MB)")

    print("D: recommended combination and fixes (raw trimmed; clean narrow; mart 2 yr; archive station-day 2 yr; baseline)")
    ret60 = 60 * 24
    ret30 = 30 * 24
    h6, h12 = LIVE_HORIZONS_H["6 months"], LIVE_HORIZONS_H["12 months"]
    scenario("6 months, 60-day retention (recommended)", raw_bpr, min(h6, ret60), clean_n, h6)
    scenario("12 months, 60-day retention (recommended)", raw_bpr, min(h12, ret60), clean_n, h12)
    scenario("12 months, index on raw dropped, 60-day retention", raw_noidx_bpr, min(h12, ret60), clean_n, h12)
    scenario("12 months, 30-day raw retention, index kept", raw_bpr, min(h12, ret30), clean_n, h12)
    scenario("12 months, 30-day raw retention, index dropped", raw_noidx_bpr, min(h12, ret30), clean_n, h12)
    scenario("6 months, 60-day retention, clean full", raw_bpr, min(h6, ret60), clean_f, h6)
    scenario("12 months, 60-day retention, clean full", raw_bpr, min(h12, ret60), clean_f, h12)



USER_SCHEMAS = ("raw", "ref", "ops", "clean", "mart")


def copy_real(cur, src, name, pk):
    """Copy a real table (no indexes) into the scratch schema; optional PK like the real raw history table."""
    cur.execute(f"create table {SCHEMA}.{name} as select * from {src}")
    if pk:
        cur.execute(f"alter table {SCHEMA}.{name} add primary key (station_id, hour_utc)")
    cur.execute(f"vacuum analyze {SCHEMA}.{name}")
    return sizes(cur, name)


def retention_main():
    """Task 7 projection: history raw and live raw under retention, clean at its real bytes per row, archive once."""
    stations = load_stations()
    rng = random.Random(10)
    with connect() as conn:
        conn.autocommit = True
        cur = conn.cursor()
        try:
            db_b = int(cur.execute("select pg_database_size(current_database())").fetchone()[0])
            user_b = int(cur.execute(
                "select coalesce(sum(pg_total_relation_size(c.oid)), 0) from pg_class c "
                "join pg_namespace n on n.oid = c.relnamespace "
                f"where n.nspname in {USER_SCHEMAS} and c.relkind in ('r', 'p', 'm')"
            ).fetchone()[0])
            # baseline = everything that is not a user schema table (catalogs, extensions, other schemas)
            base_b = db_b - user_b
            fresh_schema(cur)
            hist = copy_real(cur, "raw.air4thai_history_hour", "hist_copy", pk=True)
            clean = copy_real(cur, "clean.clean_station_hour", "clean_copy", pk=False)
            trim = lambda st, hour: (st["stationID"], hour, trimmed_payload(rng, st["stationID"], hour), INGESTED)
            load_hourly(cur, stations, "live_trim", RAW_COLS, trim, indexed=True)
            cur.execute("vacuum analyze " + SCHEMA + ".live_trim")
            live = sizes(cur, "live_trim")
            load_mart(cur, random.Random(3), MART_DAYS_2Y)
            cur.execute(f"vacuum analyze {SCHEMA}.mart")
            mart = sizes(cur, "mart")
            cur.execute(f"create table {SCHEMA}.arch_sd (station_code text not null, date_bkk date not null, pm25 numeric(6,2), flags smallint)")
            cur.execute(f"create unique index arch_sd_uq on {SCHEMA}.arch_sd (station_code, date_bkk)")
            with cur.copy(f"copy {SCHEMA}.arch_sd (station_code, date_bkk, pm25, flags) from stdin") as cp:
                for c in range(ARCHIVE_CODES):
                    for d in range(ARCHIVE_DAYS_2Y):
                        cp.write_row((f"A{c:02d}", BKK_START + dt.timedelta(days=d), round(rng.uniform(0, 120), 2), 0))
            cur.execute(f"vacuum analyze {SCHEMA}.arch_sd")
            arch = sizes(cur, "arch_sd")
        finally:
            cur.execute(f"drop schema if exists {SCHEMA} cascade")

    mb = lambda b: b / 1e6
    print(f"measured: history raw {hist['rows']} rows, {hist['per_row']:.1f} B per row (with PK index)")
    print(f"measured: live raw (trimmed shape) {live['rows']} rows, {live['per_row']:.1f} B per row (with index)")
    print(f"measured: clean {clean['rows']} rows, {clean['per_row']:.1f} B per row (real model table, no key index)")
    print(f"mart 2 yr {mb(mart['per_row'] * PROVINCES * MART_DAYS_2Y):.2f} MB; archive station-day 2 yr {mb(arch['per_row'] * ARCHIVE_CODES * ARCHIVE_DAYS_2Y):.2f} MB")
    print(f"baseline {mb(base_b):.2f} MB = database size {mb(db_b):.2f} MB minus user schema tables {mb(user_b):.2f} MB (contains no user data)")
    mart_b = mart["per_row"] * PROVINCES * MART_DAYS_2Y
    arch_b = arch["per_row"] * ARCHIVE_CODES * ARCHIVE_DAYS_2Y
    per_month_clean = clean["per_row"] * STATIONS_PER_HOUR * 24 * 30.4
    for ret_days in (60, 30):
        for label, hours in (("6 months", LIVE_HORIZONS_H["6 months"]), ("12 months", LIVE_HORIZONS_H["12 months"])):
            raw_rows = STATIONS_PER_HOUR * min(hours, ret_days * 24)
            parts = {
                "history raw": hist["per_row"] * raw_rows,
                "live raw": live["per_row"] * raw_rows,
                "clean": clean["per_row"] * STATIONS_PER_HOUR * hours,
                "mart": mart_b,
                "archive": arch_b,
                "baseline": base_b,
            }
            total = sum(parts.values())
            detail = " + ".join(f"{k} {mb(v):.1f}" for k, v in parts.items())
            verdict = "PASS" if total <= LIMIT_BYTES else "FAIL"
            print(f"{ret_days}-day raw retention, {label}: {detail} = {mb(total):.1f} MB = {100 * total / CAP_BYTES:.1f}% of cap, gate (d) {verdict}")
        steady_raw = (hist["per_row"] + live["per_row"]) * STATIONS_PER_HOUR * ret_days * 24
        fixed = base_b + mart_b + arch_b + steady_raw
        months = (LIMIT_BYTES - fixed) / per_month_clean
        print(f"{ret_days}-day raw retention: clean grows {mb(per_month_clean):.2f} MB per month; gate (d) limit reached after {months:.1f} months")


if __name__ == "__main__":
    if "--design" in sys.argv:
        design_main()
    elif "--retention" in sys.argv:
        retention_main()
    else:
        main()
