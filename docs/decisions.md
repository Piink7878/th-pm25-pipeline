# Decisions and evidence

## Headline decisions

1. **Why Postgres.** One free Postgres (Supabase) holds raw, clean and mart, so each number can be traced by SQL in the same place. The free tier is about 0.5 GB, so storage was measured before any load and the design was changed to fit ([storage.md](findings/storage.md)). BigQuery sandbox was rejected because its 60-day table expiry would break the dashboard ([spec, section 7](superpowers/specs/2026-12-22-pm25-pipeline-design.md)).
2. **Why pg_cron dispatch plus GitHub Actions, not Airflow.** Supabase pg_cron fires the jobs on time and GitHub Actions runs them. GitHub `schedule` alone fired 2 of 23 slots, while pg_cron dispatch hit 38 of 38 ([scheduling.md](findings/scheduling.md)). Airflow would be a second orchestrator for three jobs (tool-stacking). **What I would use at scale:** a managed orchestrator such as Airflow, with per-task retries, alerts and logs, once there are many dependent jobs.
3. **dbt as the gate.** Quality checks are dbt tests with error severity on the candidate province-day mart, plus source freshness. A failing gate blocks the published mart rather than publishing with a warning; the seeded-fault demo shows this ([dbt.md](findings/dbt.md)).
4. **History is the hourly source; live is reconciliation.** The live `value` is a 24-hour rolling mean, not an hour ([verdict](#hourly-vs-24-hour-rolling-verdict)). Hourly values come from the history service. The live feed is compared with history by a warn-only test, because a gate there would block the mart whenever the source changes its smoothing ([Part 4, decision 7](#part-4-results-and-decisions)).
5. **Status thresholds 22 and 12, and a 96 h reprocess window.** A province-day is `complete` from 22 or more valid hours, `partial` from 12 to 21, and `missing` below 12, with no zero and no interpolation ([status thresholds](#status-thresholds-as-built)). Clean is incremental and reprocesses the last 96 h, so late revisions land without a full rebuild ([Part 4, decision 6](#part-4-results-and-decisions)).
6. **60-day raw retention with guarded deletes.** Raw history is deleted only where clean already holds the same key (live raw is deleted by age), and the job is a dry run unless told otherwise. At 12 months the projection is 240.9 MB, 48.2% of the 500 MB cap, which the user kept as the retention choice ([storage.md](findings/storage.md); [Part 4, decision 6](#part-4-results-and-decisions)).

## Operations calendar

Dates in UTC. Each row says what to do and where the evidence lives.

| Date (UTC) | What happens | What to do | Evidence |
|---|---|---|---|
| 2026-12-29 07:32 | Air4Thai leaf certificate lapses | Polls must fail cleanly; never disable verification. After that time, record the poll outcome from `ops.poll_log` and the Actions runs (counts and error types only) and clear or restate the open item. | [ingest.md](findings/ingest.md); [open items](#open-items-as-of-2026-12-24) |
| 2027-03-12 | Pinned intermediates in `certs/le-intermediates.pem` expire | Refresh the bundle before this date, or verifying clients fail. | [open items](#open-items-as-of-2026-12-24) |
| 2027-03-23 | GitHub dispatch token expires | Rotate it: edit `github_dispatch_token` in the Supabase Vault UI. Then check `net._http_response` status codes; only 200 or 204 is expected. | [scheduling.md, token expiry](findings/scheduling.md) |
| Before month 10 (about 2027-10) | Raw retention and clean growth | Revisit: clean reaches the 250 MB gate after about 13 months at 60-day retention. Levers: bound clean by retention, narrow clean columns, change archive scope. | [storage.md](findings/storage.md) |
| No date (open) | History service terms and rate limits | Not found in any page read. Contacting the data owner would close it. Until then the app shows aggregates only, with attribution. | [terms.md](findings/terms.md) |
| No date (open) | Air4Thai live feed terms | Same as above. | [terms.md](findings/terms.md) |

## Task 2: CI and secret scan
- First green CI run (tests against a Postgres service container, gitleaks scan): https://github.com/Piink7878/th-pm25-pipeline/actions/runs/51115919587
- Secret scan scope: a push run scans only the pushed commits. A `workflow_dispatch` run scans the full history. There is no schedule: dispatch the workflow to re-scan history, for example before publishing.
- `.gitleaks.toml` extends the default rules with one rule for database URLs with embedded credentials. Allowlisted: the local dev value, the CI service container (same value), and the test dummy `u:p`. Checked locally with the `zricethezav/gitleaks` image (8.30.1): a fake URL is detected, and the tracked tree and the full history are clean.

# Part 1: go/no-go record

Thresholds were fixed before measuring. Status as of 2026-12-22 UTC. `OPEN` and `DESIGN CHANGE` items are not closed yet.

| Gate | Result | Evidence |
|---|---|---|
| (a) Runner reachability | **OPEN: reachable from runners (2 of 3 distinct hours: runs 2 and 3 are 20 min apart, all night hours); terms of use unknown; needs the pinned bundle** | 3 runs returned 181-182 stations (a 4th, without the pinned bundle, failed cleanly with SSLError); they show station id and timestamp present: [50900700752](https://github.com/Piink7878/th-pm25-pipeline/actions/runs/50900700752) (04:14 BKK, 182 stations, 179 with PM2.5), [51117306983](https://github.com/Piink7878/th-pm25-pipeline/actions/runs/51117306983) (00:02 BKK, 181 stations), [51122010513](https://github.com/Piink7878/th-pm25-pipeline/actions/runs/51122010513) (00:22 BKK, 181 stations). Default TLS fails (the server omits the Let's Encrypt intermediate), so the pinned bundle `certs/le-intermediates.pem` is required. Terms of use were not found (`docs/findings/air4thai.md`). Unknown terms block public serving (Part 5), not collection (Part 2). |
| (b) Station-hour data | **WORKAROUND** | The live feed is latest-only: date and time parameters are ignored (`docs/findings/air4thai.md`). Station id and per-station timestamp exist, so hourly collection works from the first scheduled run, but any hour missed before or between runs is unrecoverable. The README must say this. |
| (c) Province mapping | **GO** | 181-182 of 182 live stations carry a province in `areaEN`. Archive stations match live ids at 92.2% (2564, 71/77) and 93.75% (2567, 90/96), both above the 90% bar (`docs/findings/archive.md`, `scripts/archive_station_join.py`). Caveats: the 6 unmatched codes look retired, the province comes from the live feed only, and a code match does not prove the same location. |
| (d) Storage | **DESIGN CHANGE, chosen: trimmed payload, 60-day raw retention, narrow clean layer** (not a shrunk window) | Naive design (full payload, all hours kept) is 1.9 GB per year = 379% of the 0.5 GB cap: FAIL. Chosen design, 6 months of live data: 177.9 MB (35.6%) PASS against 250 MB, on the local 8.1 MB baseline. 12 months: 264.2 MB (52.8%) FAIL; 30-day raw retention is the lever for 12 months (227.2 MB, 45.4%). `docs/findings/storage.md`. |

## Decisions taken
- **Backfill window:** the PCD daily PM2.5 CSVs are nationwide (despite the "Bangkok Metropolitan Region" title), one file per year 2554-2567 (14 CSV resources listed). The spec's 1-2 year window is the plan. Hourly archive 2554-2564 was NOT FOUND as a downloadable file (leads: a disaster-agency hourly set and a NARIT hourly PM2.5 set, not downloaded). So the archive can feed daily station values only.
- **Storage design (gate d):** six months of live hourly data; raw payload trimmed to the fields the pipeline uses; raw deleted after 60 days; clean layer narrow; mart and archive as typed daily tables. Total 177.9 MB on the local baseline (8.1 MB). Supabase's measured empty-database baseline is 11.1 MB (+3.0 MB), so the total is about 181 MB (36.2%). 12 months is not chosen: it needs 30-day raw retention, about 230 MB (46%) with the Supabase baseline. The retention job must run regularly or raw grows past 60 days.
- **G2 must be re-scoped in Part 2.** G2 says re-running any hour, day or month changes nothing. With 60-day raw retention, a day or month older than 60 days can be rebuilt from the clean layer only, not from raw. Part 2 must scope G2 to the raw window or define it on the clean layer.
- **Retention (from gate d):** trimmed raw payload, raw deleted after 60 days (chosen); 30 days is the lever if 12 months must fit. Keep the unique index on clean. Dropping the raw index does not make 12 months fit (252.5 MB, 50.5%).
- **Province-mapping source:** live feed `areaEN` last segment, whitespace collapsed and case-folded (76 raw values, 75 case-folded). Stations with no match are excluded from the mart and counted in a reliability metric.
- **Sentinels seen so far:** none in the two daily archive files sampled (numeric only). The hourly feed's sentinel set is still to be learned in Part 2.
- **Terms of use:** Air4Thai terms not located: check with PCD before the README claims anything about reuse. data.go.th dataset licence label is "Open Data Common" (full text not retrieved). Unknown terms block public serving (Part 5), not collection (Part 2).
- **Archive window (accepted):** 2023-01-01 to 2023-06-30 plus calendar 2024, about 1.5 years. The spec allows 1 to 2 years. CE 2022 (`2565`) is not loaded. It can be added later with `python scripts/backfill_archive.py --years 2565 2566 2567 --target supabase`; the load is idempotent.
- **Sources dropped:** none yet.

## Open items before Part 1 closes
1. Supabase: DONE. `select 1` works locally and from a GitHub runner via the Session pooler (IPv4): [run 51132029444](https://github.com/Piink7878/th-pm25-pipeline/actions/runs/51132029444); the log shows no host or URL. Empty-database size on Supabase is 11.1 MB (local baseline was ~8.1 MB), so the storage figures shift up by about 3 MB: verdicts unchanged.
2. Gate (a): one Bangkok-daytime runner run, and the Air4Thai terms of use.
3. Pinned bundle: the bundle has no leaf certificate; it adds the intermediates the server omits. Renewal under the current Let's Encrypt intermediates already works. The real risk is the server's leaf certificate, which expires 2026-12-29 07:32 UTC and is apparently not auto-renewed. If it lapses, every verifying client fails. Part 2 needs a clean failure, an alert, and a recorded user decision. Never use `verify=False`. Refresh the bundle before 2027-03-12, when the pinned intermediates expire.

# Part 2: results and decisions

Evidence and queries: `docs/findings/ingest.md`. Aggregates only; run IDs are GitHub Actions run numbers.

## Part 2 results
- Collection start: run 51154244678, 2026-12-22 19:52:42 UTC (poll_id 1).
- Live: 2 manual runs (51154244678: 181 inserted; 51170010395: 160 inserted, 21 existing, 0 conflicting, 0 rejected). Supabase holds 341 station-hours for 181 stations. Scheduled runs: resolved in Part 4 (pg_cron dispatch, 38 of 38 slots; see docs/findings/scheduling.md). The exit check's 4 scheduled polls is not met.
- Archive (Supabase): 49,692 station-days (2566.csv 15,272; 2567.csv 34,420). A re-run reports `unchanged` for every row. The archive runs have no Actions run ID.
- Database: 17,159,859 B = 3.43% of the 0.5 GB cap (query in `docs/findings/ingest.md`).
- Payload: 107.5 B JSON average. `pm25` is a string at `payload->>'pm25'`.

## Revision-table deviation from spec section 8
Spec section 8 says duplicates are "resolved by latest `ingested_at`". The build keeps the first payload per (station_id, hour_utc) (`ON CONFLICT DO NOTHING`). A later, different payload goes to `raw.air4thai_revision` (keyed on payload) and is counted in `rows_conflicting`. Part 3 decides which version wins (latest `ingested_at` in clean). This is the only revision signal a latest-only feed gives G4. Revision counts come from `raw.air4thai_revision` (0 rows so far), not from summing `rows_conflicting`. Approved in `docs/superpowers/plans/2026-12-23-part2-ingest-raw-backfill.md`.

## Archive window and gaps
- Loaded: 2023-01-01 to 2023-06-30 (file 2566, 87 stations) and 2024-01-01 to 2024-12-31 (file 2567, 96 stations).
- Not loaded: 2023-07-01 to 2023-12-31. The 2566 upstream file itself stops at 2023-06-30. Upstream resources are listed for 2554-2567 only (`docs/decisions.md`, Part 1), so no 2025 file was available to load.
- The real gap from the archive end to the live start is 2025-01-01 to 2026-12-21, covering all of 2025 and most of 2026. The "2 years" exit item is therefore not fully met.
- The archive is daily only. It is not hourly data.

## Archive units unverified
The archive values are numeric and in range (the loader's checks on the local load found no out-of-range cells; the check output is not kept in the repo). The unit (assumed ug/m3) is not confirmed against the source.

## Terms of use (reviewed 2026-12-24, Part 5)
The DGA Open Government License (data.go.th datasets, which covers the yearly archive) permits republishing and derived works with a stated source and one fixed sentence. For the live Air4Thai feed and the history service no terms were found: the open item stays. The public app is therefore aggregates only, with attribution (the user's default for unclear terms). Details, quotes and the attribution wording: `docs/findings/terms.md`. Contacting the Pollution Control Department would close the open item.

## G2 re-scope
G2 (idempotent loads) holds for raw within the 60-day raw window. A day or month older than that is rebuilt from the clean layer, not from raw. Raw is retained 60 days; the retention job is built in Part 4.

## TLS
`sslmode=require` is accepted for Supabase: `src/db.py` sets it for remote hosts without an explicit sslmode. `verify-full` is planned for Part 4.

## Hourly vs 24-hour rolling (verdict)
**Verdict: the live `value` is a 24-hour rolling mean, not an hourly reading.** Evidence, counts only. Investigation notes (local, not in the repo): 125 of 175 live values equal the mean of history hours T-23..T within 0.05, 0 of 175 one-hour values match within 0.05, the 2566 AQI formula matches 180 of 180 stations, and the PCD announcement 2566 says the PM2.5 AQI input is the continuous 24-hour average, rounded to 1 decimal. In the repo, `docs/findings/history.md`: 174 of 175 within 0.5, 3 of 175 one-hour values, 105 of 175 for the mean of T-24..T-1. `recon_live_vs_history` is the reproducible re-run.
- Tolerances: 0 of 175 one-hour matches is within 0.05 (investigation notes); 3 of 175 is within 0.5 (`docs/findings/history.md`).
- PCD announcement 2566 (ข้อ 4): the PM2.5 AQI input is the continuous 24-hour average, rounded to 1 decimal. The announcement text and the notes are local, not in the repo.

Why the old criterion was wrong: "identical consecutive pairs below 10% means hourly" cannot separate the two. A 1-decimal rolling mean has about 8.9% identical consecutive pairs, so it passes the 10% bar. The criterion is replaced by the reconciliation: `recon_live_vs_history` (each live value against the mean of the station's valid history hours T-23..T), with the warn test `recon_agreement_rate` (warns below 90% agreement with at least 100 comparable rows). Re-run with `dbt build --select recon_live_vs_history recon_agreement_rate`.

## Certificate expiry (outcome open until 2026-12-29 07:32 UTC)
The Air4Thai leaf certificate expires 2026-12-29 07:32 UTC. The outcome is not recorded yet. The user-approved rule: check daily; if it lapses, polls fail cleanly, the gap is reported, verification is never disabled, and the bundle is refreshed if the chain changes. About 48 failure emails per day are expected.

## Open items for Part 3
- Flags: `-1` (6 of 341 so far) and JSON null in `pm25`, `aqi` or `color_id` (SQL NULL via `->>`): flag both as `negative_or_null`. Empty and non-numeric strings: none seen yet.
- Archive status value `archive`.
- Province canonicalisation seed.
- MOBILE stations via `ref.station.station_type`.

Gate criterion (superseded): the identical-pair test above is not a valid test of hourly versus rolling values; the reconciliation in the verdict section replaces it.

# Part 3: results and decisions

Evidence and queries: `docs/findings/dbt.md`. Aggregates only; run IDs are GitHub Actions run numbers.

## Part 3 results
- First real `dbt build` on Supabase: Actions run 51197484791 (2026-12-22 about 23:26-23:29 UTC). Seed PASS=2; build PASS=50 WARN=0 ERROR=0 SKIP=0. Recorded in `ops.dbt_run` as `ok`, built 10, passed 40, failed 0, warned 0. Log checked: no host, user, project ref or password.
- CI run 51197145429: all three jobs green. Its `dbt-build` job ran on an empty Postgres 16 service container, so it is not real data.
- Live (547 station-hours, 181 stations, 13 distinct hours): 539 valid. Flags: `negative_or_null` 8, all `-1` (no JSON null), `out_of_range` 0, `stuck` 0.
- Archive (49,692 station-days): all valid. `out_of_range` 0, `negative_or_null` 0.
- Mart: `mart_province_day` holds 31,793 archive rows and 74 live rows (74 provinces, one day, all `missing`). `mart_station_day` is empty (0 rows): no station-day has 12 valid hours yet.
- Source freshness of `raw.air4thai_station_hour`: PASS (warn after 3 h, error after 12 h).
- The gate did not trip on real data. Its tests (`gate_valid_share_recent_days`, `gate_unmapped_station_share`, `gate_future_hours`) all passed.
- Hourly vs 24-hour rolling: **resolved (verdict, see the 'Hourly vs 24-hour rolling (verdict)' section above): the live `value` is a 24-hour rolling mean.** The hourly values now come from the history service.

## Status thresholds (as built)
Province-day status in `mart.mart_province_day`:
- Live: `missing` if no station contributes; `complete` if `hours_behind` >= 22; `partial` if >= 12; otherwise `missing`. A live mean is published only when `hours_behind` >= 12.
- Archive: `archive` if any station contributes, otherwise `missing`.
- `hours_behind` counts distinct valid UTC hours per province per BKK day, over `clean.clean_station_hour`.

Gates (error severity). They guard `clean.mart_province_day_candidate` and everything downstream of it. The valid-share and future-hours gates read `clean_station_hour`, so a failure skips `mart_station_day`, the candidate and the published `mart_province_day` (the seeded-fault demo, which exercises the valid-share gate, shows 3 models skipped). The unmapped-share gate reads `dim_station`, so a failure skips only the candidate and `mart_province_day`.
- Valid-share (`gate_valid_share_recent_days`) reads `clean_station_hour`: a BKK day from the last 3 days with >= 100 station-hours must be at least 50% valid.
- Unmapped share (`gate_unmapped_station_share`) reads `dim_station`: more than 10% of non-mobile stations without a province fails.
- Future hours (`gate_future_hours`) reads `clean_station_hour`: any station-hour more than 1 h after now fails.
- The candidate's own tests: `mart_status_matches_hours` (status follows `hours_behind` and `stations_used`; archive rows have no hour count and are `missing` exactly when no station contributes), `mart_province_day_key_unique`, and `accepted_values` on `source` and `status`.
- The flag and status rules have unit tests; the Part 3 build ran 31 dbt unit tests (Part 4 adds more).

## Latest version wins
`stg_air4thai_station_hour` takes, per (station, hour), the row with the latest `ingested_at` (then highest `poll_id`) across the first payload (`raw.air4thai_station_hour`) and the later payloads (`raw.air4thai_revision`). `n_versions` counts the payloads. This supersedes "first payload kept" as the decision for clean output; the raw tables are unchanged.

## MOBILE exclusion
Stations with `station_type = 'MOBILE'` (10 of 181 live stations) are excluded from the province mapping and the mart. History is never requested for them (Part 4), so they have no hourly rows in `clean.clean_station_hour`; `clean.dim_station` carries `is_mobile`.

## Archive precedence and the 2025 hole
- A province-day with any archive row takes its archive value, and live rows for that day are dropped from the mart.
- The archive covers 2023-01-01 to 2023-06-30 and calendar 2024 (`docs/decisions.md`, Part 2). There is no 2025 archive file, and 2023 H2 is also missing (the upstream 2566 file stops at 2023-06-30). Live data starts 2026-12-22 (UTC), so 2025 and most of 2026 have no province-day rows at all. This is a known hole, not a bug.
- Archive station codes with no live station: 7 per year (2023: 7 of 87; 2024: 7 of 96). They stay in archive clean. They are not in the mart, because the mart maps stations through the live province label.

## Province seed provenance
- `dbt/seeds/province_alias.csv` (75 rows) maps `label_key` to `province`. The label key is the last segment of the live feed's `areaEN`, whitespace collapsed and case-folded (Part 1 decision). The label-to-province pairs come from the live feed, not from an external source. Every live non-mobile station maps (0 unmapped).
- `dbt/seeds/sentinel_values.csv`: the sentinel values are `-1`, `999` and `-` (`token` is the file's CSV header, not a value). These are flagged `sentinel`.

## Part 3 is resolved
Part 3 no longer proceeds on the hourly-reading assumption. The question is settled by the verdict above (the live value is a 24-hour rolling mean), and the stuck rule and station-day means run on true one-hour values from the history service (`raw.air4thai_history_hour`).

## Known limits
- `day_closed` means the calendar BKK day has ended. It does not mean the data are final: late hours or revisions can still arrive.
- `first_day` (the first mart day) is `collection_start.first_day`: `min(date_bkk)` of `clean.clean_station_hour`, the first BKK day that has history-based clean rows (Part 4, decision 4). It is read from clean, not raw, so raw retention cannot shrink the spine.
- `mart.mart_station_day` is published without a candidate gate. Its only gate is the upstream clean-layer tests. Upgrade: add a candidate model if a consumer outside the gate reads it.
- The valid-share gate evaluates whole BKK days. Valid hours earlier in the day dilute an outage, so a short outage trips it only when half of that day's rows are invalid.
- The stuck rule needs 12 consecutive identical hours. On the 16,416 hourly history rows of the Part 4 local build, `flag_stuck` = 0 (a measured result on hourly data, `docs/findings/history.md`), not a structural zero.
- `day_closed` and the end of the spine (today's BKK date) are true only as of `built_at`. A later build changes them.

## What Part 4 inherits
- **Scheduled ingest:** `ingest-live` has a cron (`7,37 * * * *`, workflow active on master) and has produced 0 scheduled events. All four ingest runs are `workflow_dispatch`: 51154244678, 51170010395, 51179824132, 51193818185. Resolved in Part 4: pg_cron dispatch is live (see "Part 4 cutover").
- **Scheduled build:** `dbt-build` is manual by design (`workflow_dispatch` only). Part 4 decides whether it runs on a schedule. Resolved in Part 4: pg_cron dispatch at 03:30 UTC plus a GitHub `schedule` backstop (decision 5). Without a working ingest cron, a manual build publishes an empty day as `missing` (see the dbt findings).
- **Freshness outcome:** the source freshness step runs after the recorder, so its result is not stored in `ops.dbt_run`. Resolved in Part 4: decision 8 (stored in `ops.dbt_run.freshness`).
- **Closed days and spine end:** `day_closed` and the end of the spine are true only as of `built_at`. Part 4 must read them with `built_at`.
- **Incremental and reprocess window:** the build is a full refresh; no window exists yet. Raw is kept 60 days (G2, `docs/decisions.md` Part 2). Resolved in Part 4: `clean_station_hour` is incremental with `reprocess_hours` = 96 (decision 6).
- **Revision metrics:** `raw.air4thai_revision` has 26 rows on Supabase (2026-12-23), and 26 clean rows have `n_versions > 1`, so real revisions exist. Resolved in Part 4: revision counts per day in `sql/queries/reliability.sql` (`history_revisions_by_day`, `live_revisions_by_day`).
- **`ops.dbt_run` metrics:** one row per build with status, counts and failed-test IDs. A seeded-fault row is local evidence only.
- **Stale poll rows:** a `running` poll row older than 10 minutes counts as failed.
- **TLS:** `verify-full` for Supabase was planned for Part 4. Resolved in Part 4: the verify-full option is built and checked locally (see "TLS verification option"); CI stays on `require`.
- **Stuck and station-day validation:** resolved by the hourly history source (Part 4). The live value is only a cross-check (`recon_live_vs_history`).

# Part 4 results and decisions

Evidence and queries: `docs/findings/history.md`, `docs/findings/dbt.md`; scheduling evidence in `docs/findings/scheduling.md` (Task 6). Counts only.

## Part 4 decisions (the reviewer should attack these)
1. History raw follows the live rule: first payload wins; a later different payload goes to `raw.air4thai_history_revision`; staging takes the latest `ingested_at`. Re-fetching overlapping windows is the only way to see PCD revise an hour. Cost if wrong: the revision table fills (bounded by 60-day retention).
2. Own `ops.history_sync_log`, not extra rows in `ops.poll_log`, because `poll_log` feeds the live freshness check and the 48-slot hit rate. `poll_log` only gains `trigger`. Cost: two log tables.
3. Hours with live data but no history are not materialised in `clean_station_hour` (no value, never valid). They are counted per day as `live_only_station_hours` in `mart_source_coverage_day`, with the warn test `warn_live_only_share`. It looks only at the last 3 closed BKK days: today's partial day is excluded because early in the BKK day every live hour is still live-only (it would warn daily). No per-station-hour flag.
4. The mart spine starts at the first day in `clean_station_hour` (`collection_start`), so a history backfill fills the 2026 hole. Back-filled days older than the history's reliable depth show `missing` or `partial`, which is true.
5. Cadence: history sync at 02:17 and 14:17 UTC (about 170 requests each, cap 250); daily build 03:30 UTC; live ingest unchanged (`7,37`). Recovery bound: history re-creates an hour only inside the sync window (`max(48, hours since the last ok sync + 24)`, capped at 144 h, one request per station); beyond 6 days without a successful sync, hours need a manual `--since`. `dbt-build` has a GitHub `schedule` backstop (`30 9 * * *`). After the token expires (2027-03-23) every pg_cron dispatch gets a 401 while the jobs still show succeeded (see the net._http_response check in docs/findings/scheduling.md); the GitHub backstops are then the only trigger, and the measured GitHub cron is poor. Freshness is checked only inside the build; a dead build is visible only as a stale dbt-build tile on the app's reliability tab; nothing alerts (open item).
6. `clean_station_hour` becomes incremental and is never full-refreshed (`reprocess_hours` = 96; backfills widen the window with a var). Why: 60-day raw retention plus a full-refresh clean would silently delete old days from the mart. Retention deletes history raw only when it is already in clean; live raw is deleted by age only. Storage (measured in Task 7, `docs/findings/storage.md`, gate d 250 MB): with 60-day raw retention, 12 months = 240.9 MB (48.2% of the 500 MB cap, PASS); clean grows 9.7 MB per month, so the limit is reached after about 12.9 months. The recon table is a view and costs no storage (had it stayed a table, 12 months would be about 261 MB). 60-day retention kept by user decision, 2026-12-24.
7. `recon` is a warn, not a gate: agreement within 0.5, evidence baseline 174 of 175, warn below 0.90 with at least 100 comparable rows. It checks a source relationship, not mart validity; a gate would block the mart whenever PCD changes its smoothing.
8. Freshness thresholds: live poll warn 75 min, error 6 h (`ops.poll_log`, successful rows); history sync warn 18 h, error 36 h; raw live hour keeps 3 h / 12 h. Freshness runs before the build and its outcome is stored in `ops.dbt_run.freshness`; an `error` fails the job after the recording.
9. If history terms are refused: stop syncing. The fallback is option A2 of the investigation (station-day = live value labelled 23:00 BKK), a separate small plan. The live collector stays as insurance and as the reconciliation reference.

## Part 4 cutover (2026-12-23 to 2026-12-24)
- Ingest dispatch: `ingest-live-dispatch` live from 2026-12-23 13:37:00 UTC; first Actions run 51345663393 (workflow_dispatch, success). Window 13:37 UTC to 08:07 UTC: 38 of 38 pg_cron slots succeeded (`cron.job_run_details`), 38 GitHub `workflow_dispatch` runs succeeded.
- History dispatch: `ingest-history-dispatch` first fired 2026-12-24 02:17:00 UTC, HTTP 204, Actions run 51489998296.
- Build dispatch: `dbt-build-dispatch` first fired 2026-12-24 03:30:00 UTC, HTTP 204, Actions run 51500885552 (success, 71 tests passed).
- Evidence and the check queries: `docs/findings/scheduling.md`, "Measurements" and "Cutover log".

## TLS verification option (Part 4, Task 8)
- `src/db.py::connect_kwargs`: for a remote host, `PM25_SSLROOTCERT` (path to the CA file) makes the default `sslmode=verify-full` with that root. Without it the default stays `require` (encrypts, does not verify the server).
- `PM25_SSLMODE` overrides a DSN `sslmode` in both places: psycopg (`connect_kwargs`) and dbt (`scripts/run_dbt.py::build_env`, which passes `DBT_SSLMODE` and `DBT_SSLROOTCERT` to `dbt/profiles.yml`). Local hosts are never changed.
- The CA file is committed at `certs/supabase-prod-ca-2021.crt` (public). CI jobs still connect with `require`; no workflow sets `PM25_SSLROOTCERT` yet (not done).
- TLS check result (2026-12-24, local, with the Supabase root CA file supplied by the user): `verify-full works` through the pooler, from both psycopg (`connect_kwargs`) and dbt (`dbt debug`: `sslmode: verify-full`, connection ok). A negative control with a wrong CA file is rejected, so the check verifies something. An empty `DBT_SSLROOTCERT` is accepted by dbt and falls back to `require`. CI still runs on `require`: switching it needs the CA file in a CI secret or the repo (the file is a public root certificate), which is not done yet.

## Reader role and the pg_net exposure (accepted 2026-12-24, Part 5)
The public app logs in as `pm25_reader`, created by `sql/005_app_reader_role.sql` (NOLOGIN until the owner enables it; 10 s statement timeout; 5 connections; `select` on five aggregate-only views in schema `app` and nothing else). Checked on Supabase after the first migrate (Actions run 51584483190), from the owner connection with `has_table_privilege`: true for the five views; false for `ops`, `raw`, `clean`, `mart`, `ref` and `vault.decrypted_secrets`; no `create` on `app` or `public`.

**Known exposure, accepted by the user (option A, 2026-12-24):** Supabase gives schema `net` (pg_net, owner `supabase_admin`) `USAGE` to PUBLIC and grants PUBLIC `select` on `net.http_request_queue` and `net._http_response`. The `postgres` role cannot revoke this. Any database role with a login, the reader included, can therefore read queued request headers, which contain the GitHub dispatch token, for the milliseconds to seconds a request sits in the queue (pg_cron fires at :07 and :37, 02:17, 14:17 and 03:30 UTC). **Found in the final review, same cause (checked 2026-12-24 from the owner connection):** PUBLIC also has `EXECUTE` on `net.http_get`, `net.http_post`, `net.http_delete` and `net.http_collect_response`, and `postgres` cannot revoke it (a test revoke in a rolled-back transaction left `has_function_privilege('pm25_reader', ...)` true). Anyone holding the reader DSN can therefore make the database send HTTP requests, not only read the queue. The DSN is only in the app's Streamlit secrets and the role has a 10 s timeout and 5 connections. The queue was empty when checked. `cron.*` and `extensions.*` objects were also readable by privilege but the role has no `USAGE` on those schemas, so they are unreachable.

Why it is acceptable: the reader's connection string lives only in Streamlit Cloud secrets; the dispatch token is fine-grained (Actions read/write on this one repository, expires 2027-03-23) and cannot read repository secrets or push code, so the worst case is extra workflow runs (and extra polling of Air4Thai) until the token is revoked. Mitigations: revoke the token at github.com (Settings, fine-grained tokens) and replace the Vault entry if the reader DSN is ever exposed; the sweep test in `tests/test_app_role.py` covers every schema except `app`, `pg_catalog` and `information_schema`, but it cannot see Supabase's `net` schema in CI (the CI Postgres has none), so the exposure is checked by hand on Supabase. Rejected alternatives: a snapshot file instead of a login (no exposure, but a stale app and a derived data file in a code-only repo); a shorter token life (a recurring manual step for a small gain).

## Open items (as of 2026-12-24)
Each item has its date or condition and what it blocks.
- **GitHub dispatch token expiry, 2027-03-23.** Blocks the pg_cron dispatches after that date. Symptom: pg_cron still shows `succeeded`, but GitHub returns 401; check `net._http_response` status codes (only 200 or 204 is expected). Renewal steps: `docs/findings/scheduling.md`, "Token expiry".
- **History service terms of use and rate limits: still not stated anywhere found (reviewed 2026-12-24, `docs/findings/terms.md`).** The public app is aggregates only with attribution; collection is unchanged. Mitigations in place: generic User-Agent, sequential requests, delay and cap (about 170 requests per sync, cap 250).
- **Air4Thai terms of use: not found (reviewed 2026-12-24); the pcd.go.th footer reserves copyright.** The archive on data.go.th is under the DGA Open Government License. Same handling as above. `docs/findings/air4thai.md`.
- **Air4Thai leaf certificate lapses 2026-12-29 07:32 UTC.** Polls then fail cleanly and are reported. TLS verification is never disabled; the bundle is refreshed only if the chain changes.
- **Pinned intermediates expire 2027-03-12.** Refresh `certs/le-intermediates.pem` before that date, or verifying clients fail.
- **Archive covers about 1.5 years.** Loaded: 2023-01-01 to 2023-06-30 and calendar 2024. Not loaded: 2023 H2, 2025, and the 2565 file (CE 2022). Blocks nothing hard, but the archive is not the full 1 to 2 years; load 2565 with `python scripts/backfill_archive.py --years 2565 --target supabase` if wanted.
- **History depth measured on one station only.** Blocks the 144 h recovery bound being treated as proven for all stations until measured on more.
- **No alert for a dead dbt-build.** Freshness is checked inside the build, so a build that never starts raises nothing. The app's dbt-build tile turns stale (36 h late, error at 72 h) and shows it to anyone who looks; the GitHub backstop and manual checks are the rest.
- **Bangkok-daytime runner probe still wanted.** Blocks closing gate (a) reachability for daytime runs (Part 1 open item 2).
- **Clean table growth.** Raw retention stays at 60 days (user decision, 2026-12-24). Clean growth reaches the 250 MB gate after about 13 months. Levers: bound clean by retention, narrower clean columns, archive scope. Revisit before month 10.
- **Archive daily mean versus the 00..23 label window: unverified.** Blocks nothing in the current marts. It would matter for any hour-level comparison of archive values with hourly history (the archive is a daily mean; its label window is not checked).
