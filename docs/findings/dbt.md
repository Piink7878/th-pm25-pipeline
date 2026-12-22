# dbt quality gate (Part 3, Task 4)

Date: 2026-12-23. Local database only (localhost:5433, pm25). Aggregates only: no data rows.

## Gate on real local data

`python scripts/run_dbt.py --target local -- build` after restore: `Done. PASS=50 WARN=0 ERROR=0 SKIP=0 TOTAL=50`
(47 from Tasks 1-3 plus the 3 gate tests `gate_valid_share_recent_days`, `gate_future_hours`, `gate_unmapped_station_share`).
Final build after fix round 1: `Done. PASS=50 WARN=0 ERROR=0 SKIP=0 NO-OP=0 REUSED=0 TOTAL=50`.

## Seeded fault, local only

Command: `python scripts/seeded_fault_demo.py` with `DATABASE_URL` set to localhost:5433/pm25. The demo refuses any other host, port or database before connecting, and checks the effective host and port again after connecting (`_guard` from `tests/conftest.py`). Each dbt build clears `dbt/target/run_results.json` first; a build exit code other than 0 or 1, or a missing results file, stops the demo before anything is recorded.

Seeded batch: a `raw.air4thai_revision` row with `pm25 = "-1"` and `poll_id = -1` for every station-hour in raw in the latest 3 BKK days (177 rows), so it wins the latest-version rule in staging. Seeded rows are deleted before, after and at step 5. The cleanup runs in a `finally` and cannot hide the original error.

Output of the latest run (dbt lines are shown as printed by the demo, with ANSI colour codes removed):

```
PASS 0 guard and precondition largest recent day has 162 raw rows
  dbt: 23:08:40  Done. PASS=50 WARN=0 ERROR=0 SKIP=0 NO-OP=0 REUSED=0 TOTAL=50
  recorded status=ok seeded_fault=False built=10 skipped=0 passed=40 failed=0 warned=0
PASS 1 baseline build passes status=ok mart_rows=31867 checksum=d584b455d0c5
PASS 2 seeded batch inserted rows=177
  dbt: 23:09:35  Completed with 1 error, 0 partial successes, and 0 warnings:
  dbt: 23:09:35  Done. PASS=29 WARN=0 ERROR=1 SKIP=20 NO-OP=0 REUSED=0 TOTAL=50
  recorded status=blocked seeded_fault=True built=7 skipped=3 passed=22 failed=1 warned=0
PASS 3a valid-share gate fails
PASS 3b mart_province_day skipped
PASS 3c mart unchanged mart_rows=31867
PASS 4 seeded run recorded status=blocked seeded_fault=True
  dbt: 23:11:08  Done. PASS=50 WARN=0 ERROR=0 SKIP=0 NO-OP=0 REUSED=0 TOTAL=50
PASS 5 restored build passes removed=177 status=ok
DEMO PASS
cleanup removed=0
```

Step 3's checksum is md5 over province, date, source, value, station count, hours, status and day_closed (built_at excluded).

The seeded build has `ERROR=1 SKIP=20`: the gate test fails and everything downstream of it is skipped, including `mart_province_day`.

## Valid-share gate: scope

The valid-share gate evaluates whole BKK days with at least 100 `clean_station_hour` rows. A short outage therefore trips it only when invalid rows reach half of that day's rows. Hours earlier in the same day that are valid dilute the share (known limit). The seeded fault replaces every hour of the last 3 BKK days, so it trips the gate with a wide margin.

## ops.dbt_run rows (local, as queried after the final build)

| run_id | recorded (UTC) | seeded_fault | status | models_built | models_skipped | tests_passed | tests_failed | tests_warned |
|---|---|---|---|---|---|---|---|---|
| 2 | 2026-12-22 22:48 | false | ok | 10 | 0 | 40 | 0 | 0 |
| 3 | 2026-12-22 22:49 | true | blocked | 7 | 3 | 22 | 1 | 0 |
| 4 | 2026-12-22 22:55 | false | ok | 10 | 0 | 40 | 0 | 0 |
| 5 | 2026-12-22 22:55 | true | blocked | 7 | 3 | 22 | 1 | 0 |
| 6 | 2026-12-22 23:08 | false | ok | 10 | 0 | 40 | 0 | 0 |
| 7 | 2026-12-22 23:09 | true | blocked | 7 | 3 | 22 | 1 | 0 |

Runs 2-3 are from the first demo run, 6-7 from the re-run after fix round 1. Runs 4-5 were recorded at 22:55 UTC by a demo run that is not in the session transcript; the cause is unverified. The failed test in each blocked run is `gate_valid_share_recent_days`. Three nodes were skipped downstream of it, including `mart_province_day` (checked in step 3b).

## Known limit

`mart.mart_station_day` is published without a candidate gate. Its only gate is the upstream clean-layer tests. Its tests do not stop the table being rebuilt when the mart is wrong. Mart tests attach to `clean.mart_province_day_candidate`, so only `mart_province_day` is protected. Upgrade: add a candidate model for `mart_station_day` if it is ever read by consumers outside the gate.

## Real data run on Supabase (run 51197484791)

Measured 2026-12-22 23:30-23:31 UTC, after the run. Read-only `select`s and aggregates, run from a throwaway script outside the repo (`.venv/Scripts/python.exe`, `src.target.connect_target('supabase')`, no writes, no data rows). Hosts, URLs and passwords were never printed. Actions run 51197484791 built with `PASS=50 WARN=0 ERROR=0 SKIP=0` (seed PASS=2) and recorded `ok`, `built=10 passed=40 failed=0 warned=0`. The CI run 51197145429 `dbt-build` job used an empty Postgres 16 service container, so it is not real data.

Queries (SQL as run; `flag_*` columns come from `clean.clean_station_hour`):
- Live flags: `select count(*), count(*) filter (where flag_out_of_range), ... filter (where flag_negative_or_null), ... filter (where flag_sentinel), ... filter (where flag_stuck), ... filter (where is_valid) from clean.clean_station_hour`.
- Archive flags: same shape on `clean.clean_station_day_archive` (no sentinel or stuck columns: daily archive has no such rules).
- Station classes: `select count(*), count(*) filter (where is_mobile), count(*) filter (where province is null and not is_mobile) from clean.dim_station`; unmapped labels: `select province_label, count(*) from clean.dim_station d join ref.station s using (station_id) where d.province is null and not d.is_mobile group by 1`.
- Identical consecutive hours: self-join of `clean.clean_station_hour` on `hour_utc = hour_utc + interval '1 hour'`, same station, both `pm25` not null.
- Run lengths: gaps-and-islands over `raw.air4thai_station_hour` (longest run of consecutive hours per station).
- Mart: `select source, status, count(*) from mart.mart_province_day group by 1, 2`; `select count(*) from mart.mart_station_day`.
- Archive codes: `count(distinct station_id) filter (where station_id not in (select station_id from ref.station))` by year.
- Ops: `select ... from ops.dbt_run order by run_id desc`.
- Freshness: `python scripts/run_dbt.py --target supabase -- source freshness`.
- Versions: `importlib.metadata` in `.venv`, cross-checked with `requirements-dbt.txt`.

### Flag counts
| Table | Rows | out_of_range | negative_or_null | sentinel | stuck | valid |
|---|---|---|---|---|---|---|
| clean.clean_station_hour (live) | 547 | 0 | 8 | 8 | 0 | 539 (98.5%) |
| clean.clean_station_day_archive | 49,692 | 0 | 0 | n/a | n/a | 49,692 (100%) |

- The 8 live `negative_or_null` rows are also the 8 sentinel rows: `negative_or_null` and `sentinel` both set = 8, null only = 0, sentinel only = 0. So all 8 are the value `-1` (no JSON null seen in this run).
- Stuck: 0 of 547 (0%). Caveat: the stuck rule needs 12 or more consecutive hours with the same value. The longest run of consecutive hours in raw is 4 hours, and 0 stations have 24 or more. So 0 is structural: stuck cannot fire on this data, and it is essentially untested on real live data. Low flat readings can be flagged once a station reports 12 consecutive hours.

### Stations
- 181 stations in `ref.station` (dim_station). Mobile: 10 (`station_type = 'MOBILE'`, excluded from the mart).
- Unmapped non-mobile stations: 0. No label text to print.
- Archive station codes with no live station (`ref.station`), distinct per year: 2023: 7 of 87; 2024: 7 of 96. These differ from the 6 unmatched codes in `docs/findings/archive.md` (file-level 2564 and 2567 comparison); not reconciled here.

### Mart
- `mart.mart_province_day`: `archive / archive` 31,793 rows; `live / missing` 74 rows. The live rows are 74 provinces on one BKK day (2026-12-23), all `missing`, because the live spine starts at `first_day` (23 Dec BKK) and no province reaches 12 valid hours yet.
- `mart.mart_station_day`: 0 rows. No station-day has 12 valid hours yet, so the province live mean is empty too. The mart is ungated (known limit below).

### Source freshness
`source freshness` on `raw.air4thai_station_hour`: PASS (dbt, 2026-12-22 23:30:58 UTC; warn after 3 h, error after 12 h). The 23:30 result is the state at my run, not at the Actions run.

### Versions
dbt-core 1.12.8 and dbt-postgres 1.11.0 (`requirements-dbt.txt`; the same versions are installed in `.venv`).

### Latest ops.dbt_run rows (Supabase)
| run_id | recorded (UTC) | github_run_id | status | built | skipped | passed | failed | warned | seeded_fault |
|---|---|---|---|---|---|---|---|---|---|
| 1 | 2026-12-22 23:28:52 | 51197484791 | ok | 10 | 0 | 40 | 0 | 0 | false |

There is one row. Seeded-fault rows exist only in the local demo database (runs 3, 5, 7 in the local table above). None are on Supabase (`seeded_fault_rows = 0`).

### Hourly vs 24-hour rolling (Part 2 recheck)
Result: **inconclusive; the gate criterion cannot be evaluated yet.** The criterion (Part 2 in `docs/decisions.md`) needs stations that report 24 consecutive hours; the longest run here is 4 hours and 0 stations qualify. The first clause is not applicable on the data available. The identical-pair share on 1-hour pairs is 9 of 190 (4.7%), below the 10% bar, but that clause is for 24-hour stations, so the pooled number does not pass the gate. The median change against a 24-hour rolling mean cannot be computed. The stuck rule and station-day means therefore stay unvalidated. Part 2's measure was 3 identical out of 39 one-hour pairs; the pool has grown to 9 out of 190.

### Stale station timestamps
Six station-hours (6 stations) carry `hour_utc` before 22 Dec BKK, and they are more than a day older than `ingested_at`. The oldest is 2026-11-11 07:00 UTC. They fall before the live mart spine, so they reach no mart row. This matches the note in `docs/findings/ingest.md`: the feed's timestamp can be days old.
