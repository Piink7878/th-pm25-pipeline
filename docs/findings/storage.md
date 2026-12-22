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

## Design options that fit

Follow-up run, same method (local Postgres 16 on port 5433, scratch schema `scratch_storage` created and dropped). The live feed is latest-only, so hourly live data starts from collection (not backfilled). Horizons are therefore 3, 6 and 12 months: 2,190, 4,380 and 8,760 hours per station. The original FAIL result above is unchanged.

Command:

```
$ export PM25_DB_PORT=5433 DATABASE_URL=postgresql://pm25:pm25@localhost:5433/pm25
$ .venv/Scripts/python.exe -I scripts/measure_storage.py --design
```

Raw here uses a trimmed payload with random values per row (`station_id`, `ts`, `pm25` with `value`, `aqi`, `color_id`, `unit`). The feed has no unit field, so `unit` is a constant. The random values mean no compression effect; the payload is far below the 2 KB TOAST threshold anyway.

Output (aggregates only):

```
trimmed payload: avg 126.8 B JSON per row
raw_trim: rows 131040, total 37060608 B, table 31170560 B, indexes 5890048 B (15.9% of total), per row 282.8 B
raw_trim_noidx: rows 131040, total 31170560 B, table 31170560 B, indexes 0 B (0.0% of total), per row 237.9 B
clean_full: rows 131040, total 14909440 B, table 9019392 B, indexes 5890048 B (39.5% of total), per row 113.8 B
clean_narrow: rows 131040, total 14188544 B, table 8298496 B, indexes 5890048 B (41.5% of total), per row 108.3 B
mart: rows 56210, total 4333568 B, table 3055616 B, indexes 1277952 B (29.5% of total), per row 77.1 B
arch_sd: rows 65700, total 5070848 B, table 3579904 B, indexes 1490944 B (29.4% of total), per row 77.2 B
mart 2 yr (77 x 365 x 2 = 56210 rows): 4.33 MB
archive station-day 2 yr (90 x 730 = 65700 rows): 5.07 MB; 14 yr (459900 rows): 35.50 MB
A/B: layer size by live horizon (182 stations, hourly, latest-only from now)
  raw trimmed, 3 months, no retention: 398580 rows, 112.7 MB = 22.5% of cap
  raw trimmed, 3 months, 60-day retention: 262080 rows, 74.1 MB = 14.8% of cap
  raw trimmed, 3 months, 90-day retention: 393120 rows, 111.2 MB = 22.2% of cap
  clean narrow, 3 months: 398580 rows, 43.2 MB = 8.6% of cap
  clean full, 3 months: 398580 rows, 45.3 MB = 9.1% of cap
  raw trimmed, 6 months, no retention: 797160 rows, 225.5 MB = 45.1% of cap
  raw trimmed, 6 months, 60-day retention: 262080 rows, 74.1 MB = 14.8% of cap
  raw trimmed, 6 months, 90-day retention: 393120 rows, 111.2 MB = 22.2% of cap
  clean narrow, 6 months: 797160 rows, 86.3 MB = 17.3% of cap
  clean full, 6 months: 797160 rows, 90.7 MB = 18.1% of cap
  raw trimmed, 12 months, no retention: 1594320 rows, 450.9 MB = 90.2% of cap
  raw trimmed, 12 months, 60-day retention: 262080 rows, 74.1 MB = 14.8% of cap
  raw trimmed, 12 months, 90-day retention: 393120 rows, 111.2 MB = 22.2% of cap
  clean narrow, 12 months: 1594320 rows, 172.6 MB = 34.5% of cap
  clean full, 12 months: 1594320 rows, 181.4 MB = 36.3% of cap
D: recommended combination (raw trimmed, 60-day retention; clean narrow; mart 2 yr; archive station-day 2 yr)
  6 months: raw 74.1 + clean 86.3 + mart 4.33 + archive 5.07 = 169.8 MB = 34.0% of cap, gate (d) PASS (limit 250 MB)
  6 months with clean full instead: 174.2 MB = 34.8% of cap, PASS
  12 months: raw 74.1 + clean 172.6 + mart 4.33 + archive 5.07 = 256.2 MB = 51.2% of cap, gate (d) FAIL (limit 250 MB)
  12 months with clean full instead: 264.9 MB = 53.0% of cap, FAIL
```

### Scenario results (% of 500 MB cap)

- A. Trimmed raw (282.8 B/row with the unique index). With 60-day retention: 74.1 MB (14.8%) at any horizon from 3 months up. With 90-day retention: 111.2 MB (22.2%). With no retention: 6 months 225.5 MB (45.1%), 12 months 450.9 MB (90.2%). Retention is what makes raw fit.
- B. Clean, 3/6/12 months. Full (numeric, text): 45.3 / 90.7 / 181.4 MB (9.1 / 18.1 / 36.3%). Narrow (real, smallint): 43.2 / 86.3 / 172.6 MB (8.6 / 17.3 / 34.5%). The narrow row saves only 5.5 B/row (4.8%). Station ID as text and the two timestamps are most of the row, so the typing change is small.
- C. Mart 2 years (77 x 365 x 2 = 56,210 rows): 4.33 MB (0.9%). Archive station-day, 90 stations x 365 days per year: 2 years (65,700 rows) = 5.07 MB (1.0%); 14 years (459,900 rows) = 35.5 MB (7.1%). The spec's 1-2 year backfill implies the 2-year figure. The 14-year figure is the full archive window (2554-2567 BE, 2011-2024 CE) and fits too, but only as a daily station-day table.
- D. Recommended combination (raw trimmed with 60-day retention, clean narrow, mart 2 yr, archive station-day 2 yr):
  - 6 months: 169.8 MB = 34.0% of cap. **PASS** (limit 250 MB).
  - 12 months: 256.2 MB = 51.2% of cap. **FAIL**, over the limit by 6.2 MB.
  - Using clean full instead of narrow: 6 months 34.8% PASS; 12 months 53.0% FAIL.

### Index dominance and dropping an index

- Indexes are a large share of every hourly table: 39.5% of clean full, 41.5% of clean narrow, 15.9% of raw trimmed, and about 30% of the mart and archive tables.
- Dropping the raw unique index on (station_id, hour_utc) saves 44.9 B/row (282.8 to 237.9). At 60-day retention that is about 11.8 MB, which would bring 12 months to about 244 MB (48.9%), a PASS with about 5.6 MB of headroom. This is derived from the measured rows, not a separate measurement. The cost is that raw is no longer deduplicated on insert; dedupe would move to the clean build.
- The clean unique index is needed for dedupe and is not a candidate for dropping.
- Derived, not measured: retention to 30 days would give raw 37.1 MB (instead of 74.1 MB), bringing 12 months to about 219 MB (43.8%).

### What must be done to stay inside 50%

1. Raw: trimmed payload (about 127 B of JSON per row) with a retention job that deletes raw rows older than 60 days after the clean build. The job needs to run regularly, or raw grows past the 60-day figure.
2. Either drop the raw unique index (append-only raw, dedupe in clean) or cut raw retention to 30 days. Either one keeps 12 months under 50%; the first is a much smaller margin.
3. Clean: keep full hourly history at narrow typing (real, smallint); it is the largest long-term layer.
4. Mart and archive: keep as is (under 10 MB combined for 2 years).

### Concerns from this follow-up

- The 12-month horizon is the decision point. As recommended, 12 months FAILS at 51.2%. Gate (d) passes only if the raw index is dropped or raw retention is shortened.
- Retention figures assume the database reuses the space freed by deletes. Postgres does not return space to the OS on delete; it reuses it after vacuum. The steady-state size is therefore the retained rows at per-row bytes, but the peak can be higher until autovacuum catches up. This was not simulated.
- Supabase free-tier accounting covers the whole database, not only these tables. The empty local scratch baseline was 7.7 MB (database size after drop, from the first run). Supabase's own catalogs and extensions were not measured, so the real headroom is smaller than these figures suggest.
- Clean narrow saves only 5.5 B/row. Converting `station_id` text to a smallint key (with a station dimension table) would likely save more, but that was not measured.
- Payload trimmed to about 127 B, below the brief's 150-250 B estimate. The live feed's PM2.5 block holds only `value`, `aqi` and `color_id`, so the measured payload is the realistic minimum for those fields.
- All numbers are local Postgres 16 with synthetic values. The archive rows use synthetic station codes and province labels; no real archive or live values are in the database or the docs.
