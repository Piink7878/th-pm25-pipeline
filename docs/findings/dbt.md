# dbt quality gate (Part 3)

Date: 2026-12-23. The gate and the seeded-fault demo ran on the local database (localhost:5433, pm25). The Supabase section uses read-only aggregates. No data rows are shown anywhere in this file.

## Gate on real local data

Final build after the review fix round: `Done. PASS=58 WARN=0 ERROR=0 SKIP=0 NO-OP=0 REUSED=0 TOTAL=58`
(2 seeds, 6 table models, 2 view models, 17 data tests, 31 unit tests). The 17 data tests include the 3 gate tests `gate_valid_share_recent_days`, `gate_future_hours` and `gate_unmapped_station_share`.
The review round added 8 unit tests (clean-layer value, sentinel, bounds and stuck cases; a staging precedence test (a later `ingested_at` beats a higher `poll_id`; the equal-timestamp tie-break itself is untested)) and an archive rule in `mart_status_matches_hours`.

Mutation check of the archive rule: in a scratch edit, `null::int` for archive `hours_behind` was changed to `0::int` in `mart_province_day_candidate`. `dbt run --select mart_province_day_candidate` then `dbt test --select mart_status_matches_hours` returned `FAIL 31793` (every archive row). The model was restored with `git checkout`, rebuilt, and the test returned `PASS`.

## Seeded fault, local only

Command: `python scripts/seeded_fault_demo.py` with `DATABASE_URL` set to localhost:5433/pm25. The demo refuses any other host, port or database before connecting, and checks the effective host and port again after connecting (`_guard` from `tests/conftest.py`). Each dbt build clears `dbt/target/run_results.json` first; a build exit code other than 0 or 1, or a missing results file, stops the demo before anything is recorded.

Seeded batch (Part 4, Task 4): a `raw.air4thai_history_revision` row with `pm25 = "-1"` and `sync_id = -1` for every station-hour in `raw.air4thai_history_hour` in the latest 3 BKK days (8,208 rows), so it wins the latest-version rule in staging. Seeded rows are deleted before, after and at step 5. The cleanup runs in a `finally` and cannot hide the original error.

Output of the latest run (Part 4, Task 4, `DATABASE_URL` set to localhost:5433/pm25, ANSI colour codes removed):

```
PASS 0 guard and precondition largest recent day has 4104 history rows
  dbt: 17:06:26  Done. PASS=73 WARN=0 ERROR=0 SKIP=0 NO-OP=0 REUSED=0 TOTAL=73
  recorded status=ok seeded_fault=False built=13 skipped=0 passed=60 failed=0 warned=0
PASS 1 baseline build passes status=ok mart_rows=32163 checksum=1f81140d4f01
PASS 2 seeded batch inserted rows=8208
  dbt: 17:07:48  Completed with 1 error, 0 partial successes, and 0 warnings:
  dbt: 17:07:48  Done. PASS=41 WARN=0 ERROR=1 SKIP=31 NO-OP=0 REUSED=0 TOTAL=73
  recorded status=blocked seeded_fault=True built=8 skipped=5 passed=33 failed=1 warned=0
PASS 3a valid-share gate fails
PASS 3b mart_province_day skipped
PASS 3c mart unchanged mart_rows=32163
PASS 4 seeded run recorded status=blocked seeded_fault=True
  dbt: 17:09:59  Done. PASS=73 WARN=0 ERROR=0 SKIP=0 NO-OP=0 REUSED=0 TOTAL=73
PASS 5 restored build passes removed=8208 status=ok
PASS 5b restored mart matches baseline mart_rows=32163 checksum=1f81140d4f01
DEMO PASS
cleanup removed=0
```

Step 5b is the Review Focus 6 check: after the seeded batch is removed, the mart checksum equals the step 1 baseline. Step 3's checksum is md5 over province, date, source, value, station count, hours, status and day_closed (built_at excluded).

The seeded build has `ERROR=1 SKIP=31` (Part 4 build, 73 nodes). The gate test fails and 5 models are skipped: `mart_station_day`, `mart_province_day_candidate`, `mart_province_day`, `collection_start` and `recon_live_vs_history` (`ops.dbt_run.skipped_models`, run 3). Step 3b checks the published mart.

## Valid-share gate: scope

The valid-share gate evaluates whole BKK days with at least 100 `clean_station_hour` rows. A short outage therefore trips it only when invalid rows reach half of that day's rows. Hours earlier in the same day that are valid dilute the share (known limit). The seeded fault replaces every hour of the last 3 BKK days, so it trips the gate with a wide margin.

## ops.dbt_run rows (local, as queried after the final build)

As queried after the 23:51 demo, the local table no longer holds runs 2-7 above. It has run 2 (ok) and run 3 (blocked) from that demo, and run 1, a `blocked` row with github_run_id 424242 recorded at 23:22 UTC. Run 1 matches the integration test `test_record_inserts_one_row_and_never_prints_host`; this wave ran only the unit suite, and the origin of the row is not established.

| run_id | recorded (UTC) | seeded_fault | status | models_built | models_skipped | tests_passed | tests_failed | tests_warned |
|---|---|---|---|---|---|---|---|---|
| 2 | 2026-12-22 22:48 | false | ok | 10 | 0 | 40 | 0 | 0 |
| 3 | 2026-12-22 22:49 | true | blocked | 7 | 3 | 22 | 1 | 0 |
| 4 | 2026-12-22 22:55 | false | ok | 10 | 0 | 40 | 0 | 0 |
| 5 | 2026-12-22 22:55 | true | blocked | 7 | 3 | 22 | 1 | 0 |
| 6 | 2026-12-22 23:08 | false | ok | 10 | 0 | 40 | 0 | 0 |
| 7 | 2026-12-22 23:09 | true | blocked | 7 | 3 | 22 | 1 | 0 |

Runs 2-3 are from the first demo run, 6-7 from the re-run after fix round 1. Runs 4-5 were recorded at 22:55 UTC by a reviewer's re-run of the demo; the cause of the extra run is unverified. The failed test in each blocked run is `gate_valid_share_recent_days`. Three nodes were skipped downstream of it, including `mart_province_day` (checked in step 3b).

## Known limit

`mart.mart_station_day` is published without a candidate gate. Its only gate is the upstream clean-layer tests. Its tests do not stop the table being rebuilt when the mart is wrong. Mart tests attach to `clean.mart_province_day_candidate`, so only `mart_province_day` is protected. Upgrade: add a candidate model for `mart_station_day` if it is ever read by consumers outside the gate.

The freshness outcome is not stored in `ops.dbt_run`, and `day_closed` and the spine end are true only as of `built_at` (see `docs/decisions.md`, Part 4 list).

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

The 547 live rows come from the four ingest runs, all `workflow_dispatch`: 51154244678, 51170010395, 51179824132 and 51193818185. The first two gave 341 station-hours (`docs/findings/ingest.md`); the last two added 206 (547 minus 341; not split per run). No run was scheduled, see Cron gap below.

- The 8 live `negative_or_null` rows are also the 8 sentinel rows: `negative_or_null` and `sentinel` both set = 8, null only = 0, sentinel only = 0. So all 8 are the value `-1` (no JSON null seen in this run).
- Stuck: 0 of 547 (0%). Caveat: the stuck rule needs 12 or more consecutive hours with the same value. The longest run of consecutive hours in raw is 4 hours, and 0 stations have 24 or more. So 0 is structural: stuck cannot fire on this data, and it is essentially untested on real live data. Low flat readings can be flagged once a station reports 12 consecutive hours.

### Stations
- 181 stations in `ref.station` (dim_station). Mobile: 10 (`station_type = 'MOBILE'`, excluded from the mart).
- Unmapped non-mobile stations: 0. No label text to print.
- Archive station codes with no live station (`ref.station`), distinct per year: 2023: 7 of 87; 2024: 7 of 96. These differ from the 6 unmatched codes in `docs/findings/archive.md` (file-level 2564 and 2567 comparison); not reconciled here.

### Mart
- `mart.mart_province_day`: `archive / archive` 31,793 rows; `live / missing` 74 rows. The live rows are 74 provinces on one BKK day (2026-12-23), all `missing`, because the live spine starts at `first_day` (23 Dec BKK) and no province reaches 12 valid hours yet.
- Why the live rows are all `missing`: the four polls gave 5 distinct UTC hours on 23 Dec BKK (checked: `count(distinct hour_utc)` = 5 over 526 clean rows for that date). `hours_behind` needs 12 valid hours for `partial` and 22 for `complete`, so no province reaches the threshold and every live row is `missing`.
- `mart.mart_station_day`: 0 rows. No station-day has 12 valid hours yet, so the province live mean is empty too. The mart is ungated (see Known limit above).

### Source freshness
`source freshness` on `raw.air4thai_station_hour`: PASS (dbt, 2026-12-22 23:30:58 UTC; warn after 3 h, error after 12 h). The 23:30 result is the state at the time of the local query, not at the Actions run. The Actions run's own `Source freshness` step also succeeded (run 51197484791, checked with `gh run view` on 2026-12-23).

### Versions
dbt-core 1.12.8 and dbt-postgres 1.11.0 (`requirements-dbt.txt`; the same versions are installed in `.venv`).

### Latest ops.dbt_run rows (Supabase)
| run_id | recorded (UTC) | github_run_id | status | built | skipped | passed | failed | warned | seeded_fault |
|---|---|---|---|---|---|---|---|---|---|
| 1 | 2026-12-22 23:28:52 | 51197484791 | ok | 10 | 0 | 40 | 0 | 0 | false |

There is one row. Seeded-fault rows exist only in the local demo database (runs 3, 5, 7 in the local table above). None are on Supabase (`seeded_fault_rows = 0`).

### Hourly vs 24-hour rolling (verdict, Part 4)
Verdict: the live `value` is a 24-hour rolling mean (`docs/decisions.md`, verdict section). The Part 2 identical-pair criterion is superseded: a 1-decimal rolling mean has about 8.9% identical consecutive pairs, so it passes the 10% bar. Reconciliation: `recon_live_vs_history` with the warn test `recon_agreement_rate`.

### Stale station timestamps
21 station-hours are dated before the first collection day (23 Dec BKK, the first day of `ingested_at` in staging): 6 on 11 Nov to 21 Dec BKK (oldest 11 Nov, 1 row each on 11 Nov, 18 Nov, 19 Dec, 20 Dec; 2 on 21 Dec) and 15 on 22 Dec BKK. They reach no mart row, because the live spine starts on 23 Dec. This matches the note in `docs/findings/ingest.md`: the feed's timestamp can be days old. Verified by one read-only aggregate query on 2026-12-23.

## Cron gap and the next build

- The ingest cron (`7,37 * * * *` in `.github/workflows/ingest-live.yml`, workflow active on master) has produced 0 scheduled events. All four ingest runs are `workflow_dispatch`: 51154244678 (2026-12-22 19:52 UTC), 51170010395 (21:07), 51179824132 (21:54), 51193818185 (23:06).
- `dbt-build` is manual by design (`workflow_dispatch` only). This is separate from the cron gap.
- Why the live mart is all `missing`: see the Mart bullet above. Four polls cannot give 12 valid hours on one BKK day.
- What changed in Part 4: 23 Dec is no longer a feed-outage gap when the history sync has run. Local database counts (not Supabase, not yet measured): 4,104 history station-hours on 23 Dec, 166 with live rows as well, 62 complete and 12 partial province-days, none missing (table below). The live cron still needs its own check (Task 6).

## Part 4 province-day status and source coverage (local, counts only)
Local database after `python scripts/run_dbt.py --target local -- build` (PASS=80 WARN=0 ERROR=0 SKIP=0 TOTAL=80, including the three coverage unit tests). The `warn_live_only_share` test passed with no warning, but it is unexercised on real data here: `live_only` is 0 on every day. Spine: `collection_start` 2026-12-20 onward, through today (2026-12-24).

Province-days per status (`mart.mart_province_day`):

| BKK day | complete | partial | missing |
|---|---|---|---|
| 2026-12-20 | 72 | 1 | 1 |
| 2026-12-21 | 70 | 3 | 1 |
| 2026-12-22 | 72 | 0 | 2 |
| 2026-12-23 | 62 | 12 | 0 |
| 2026-12-24 | 0 | 0 | 74 |

Coverage rows (`mart.mart_source_coverage_day`, MOBILE excluded; `expected_polls` = 48 on every row):

| BKK day | live | history | both | history_only | live_only | ok_polls |
|---|---|---|---|---|---|---|
| 2026-12-20 | 1 | 4104 | 1 | 4103 | 0 | 0 |
| 2026-12-21 | 2 | 4104 | 2 | 4102 | 0 | 0 |
| 2026-12-22 | 0 | 4104 | 0 | 4104 | 0 | 0 |
| 2026-12-23 | 166 | 4104 | 166 | 3938 | 0 | 1 |
| 2026-12-24 | 0 | 0 | 0 | 0 | 0 | 0 |

On this local data, `ok_polls` is not a hit rate: the local `ops.poll_log` holds only a few polls. Measured hit rates will be in `docs/findings/scheduling.md` (Task 6). `live_only` is 0 on every day, so `warn_live_only_share` is unexercised on real data here.
`warn_live_only_share` covers the last 3 closed BKK days; today's partial day is excluded because early in the BKK day every live hour is still live-only, which would warn daily.

Valid station-hours on 2026-12-20..24 in `clean.clean_station_hour`: 15,646. 2026-12-24 is the current day, so its zero rows show no data yet, not an outage.

## Task 7: incremental clean layer and raw retention (local, counts only)

Design (`dbt/models/clean/clean_station_hour.sql`): `materialized='incremental'`, `unique_key=['station_id','hour_utc']`, `incremental_strategy='delete+insert'`, `full_refresh=false`. On an incremental run W = coalesce(max(hour_utc) in clean, -infinity) minus `reprocess_hours` (96, in `dbt/dbt_project.yml`). Raw history is read from W - 24 h, so a stuck run that straddles W is counted whole; only hours >= W are written. An empty clean table does not freeze the model: coalesce gives -infinity and all raw rows are emitted.

Limits (documented, not defects):
- Revisions older than the window are not reflected. The sync re-fetches about 48 to 168 h, so later revisions are invisible, not absent.
- Hours first arriving later than the 96 h window (for example after partial syncs) never enter clean, because the model never reads them. Their raw rows are kept forever, since retention deletes raw only where clean holds the key. Lever: `dbt build --vars '{reprocess_hours: 168}'` (or wider) for a run that must pick them up; the default stays 96.
- `--full-refresh` is a no-op on this model (`full_refresh=false`), so it cannot delete clean. Dropping `clean.clean_station_hour` is destructive once raw is trimmed: the dropped hours cannot be rebuilt from raw.
- Backfill widens the window, run locally against the target: `dbt build --select clean_station_hour+ --vars '{reprocess_hours: 1200}'` (50 days, at most the retention minus 24 h, so a stuck flag never comes from partial raw).

Supabase precondition, before the first incremental build: `clean.clean_station_hour` must be rebuilt on history data. Either a recorded `dbt-build` run ID from after the Task 4 push, or a one-time `drop table clean.clean_station_hour` (user-approved) before the first incremental build. Otherwise Part 3 live-rolling rows stay forever and `collection_start` moves earlier, adding spurious spine days.

Retention: `python scripts/apply_retention.py --target supabase --days 60 --execute` runs in `dbt-build.yml` after a successful record. Raw history rows are deleted only where clean holds the same (lower(station_id), hour_utc); live raw is deleted by age. Dry run by default, minimum 30 days, one transaction, idempotent.

Predicate pushdown (M2, `EXPLAIN (ANALYZE)` of the compiled incremental query on `pm25_test`, 129,948 raw history rows, 30 days x 182 stations): the window predicate is pushed below `row_number()`. The raw scan on `air4thai_history_hour` carries `Filter: hour_utc >= ($5 - 24 h)` and read 22,022 rows, not 129,948. It is still a sequential scan, because the primary key leads with station_id and nothing indexes hour_utc alone. No restructure was needed.
The same plan shows a nested loop over the stuck-run join (`HashAggregate` re-run per row, 22,022 loops), and the query took 21.6 s. The incremental run on `pm25_test` after the raw delete took 17.5 s for 17,654 rows. This is the likely cause of the 169.6 s run recorded below. Fixed in the join-free commit below.

Local runs (counts and checksums; clean checksum = md5 of ordered clean rows; mart checksum = md5 of ordered mart content columns):

| Step | Database | Result |
|---|---|---|
| `dbt build --full-refresh` before the change (precondition) | pm25 | PASS=80 |
| `dbt build --select clean_station_hour` after the change (20 unit tests: 16 existing with `is_incremental: false`, 4 incremental; 6 data tests; the model) | pm25 | PASS=27 |
| Same selection with the window-boundary unit test added (21 unit tests; it pins W and the 96 h, it cannot pin the read bound, because once the lookback is 11 h or more the read filter cannot change a written flag; the EXPLAIN note above is the evidence that the read is bounded) | pm25_test | PASS=28 |
| Full `dbt build`, run 1 (incremental) | pm25 | PASS=84, clean 2,920 rows, model `INSERT 0 2920 in 2.48s` (`scripts/run_dbt.py` log, not committed) |
| Full `dbt build`, run 2 (incremental) | pm25 | PASS=84, clean 2,920 rows, model `INSERT 0 2920 in 2.51s`; clean and mart checksums identical to run 1 |
| Raw history with hour before 2026-12-22 00:00 UTC deleted (1,240 rows, all in clean), full `dbt build` | pm25 | PASS=84, model inserted 1,680 rows in 169.6 s (see the EXPLAIN note above), clean 2,920 rows and same checksum, mart 32,105 rows and same checksum |
| First full `dbt build` on `pm25_test` (30 days, 129,948 raw rows) | pm25_test | PASS=84, model created 129,948 rows in 2.98 s |

Erosion check, as the brief defines it (M4, `pm25_test`; the synthetic data is random, so a stuck run straddling W was probably not exercised, and the unchanged checksum shows only that delete+insert leaves out-of-batch keys alone): raw history OLDER than the window was deleted. W = max(clean.hour_utc) - 96 h = 2026-12-19 17:00 UTC. Deleted 112,294 raw history rows with hour before W, all present in clean (guarded delete). Raw history left: 17,654 rows (the hours at or after W). Then full incremental `dbt build`, PASS=84; the model inserted 17,654 rows (17.5 s). Result: clean 129,948 rows, checksum unchanged; mart 34,103 rows, checksum unchanged; old mart rows (`date_bkk < 2026-12-20`) 33,733 before and after, all present.

Seeded fault demo (`python scripts/seeded_fault_demo.py`, pm25): all steps PASS. Baseline mart 32,105 rows; seeded batch of 1,960 rows blocked by the valid-share gate (run recorded `blocked`, `seeded_fault = true`); mart unchanged; restored build PASS=84 and the mart matches the baseline checksum.

Tests (final): `pytest` (non-integration) 167 passed, 56 deselected. Integration `pytest -o addopts="" -m integration` on `pm25_test`: 56 passed, including 9 retention tests (mixed-case ids for history hour and revision, history revision kept when missing from clean, plus the original seven). The integration fixtures drop the `raw`, `ref` and `ops` schemas of the database they run on, so they run only against `pm25_test`, never `pm25`; `pm25_test` is disposable and was emptied by that run.

## Join-free stuck-run detection (before and after, pm25_test)

The stuck-run join (`runs` joined to a grouped `runs`) planned as a nested loop with the grouped side re-run per row. The fix: the run length is `count(*) over (partition by station_id, run_id)` in a window, then `run_len >= 12`. Same flag semantics; the final left join to the stuck keys is unchanged.

Population: `pm25_test`, 129,948 raw history rows (30 days x 182 stations, synthetic values with `setseed(0.5)`), rebuilt from scratch for each side. Counts and seconds only.

| Measure | Before (join) | After (window) |
|---|---|---|
| `EXPLAIN (ANALYZE)` execution, incremental query | 21,643 ms | 120.6 ms |
| Re-run of the same select, wall clock | 22.11 s | 0.18 s |
| Nested loops in plan | 1 (grouped side re-run 22,022 times) | 0 |
| Output rows of the incremental select | 17,654 | 17,654 (same ordered md5) |
| First full build, clean model | 2.98 s (129,948 rows) | 3.06 s (129,948 rows) |
| Clean checksum after first build | e3799144... | e3799144... (identical) |
| Mart checksum after first build | 6eafb304... (34,103 rows) | 6eafb304... (identical) |
| `dbt build --select clean_station_hour` | PASS=28 (21 unit tests, 6 data tests, model) | PASS=28, all unit tests unchanged |

Full build after the change on the fresh population: PASS=85.

## Part 5, Task 2: reader role and app views

Migration `sql/005_app_reader_role.sql` creates the NOLOGIN role `pm25_reader` (connection limit 5, `statement_timeout = 10s`) and the `app` schema. dbt builds the five `app` views as views and grants `select` to the role. The role has no password; the owner sets LOGIN by hand.

Local `pm25` (localhost:5433), `python -m src.migrate` (005 applied), `dbt seed` (PASS=2), full `dbt build` (PASS=103, ERROR=0). Row counts after the build (counts only; the local database holds 4 days of collection):

| View | Rows |
|---|---|
| `app.app_province_day` | 32,105 (archive 31,809, complete 88, partial 1, missing 207) |
| `app.app_collection_day` | 4 |
| `app.app_rejections_day` | 0 |
| `app.app_source_coverage_day` | 4 |
| `app.app_pipeline_status` | 1 (no ok poll and no ok history sync on this database; one ok dbt run) |

Tests: `tests/test_app_role.py` on `pm25_test` (CI: `needs_dbt`, run after `dbt build`): 6 passed. Unit suite (non-integration) 185 passed.

Review fix (Part 5, Task 2): the 60-day filters cut the aggregation of `app_collection_day` and `app_rejections_day` but not the scan of `clean_station_hour` (its `date_bkk` filter is applied to the whole table); measure the view before the clean table nears the 250 MB gate. `stations_reporting` includes MOBILE and unmapped stations, unlike `mart_source_coverage_day`, which excludes MOBILE.
