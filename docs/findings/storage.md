# Storage measurement (Task 4, gate d)

Date of measurement: 2026-12-23. Database: local Postgres 16 in docker compose (host port 5433). Scratch schema `scratch_storage`, dropped at the end (confirmed: 0 schemas left).

Scope: only aggregates are recorded (byte counts, row counts, percentages). No data rows, hosts or URLs.

## Result

| Scenario | Raw (JSONB, hourly) | Clean (hourly) | Mart (province-day) | Total | % of 0.5 GB cap | Gate (d) <= 50% (250 MB) |
|---|---|---|---|---|---|---|
| 1 year, 182 stations | 1,713.5 MB | 181.4 MB | 2.2 MB | 1,897.1 MB | 379.4% | FAIL |
| 2 years, 182 stations | 3,427.0 MB | 362.8 MB | 4.3 MB | 3,794.2 MB | 758.8% | FAIL |
| 2 years, simple rule (3 x raw) | 10,281.1 MB | n/a | n/a | 10,281.1 MB | 2,056.2% | FAIL |

**Gate (d): FAIL.** The 2-year estimate is about 7.6 times the 250 MB limit. The brief's "multiply raw by 3" rule gives an even larger number (about 10.3 GB for 2 years), so it is not a useful check here.

Hourly-to-daily note: the live feed is hourly (182 stations x 8,760 h/yr = 1,594,320 rows/yr). The PCD archive is daily and has no hourly rows, so it is not part of the hourly raw/clean figures above. Its mart-shaped rows are included in the mart row below (see "Archive window").

## What the layers are

Three layers (my call, per the brief):

- raw: one row per (station_id, hour_utc), `payload jsonb`, `ingested_at`. Unique index on (station_id, hour_utc).
- clean: one row per (station_id, hour_utc), typed: `pm25 numeric(6,2)`, `flags text`, `ingested_at`. Unique index on (station_id, hour_utc).
- mart: one row per (province, date_bkk), `pm25_mean numeric(6,2)`, `hours smallint`, `status text`. Unique index on (province, date_bkk).

## Method

1. The script `scripts/measure_storage.py` creates schema `scratch_storage` and three table shapes.
2. Raw is loaded in two variants:
   - `raw_same`: the real live station object from `samples/air4thai_live.json`, identical for every hour.
   - `raw_varied`: the same object plus one random numeric field (`probe_rand`) per row. This is the variant with the larger size, and it is the one used in the extrapolation.
   Each variant has 182 stations x 720 distinct hours (30 days) = 131,040 rows.
3. Clean is loaded with 131,040 rows (same keys, random `pm25` in 0 to 120, `flags` = `ok`).
4. Mart is loaded with 77 synthetic province labels (`P00` to `P76`) x 730 days = 56,210 rows. The labels are placeholders, not real provinces, and the values are random.
5. Each table gets `vacuum analyze`. Size is `pg_total_relation_size` (table + TOAST + indexes), divided by row count to get bytes per row.
6. Extrapolation:
   - hourly rows per year = 182 x 8,760 = 1,594,320
   - mart rows per year = 77 x 365 = 28,105
   - years = 1 and 2; total = raw + clean + mart
   - cap = 0.5 GB = 500,000,000 B (decimal); gate limit = 50% = 250 MB.

Commands run:

```
$ export PM25_DB_PORT=5433 DATABASE_URL=postgresql://pm25:pm25@localhost:5433/pm25
$ .venv/Scripts/python.exe -I scripts/measure_storage.py
raw_same: rows 131040, total 140312576 B, table 134422528 B, indexes 5890048 B, per row 1070.8 B
raw_varied: rows 131040, total 140836864 B, table 134946816 B, indexes 5890048 B, per row 1074.8 B
clean: rows 131040, total 14909440 B, table 9019392 B, indexes 5890048 B, per row 113.8 B
mart: rows 56210, total 4333568 B, table 3055616 B, indexes 1277952 B, per row 77.1 B
bytes per row used (larger raw variant = raw_varied): raw 1074.8, clean 113.8, mart 77.1
hourly rows per year (182 x 8760): 1594320; mart rows per year (77 x 365): 28105
1 yr: raw 1713.5 MB, clean 181.4 MB, mart 2.167 MB, total 1897.1 MB = 379.4% of cap
1 yr: simple rule (3 x raw) 5140.5 MB = 1028.1% of cap
1 yr: gate (d) FAIL (limit 250 MB)
2 yr: raw 3427.0 MB, clean 362.8 MB, mart 4.334 MB, total 3794.2 MB = 758.8% of cap
2 yr: simple rule (3 x raw) 10281.1 MB = 2056.2% of cap
2 yr: gate (d) FAIL (limit 250 MB)
```

Post-run check (aggregates only):

```
$ .venv/Scripts/python.exe -I -c "... select count(*) from information_schema.schemata where schema_name='scratch_storage' ..."
scratch schema present: 0
database size after drop: 7695 kB
```

Extra arithmetic from the measured numbers (no new measurement):

- Budget per hourly row to pass the gate for 1 year: 250 MB / 1,594,320 rows = about 157 bytes per row for raw + clean + mart together. Clean alone is 113.8 B, so the raw layer would have to be almost nothing.
- Clean alone for 2 years is 362.9 MB, which is already above the 250 MB limit. So 2 years of hourly clean data fails the gate even with no raw layer.
- Clean alone for 1 year is 181.4 MB, plus mart about 2.2 MB, so 1 year passes only if the raw layer is dropped or stored outside the database.
- Archive window (daily, province-level): the archive spans 2011 to 2024 CE (14 daily years, see `docs/findings/archive.md`). At 77 provinces x 365 days x 14 years = 393,470 mart rows x 77.1 B, the mart for the archive window is about 30.3 MB. This is an extrapolation, not a loaded measurement.

## TOAST and JSONB compression caveat

- Identical payloads compress unrealistically well. TOAST compression only applies to values above about 2 KB. A station payload averages about 823 bytes of JSON (max 1,108 B), so it stays inline and is not compressed. As a result, the identical and varied variants differ by only 4 B per row (1,070.8 B vs 1,074.8 B). The larger variant (varied) is used in the totals.
- Real rows with extra fields could cross the 2 KB threshold, but that would only help if the payload were much bigger. Here it is not expected to change the conclusion.

## Concerns

- The gate fails for raw hourly JSONB by a wide margin. Reducing row count (for example, one row per station per day, or fewer hours kept) or trimming the payload to the fields the pipeline uses are the obvious levers. Neither was measured here, and the brief says Steps 2-5 are for later. Those decisions belong in `docs/decisions.md`.
- Clean alone exceeds the limit at 2 years. Any hourly design needs a storage decision before the 2-year backfill window is chosen.
- The 0.5 GB cap is treated as decimal (500,000,000 B). If it is binary (512 MiB), the percentages shift by about 2.4%. The verdict does not change.
- Measured only on local Postgres 16. Supabase runs the same engine, but its on-disk overhead and free-tier accounting were not checked.
- Only the live feed is measured hourly. The archive is daily and has no hourly rows.
