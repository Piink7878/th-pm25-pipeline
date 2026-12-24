# Storage measurement (Task 4, gate d)

Date of measurement: 2026-12-23. Database: local Postgres 16 in docker compose (host port 5433). Scratch schema `scratch_storage`, dropped at the end of every run (confirmed: 0 schemas left).

Scope: only aggregates are recorded (byte counts, row counts, percentages). No data rows, hosts or URLs.

## Result

| Scenario | Raw (JSONB, hourly) | Clean (hourly) | Mart (province-day) | Total | % of 0.5 GB cap | Gate (d) <= 50% (250 MB) |
|---|---|---|---|---|---|---|
| 1 year, 182 stations | 1,713.5 MB | 181.4 MB | 2.2 MB | 1,897.1 MB | 379.4% | FAIL |
| 2 years, 182 stations | 3,427.0 MB | 362.8 MB | 4.3 MB | 3,794.2 MB | 758.8% | FAIL |
| 2 years, simple rule (3 x raw) | 10,281.1 MB | n/a | n/a | 10,281.1 MB | 2,056.2% | FAIL |

**Gate (d): FAIL** for this design (full payload, full hourly retention). The 2-year estimate is about 7.6 times the 250 MB limit. The brief's "multiply raw by 3" rule gives an even larger number (about 10.3 GB for 2 years), so it is not a useful check here. The design options that pass are in the "Design options that fit" section below.

Hourly-to-daily note: the live feed is hourly (182 stations x 8,760 h/yr = 1,594,320 rows/yr). The PCD archive is daily and has no hourly rows, so it is not part of the hourly raw/clean figures above. Its mart-shaped rows are included in the mart row below (see "Archive window").

## What the layers are

Three layers (my call, per the brief):

- raw: one row per (station_id, hour_utc), `payload jsonb`, `ingested_at`. Unique index on (station_id, hour_utc).
- clean: one row per (station_id, hour_utc), typed: `pm25 numeric(6,2)`, `flags text`, `ingested_at`. Unique index on (station_id, hour_utc).
- mart: one row per (province, date_bkk), `pm25_mean numeric(6,2)`, `hours smallint`, `status text`. Unique index on (province, date_bkk).

## Method

1. The script `scripts/measure_storage.py` creates schema `scratch_storage` and the table shapes.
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
$ export PM25_DB_PORT=5433 DATABASE_URL=<local dev url, port 5433>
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
- Clean alone for 2 years is 362.8 MB, which is already above the 250 MB limit. So 2 years of hourly clean data fails the gate even with no raw layer.
- Clean alone for 1 year is 181.4 MB, plus mart about 2.2 MB, so with the full ~823 B payload, 1 year passes only if the raw layer is dropped or stored outside the database (see "Design options that fit" for the trimmed-payload design).
- Archive window (daily, province-level): the archive spans 2011 to 2024 CE (14 daily years, see `docs/findings/archive.md`). At 77 provinces x 365 days x 14 years = 393,470 mart rows x 77.1 B, the mart for the archive window is about 30.3 MB. This is an extrapolation, not a loaded measurement.

## TOAST and JSONB compression caveat

- Identical payloads compress unrealistically well. TOAST compression only applies to values above about 2 KB. A station payload averages about 823 bytes of JSON (max 1,108 B), so it stays inline and is not compressed. As a result, the identical and varied variants differ by only 4 B per row (1,070.8 B vs 1,074.8 B). The larger variant (varied) is used in the totals.
- Real rows with extra fields could cross the 2 KB threshold, but that would only help if the payload were much bigger. Here it is not expected to change the conclusion.
- Bloat: all figures are fresh-load best cases. Clean and mart upserts (re-ingest, late corrections) leave dead tuples and index bloat until vacuum runs, and raw retention deletes do the same. Real tables will be larger than these numbers until autovacuum catches up. This was not simulated.

## Concerns

- The gate fails for raw hourly JSONB by a wide margin. Reducing row count (for example, one row per station per day, or fewer hours kept) or trimming the payload to the fields the pipeline uses are the obvious levers. The design follow-up below measures the trimmed payload and retention options. Final decisions belong in `docs/decisions.md` (Step 4).
- Clean alone exceeds the limit at 2 years. Any hourly design needs a storage decision before the 2-year backfill window is chosen.
- The 0.5 GB cap is treated as decimal (500,000,000 B). If it is binary (512 MiB), the percentages shift by about 2.4%. The verdict does not change.
- Measured only on local Postgres 16. Supabase runs the same engine, but its on-disk overhead and free-tier accounting were not checked.
- Only the live feed is measured hourly. The archive is daily and has no hourly rows.

## Chosen design (gate d)

This is a design change (trimmed payload, 60-day raw retention, narrow clean layer), not a shorter window. The chosen design is six months of live hourly data. Figures from the run below, on the local 8.1 MB baseline: 177.9 MB (35.6%) PASS. Supabase's measured empty-database baseline is 11.1 MB (+3.0 MB), which gives about 181 MB (36.2%). Twelve months needs 30-day raw retention: 227.2 MB (45.4%) locally, about 230 MB (46%) with the Supabase baseline. Part 2 must re-scope G2 because a raw day older than 60 days cannot be rebuilt from raw (see `docs/decisions.md`).

## Design options that fit

Follow-up run, same method (local Postgres 16 on port 5433, scratch schema `scratch_storage` created and dropped). The live feed is latest-only, so hourly live data starts from collection (not backfilled). Horizons are therefore 3, 6 and 12 months: 2,190, 4,380 and 8,760 hours per station. The original FAIL result above is unchanged.

Command:

```
$ export PM25_DB_PORT=5433 DATABASE_URL=<local dev url, port 5433>
$ .venv/Scripts/python.exe -I scripts/measure_storage.py --design
```

Raw here uses a trimmed payload with random values per row (`station_id`, `ts`, `pm25` with `value`, `aqi`, `color_id`, `unit`). The feed has no unit field, so `unit` is a constant. The random values mean no compression effect; the payload is far below the 2 KB TOAST threshold anyway.

The empty-database baseline is measured inside the run, as `pg_database_size` before the scratch schema is created. It is 8.09 MB in this run. An earlier check after the first run's drop gave 7.7 MB (7,695 kB). The difference is catalog bloat from the schema create/drop cycles. The 8.09 MB figure is used in the totals below. A re-run of the same command measured 8.17 MB, so the baseline varies by about 0.1 MB between runs; the re-run totals differ by under 0.2 MB and the verdicts are unchanged.

Output (aggregates only):

```
empty-database baseline (pg_database_size before scratch schema): 8092695 B = 8.09 MB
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
D: recommended combination and fixes (raw trimmed; clean narrow; mart 2 yr; archive station-day 2 yr; baseline)
  6 months, 60-day retention (recommended): raw 74.1 + clean 86.3 + mart 4.3 + archive 5.1 + baseline 8.1 = 177.9 MB = 35.6% of cap, gate (d) PASS (limit 250 MB)
  12 months, 60-day retention (recommended): raw 74.1 + clean 172.6 + mart 4.3 + archive 5.1 + baseline 8.1 = 264.2 MB = 52.8% of cap, gate (d) FAIL (limit 250 MB)
  12 months, index on raw dropped, 60-day retention: raw 62.3 + clean 172.6 + mart 4.3 + archive 5.1 + baseline 8.1 = 252.5 MB = 50.5% of cap, gate (d) FAIL (limit 250 MB)
  12 months, 30-day raw retention, index kept: raw 37.1 + clean 172.6 + mart 4.3 + archive 5.1 + baseline 8.1 = 227.2 MB = 45.4% of cap, gate (d) PASS (limit 250 MB)
  12 months, 30-day raw retention, index dropped: raw 31.2 + clean 172.6 + mart 4.3 + archive 5.1 + baseline 8.1 = 221.3 MB = 44.3% of cap, gate (d) PASS (limit 250 MB)
  6 months, 60-day retention, clean full: raw 74.1 + clean 90.7 + mart 4.3 + archive 5.1 + baseline 8.1 = 182.3 MB = 36.5% of cap, gate (d) PASS (limit 250 MB)
  12 months, 60-day retention, clean full: raw 74.1 + clean 181.4 + mart 4.3 + archive 5.1 + baseline 8.1 = 273.0 MB = 54.6% of cap, gate (d) FAIL (limit 250 MB)
```

### Scenario results (% of 500 MB cap)

- A. Trimmed raw (282.8 B/row with the unique index). With 60-day retention: 74.1 MB (14.8%) at any horizon from 3 months up. With 90-day retention: 111.2 MB (22.2%). With no retention: 6 months 225.5 MB (45.1%), 12 months 450.9 MB (90.2%). Retention is what makes raw fit.
- B. Clean, 3/6/12 months. Full (numeric, text): 45.3 / 90.7 / 181.4 MB (9.1 / 18.1 / 36.3%). Narrow (real, smallint): 43.2 / 86.3 / 172.6 MB (8.6 / 17.3 / 34.5%). The narrow row saves only 5.5 B/row (4.8%). Station ID as text and the two timestamps are most of the row, so the typing change is small.
- C. Mart 2 years (77 x 365 x 2 = 56,210 rows): 4.33 MB (0.9%). Archive station-day, 90 stations x 365 days per year: 2 years (65,700 rows) = 5.07 MB (1.0%); 14 years (459,900 rows) = 35.5 MB (7.1%). The spec's 1-2 year backfill implies the 2-year figure. The 14-year figure is the full archive window (2554-2567 BE, 2011-2024 CE) and fits too, but only as a daily station-day table.
- D. Recommended combination (raw trimmed with 60-day retention, clean narrow, mart 2 yr, archive station-day 2 yr, empty-database baseline 8.1 MB):
  - 6 months: 177.9 MB = 35.6% of cap. **PASS** (limit 250 MB). This is the recommended design.
  - 12 months: 264.2 MB = 52.8% of cap. **FAIL**, over the limit by 14.2 MB.
  - 12 months with the raw unique index dropped (60-day retention): 252.5 MB = 50.5%. **FAIL**, over by 2.5 MB. Dropping the index alone is not a valid path.
  - 12 months with 30-day raw retention (index kept): 227.2 MB = 45.4%. **PASS**, with about 23 MB headroom. 30-day raw retention is the only 12-month lever that passes on its own.
  - 12 months with 30-day raw retention and the index dropped: 221.3 MB = 44.3%. **PASS**.
  - Using clean full instead of narrow: 6 months 182.3 MB (36.5%) PASS; 12 months 273.0 MB (54.6%) FAIL.

Archive raw case. This design keeps the archive only as the typed station-day table (`arch_sd`). No archive raw JSONB is included in these totals. If an archive raw JSONB copy were kept for 2 years as well, my estimate is about 15 MB extra. That is not measured. On that estimate, 6 months would be about 193 MB (PASS) and 12 months with 30-day retention about 242 MB (PASS, tight).

### Index dominance and dropping an index

- Indexes are a large share of every hourly table: 39.5% of clean full, 41.5% of clean narrow, 15.9% of raw trimmed, and about 30% of the mart and archive tables.
- Dropping the raw unique index on (station_id, hour_utc) saves 44.9 B/row (282.8 to 237.9). At 60-day retention that is about 11.8 MB. In the 12-month scenario this takes the total from 264.2 MB to 252.5 MB, which still FAILS. The cost is that raw is no longer deduplicated on insert; dedupe would move to the clean build.
- The clean unique index is needed for dedupe and is not a candidate for dropping.

### What must be done to stay inside 50%

1. Six months: the recommended design (trimmed raw payload of about 127 B JSON per row, 60-day raw retention, narrow clean, mart and archive as typed tables) PASSES at 35.6%. It needs a retention job that deletes raw rows older than 60 days after the clean build. The job must run regularly, or raw grows past the 60-day figure.
2. Twelve months: a raw retention of 30 days is required (PASS at 45.4% with the index kept). Keeping 60 days fails at 52.8%, and dropping the index alone still fails at 50.5%. The 30-day retention job has the same requirement as in step 1.
3. Clean: keep full hourly history at narrow typing (real, smallint). It is the largest long-term layer (172.6 MB at 12 months).
4. Mart and archive: keep as is (4.3 MB + 5.1 MB for 2 years, excluding the baseline).

### Concerns from this follow-up

- The 12-month horizon is the decision point. As recommended (60-day raw retention), 12 months FAILS at 52.8%. It passes only with raw retention cut to 30 days. Dropping the raw index is not enough on its own.
- Retention figures assume the database reuses the space freed by deletes. Postgres does not return space to the OS on delete; it reuses it after vacuum. The steady-state size is therefore the retained rows at per-row bytes, but the peak can be higher until autovacuum catches up. This was not simulated.
- Supabase free-tier accounting covers the whole database, not only these tables. The baseline here (8.09 MB for the empty local database in this run) is included in the totals. Supabase's own catalogs and extensions were not measured, so the real headroom is smaller than these figures suggest.
- Clean narrow saves only 5.5 B/row. Converting `station_id` text to a smallint key (with a station dimension table) would likely save more, but that was not measured.
- Payload trimmed to about 127 B, below the brief's 150-250 B estimate. The live feed's PM2.5 block holds only `value`, `aqi` and `color_id`, so the measured payload is the realistic minimum for those fields.
- Bloat, as in the caveat above: these are fresh-load best cases. Clean and mart upserts and raw retention deletes leave dead tuples until vacuum, so real sizes will be larger.
- Synthetic values: the mart, archive and clean/trimmed rows use synthetic values and labels. The scratch database briefly held the real live station objects (from `samples/air4thai_live.json`) during the baseline and raw loads. That schema was dropped after each run. No live or archive values are recorded in these docs.

## Task 7: projection after the incremental clean layer (local, `--retention`)

Run: `DATABASE_URL=<local pm25_test> python -I scripts/measure_storage.py --retention`. Scratch schema `scratch_storage`, dropped after the run. The `pm25_test` database holds 30 days of hourly history for 182 stations (129,948 rows) with the real reference and archive loads. Values are synthetic; the per-row costs are the measured quantity.

Measured per-row bytes (the real tables copied into scratch, vacuumed):
- History raw: 123.9 B per row with the (station_id, hour_utc) primary key, from a 17,654-row copy. The payload is `{"pm25": value}`, the real shape from `src/ingest/history_parse.py`.
- Live raw: 282.8 B per row, trimmed live shape with index. Synthetic: the live raw table is empty locally.
- Clean: 72.9 B per row, from the real `clean.clean_station_hour` (129,948 rows, real model columns, no key index, because the model creates none). This replaces the 108.3 B synthetic narrow figure of the earlier design run.
- Mart, 2 years: 4.33 MB. Archive station-day, 2 years: 5.07 MB. Each is counted once.
- Baseline: 8.64 MB = database size minus the tables of the user schemas (raw, ref, ops, clean, mart). It holds catalogs and other objects, no user data. The archive table is in a user schema, so it is not in the baseline.

Totals (limit 250 MB = 50% of the 500 MB cap; mart and archive held at the 2-year figure for every horizon):

| Raw retention | Horizon | History raw | Live raw | Clean | Total | % of cap | Gate (d) |
|---|---|---|---|---|---|---|---|
| 60 days | 6 months | 32.5 MB | 74.1 MB | 58.1 MB | 182.8 MB | 36.6% | PASS |
| 60 days | 12 months | 32.5 MB | 74.1 MB | 116.3 MB | 240.9 MB | 48.2% | PASS (9 MB headroom) |
| 30 days | 6 months | 16.2 MB | 37.1 MB | 58.1 MB | 129.5 MB | 25.9% | PASS |
| 30 days | 12 months | 16.2 MB | 37.1 MB | 116.3 MB | 187.6 MB | 37.5% | PASS |

Clean growth horizon: clean is not bounded by raw retention. It adds 9.7 MB per month. The 250 MB limit is reached after about 12.9 months with 60-day retention and about 18.5 months with 30-day retention.

Recon table: `clean.recon_live_vs_history` is a view (materialized as a view since the Part 4 final review), so it adds no storage and is not in the totals above. It was built as a table before that change: about 262k rows at 60-day retention, about 20 MB (an estimate from the row count, not measured). The projection did not include it, and with that table the 12-month total would be about 261 MB, over the limit. The 12-month figure of 240.9 MB and the 12.9-month horizon therefore hold only with the view. Its readers are the warn test `recon_agreement_rate` and one query block in `sql/queries/reliability.sql`.

What the numbers show: gate (d) passes at 12 months with the 60-day retention now in the workflow, but only narrowly (48.2%). No scenario fails at 12 months. Clean growth is what consumes the headroom; the limit is about 13 months out at 60 days. The levers, not chosen (user decision): bound clean by retention, narrow the clean columns, or change archive scope.

Caveats: the projection leaves out raw.air4thai_history_revision, raw.air4thai_revision and the raw rows kept forever for late first arrivals (see dbt.md); they are probably small but the 60-day headroom is only about 9 MB. Per-row costs are local measurements on synthetic values (history and clean have the real shapes; live is a trimmed synthetic shape). Dead tuples from deletes and autovacuum are not simulated, so steady-state size may be higher. Supabase catalogs and extensions beyond the baseline are not measured. Mart and archive are held at 2 years for all horizons: mart grows, so the 12-month totals are slightly low.
