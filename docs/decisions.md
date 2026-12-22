# Decisions and evidence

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
- Live: 2 manual runs (51154244678: 181 inserted; 51170010395: 160 inserted, 21 existing, 0 conflicting, 0 rejected). Supabase holds 341 station-hours for 181 stations. Scheduled runs: not yet observed (PENDING). The exit check's 4 scheduled polls is not met.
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

## Terms of use still unknown (blocks Part 5)
No Air4Thai terms of use were found. This blocks public serving (Part 5), not collection.

## G2 re-scope
G2 (idempotent loads) holds for raw within the 60-day raw window. A day or month older than that is rebuilt from the clean layer, not from raw. Raw is retained 60 days; the retention job is built in Part 4.

## TLS
`sslmode=require` is accepted for Supabase: `src/db.py` sets it for remote hosts without an explicit sslmode. `verify-full` is planned for Part 4.

## Hourly vs 24-hour rolling (answer)
Inconclusive. Exactly 1 hour apart: 39 pairs, 3 identical (7.7%), median absolute change 0.5, correlation 0.996. Any gap: 157 pairs, 8 identical, median absolute change 0.5, correlation 0.993. GATE for Part 3: the stuck rule and station-day means must not be treated as validated until this is resolved. Recheck after at least 24 hours of collection, for stations with consecutive hours: (a) compare the share of consecutive-hour pairs with identical values and the hour-to-hour variance with the same measures on the archive daily means; (b) check the Air4Thai site page or label for the field. Keep the answer 'inconclusive' until both are done.

## Certificate expiry (PENDING)
The Air4Thai leaf certificate expires 2026-12-29 07:32 UTC. The outcome is not recorded yet. The user-approved rule: check daily; if it lapses, polls fail cleanly, the gap is reported, verification is never disabled, and the bundle is refreshed if the chain changes. About 48 failure emails per day are expected.

## Open items for Part 3
- Flags: `-1` (6 of 341 so far) and JSON null in `pm25`, `aqi` or `color_id` (SQL NULL via `->>`): flag both as `negative_or_null`. Empty and non-numeric strings: none seen yet.
- Archive status value `archive`.
- Province canonicalisation seed.
- MOBILE stations via `ref.station.station_type`.

Gate criterion (written before the recheck): the PM2.5 field is treated as an hourly reading only if, after at least 24 h of collection, the share of consecutive-hour pairs with an identical value is below 10% for stations reporting 24 consecutive hours and the median absolute hour-to-hour change is clearly larger than that of a 24 h rolling mean computed from the same rows; otherwise Part 3 flags/stuck rules and station-day means are re-scoped.
