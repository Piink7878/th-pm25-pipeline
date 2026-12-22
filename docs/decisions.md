# Decisions and evidence

## Task 2: CI and secret scan
- First green CI run (tests against a Postgres service container + gitleaks full-history scan): https://github.com/Piink7878/th-pm25-pipeline/actions/runs/51115919587

# Part 1: go/no-go record

Thresholds were fixed before measuring. Status as of 2026-12-23. `PENDING` items are not closed yet.

| Gate | Result | Evidence |
|---|---|---|
| (a) Runner reachability | **GO, pending one daytime run** | 3 runs returned 181-182 stations, 178-179 with PM2.5, station id and timestamp present: [50900700752](https://github.com/Piink7878/th-pm25-pipeline/actions/runs/50900700752) (04:14 BKK), [51117306983](https://github.com/Piink7878/th-pm25-pipeline/actions/runs/51117306983) (00:02 BKK), [51122010513](https://github.com/Piink7878/th-pm25-pipeline/actions/runs/51122010513) (00:22 BKK). Run 3 is only 20 min after run 2, so all runs are night hours: a Bangkok-daytime run is still wanted. Default TLS fails (server omits the Let's Encrypt intermediate), so the pinned bundle `certs/le-intermediates.pem` is required. Terms of use were not found (`docs/findings/air4thai.md`). |
| (b) Station-hour data | **WORKAROUND** | The live feed is latest-only: date and time parameters are ignored (`docs/findings/air4thai.md`). Station id and per-station timestamp exist, so hourly collection works from the first scheduled run, but any hour missed before or between runs is unrecoverable. The README must say this. |
| (c) Province mapping | **GO** | 181-182 of 182 live stations carry a province in `areaEN`. Archive stations match live ids at 92.2% (2564, 71/77) and 93.75% (2567, 90/96), both above the 90% bar (`docs/findings/archive.md`, `scripts/archive_station_join.py`). Caveats: the 6 unmatched codes look retired, the province comes from the live feed only, and a code match does not prove the same location. |
| (d) Storage | **WORKAROUND** | Naive design (full payload, all hours kept) is 1.9 GB per year = 379% of the cap: FAIL. Trimmed raw payload, 60-day raw retention, narrow clean layer: 6 months = 178.0 MB (35.6%) PASS; 12 months = 264.3 MB (52.9%) FAIL; 12 months passes only with 30-day raw retention (227 MB, 45%). Supabase's own overhead is only partly included (empty-DB baseline measured locally). `docs/findings/storage.md`. |

## Decisions taken
- **Backfill window:** the PCD daily PM2.5 CSVs are nationwide (despite the "Bangkok Metropolitan Region" title), one file per year 2554-2567 (14 CSV resources listed). The spec's 1-2 year window is the plan. Hourly archive 2554-2564 was NOT FOUND as a downloadable file (leads: a disaster-agency hourly set and a NARIT hourly PM2.5 set, not downloaded). So the archive can feed daily station values only.
- **Retention (from gate d):** trimmed raw payload, delete raw after 60 days (30 days if the clean layer must be kept 12 months), keep the unique index on clean.
- **Province-mapping source:** live feed `areaEN` last segment, whitespace collapsed and case-folded (76 raw values, 75 case-folded). Stations with no match are excluded from the mart and counted in a reliability metric.
- **Sentinels seen so far:** none in the two daily archive files sampled (numeric only). The hourly feed's sentinel set is still to be learned in Part 2.
- **Terms of use:** Air4Thai terms not located: check with PCD before the README claims anything about reuse. data.go.th dataset licence label is "Open Data Common" (full text not retrieved).
- **Sources dropped:** none yet.

## Open items before Part 1 closes
1. Supabase: DONE. `select 1` works locally and from a GitHub runner via the Session pooler (IPv4): [run 51132029444](https://github.com/Piink7878/th-pm25-pipeline/actions/runs/51132029444); the log shows no host or URL. Empty-database size on Supabase is 11.1 MB (local baseline was ~8.1 MB), so the storage figures shift up by about 3 MB: verdicts unchanged.
2. Gate (a): one Bangkok-daytime runner run.
3. Refresh the pinned certificate bundle before the server's leaf certificate expires on 2026-12-29.
