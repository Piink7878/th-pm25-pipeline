# History service findings

Part 4, Task 1. Probe of the Air4Thai history service. Counts and shapes only: no values, labels, station ids, hosts or data rows are recorded here. Script: `scripts/probe_history.py`; tests: `tests/test_probe_history.py`.

## Endpoint

- Path: `/forweb/getHistoryData.php` on the same host as the live feed (the URL is derived from `AIR4THAI_URL`, not written out here).
- Query: `stationID`, `param=PM25`, `type=hr`, `sdate` and `edate` as `YYYY-MM-DD`, `stime=00`, `etime=23`. Taken from the earlier investigation's working probe (`.superpowers/sdd/investigation-pm25-semantics.md`).
- Request headers: generic `User-Agent: th-pm25-pipeline (portfolio project)`, `timeout=20`, `verify=src.tls.ca_bundle()`.
- Response shape (from the earlier investigation; confirmed by run 2 below): `{result, error, stations: [{stationID, params, data: [{DATETIMEDATA, PM25}], summary}]}`.

## Run 1 (did not return data)

- 28 requests, 12.9 s, sequential, delay 0.5 s, against 171 non-mobile stations in the local `ref.station` (stations loaded with `python -m src.ingest.live --target local`: 181 rows, 171 non-mobile).
- Every response was not JSON (`body is not JSON`, 28 of 28). The probe sent `fromDate` and `toDate`, which are not the endpoint's parameter names. The error is therefore a bug in the probe, not a property of the service.
- The run produced no shape, row, depth or header data. `MAX_DAYS_PER_REQUEST` was not decided from it.
- Error type and content-type were not recorded for run 1 (the diagnostic was added after the run).

## Probe design (as run in run 2)

- (a) 20 stations, 2-day window ending yesterday: requests 20.
- (b) one station, 1, 7, 31 and 60 complete days ending yesterday: requests 4. Rows per day = rows / (24 x days); a value near 1.0 means no truncation.
- (c) same station, today only (`etime=23`): rows labelled after the current Bangkok hour, and how many of them have a null value. Requests 1.
- (d) same station with the opposite-case id, yesterday only: row count compared with (b). Requests 1.
- (f) same station, one day each at 2026-11-01, 2026-08-01, 2026-01-01: row present or not. Requests 3.
- Total 29 requests per run. The combined ceiling across run 1 and run 2 is 80, so run 2 may send at most 52 (`--max-requests 52`).

## Run 2 (approved follow-up, the only usable run)

- Command: `python -I scripts/probe_history.py --target local --max-requests 52 --delay 0.5`. 29 requests, 14.4 s of fetch time (the 0.5 s delays between requests are not included). Combined with run 1: 57 of 80.
- Responses: JSON. 28 of 29 parsed; 1 error (`application/json`, body under 1 KB, not parseable), see (d).
- Response shape: top-level keys `error`, `result`, `stations`. Each station has a `data` list of rows with keys `DATETIMEDATA`, `PM25`, plus a `summary` object that also has a `PM25` key (its value is a dict, not a reading). Labels are `YYYY-MM-DD HH:00:00`, hours 00 to 23.
- Counts below are corrected for a counting bug found in the run 2 output. The probe counted each station's `summary` object as a data row (20 in (a), 1 in each single-station response). Fixed in `summarize_response` (test `test_station_summary_object_is_not_a_data_row`). The figures here subtract those objects; the printed raw counts were 980, 25, 169, 745, 1441 and 25.
- (a) 20 stations, 2-day window: 20 of 20 stations have rows. 960 hourly rows (48 per station). PM25 value types: float 827, int 111, null 22. No strings. Labels: 960 of 960 match the strict format; hour-of-day range 0 to 23. Station id in the payload matches the request for every station.
- (b) one station, complete days: 1 day = 24 rows (1.000 per day), 7 days = 168 (1.000), 31 days = 744 (1.000), 60 days = 1440 (1.000). No truncation seen at 60 days.
- (c) today's request: 0 rows labelled later than the current Bangkok hour, 0 of them null. Caveat: the probe did not print the total hourly row count for today, so "no future labels" is not separated from "no rows for today". To be confirmed in a later check.
- (d) station id case: the original-case id returned 24 hourly rows for yesterday. The opposite-case id returned a small non-JSON body (application/json, under 1 KB). Station ids look case-sensitive. One station tested.
- (f) depth, one day each: 2026-11-01 = 24 rows (data present); 2026-08-01 = 0 hourly rows (only the summary object); 2026-01-01 = 0 hourly rows. Depth is at least 2026-11-01 for this station; no rows on 2026-08-01 (an outage of that one station on that day is not ruled out, so this is not a proven depth limit).
- Rate-limit related response headers: none (no header name contains rate, limit or retry).
- Run 1 (see above): 28 requests with wrong parameter names (`fromDate`/`toDate`), all non-JSON. This was a probe error, not a service behaviour.

## Decisions

measured 60; operational 7 (MAX_DAYS_PER_REQUEST)

Measured, not operational: 60 days returned complete for ONE station in ONE request; it says nothing about load or terms. Controller ruling for Task 3: the operational constant is `MAX_DAYS_PER_REQUEST = 7` (the plan default), so the auto sync window is 144 h and about 182 requests per run. The corrected row counts above were derived by subtraction; the fixed probe was not re-run against the service. The `result`/`error` values were not observed (open item).

  Measured: a single 60-day request for one station returned full hourly coverage (1440 of 1440 rows, no truncation). This is one station, one request, so it is not evidence about server load or terms. Task 3 reads this line; a lower cap (the plan's default 7) is also defensible and is Task 3's choice.

## Parser and store contract (Part 4, Task 2)

- `parse_history` reads only each station's `data` list; `summary` (whose `PM25` is a dict, not a reading) is ignored.
- Stored payload is `{"pm25": <value as received>}`. Run 2 types: float, int and null only (no strings), so null stays null and numbers are stored as received.
- Rejected reasons: `bad_timestamp`, `station_mismatch` (counts every data row of the whole response, none stored), `future_hour` (more than 1 h ahead of now), `duplicate_in_response` (last wins).
- Raw rule matches live: first payload wins in `raw.air4thai_history_hour`; a different later payload goes to `raw.air4thai_history_revision`.

## Open items (carried, not closed by this probe)

- History service terms of use and rate limits: unknown. PCD was asked only informally. The User-Agent is generic; requests are sequential, delayed and capped.
- Air4Thai terms of use: unknown. This blocks Part 5 serving.
- Leaf certificate expires 2026-12-29 07:32 UTC. Polls must fail cleanly; verification stays on.
- Dispatch token expires 2027-03-23.
- Pinned intermediates expire 2027-03-12.
- Archive daily mean against the 00..23 label window: unverified.

## Sync run, local target (Part 4, Task 3)

- Command: `python -m src.ingest.history --target local --hours 72` (the one approved real run; default cap 250, delay 0.5 s, sequential).
- Result: `ok`, 171 requests (171 non-mobile stations), 0 failed, 0 conflicting, 0 rejected, cap not hit.
- Rows: 16,416 inserted into `raw.air4thai_history_hour`, 0 existing, 0 revisions. Elapsed 200 s (`ops.history_sync_log`, sync_id 1, status `ok`, mode `window`, trigger empty: local run).
- Local raw counts after the run: history hour 16,416; history revision 0.

## PM2.5 semantics (Part 4, Task 4)

- The live feed's PM2.5 value is a 24 h rolling mean, not an hourly reading (PCD announcement 2566, item 4, ข้อ 4).
- Investigation counts (from scratch scripts outside the repo, 25 stations, 175 live station-hours since 2026-12-22, history 2026-12-20..23): the mean of history hours T-23..T (at least 18 present, rounded to 0.1) agrees with the live value within 0.5 in 174 of 175; the one-hour value at T in 3 of 175; the mean of T-24..T-1 in 105 of 175.
- The reproducible re-run is `recon_live_vs_history` (dbt, warn only; `recon_agreement_rate` warns below 90% with at least 100 comparable rows).

## Hourly clean layer and reconciliation, local DB (Part 4, Task 4)

Local DB after `dbt build` on history raw (171 stations, BKK 2026-12-20 to 2026-12-23, 16,416 history hourly rows):

- `clean_station_hour`: 16,416 rows, 15,646 valid. Flags: `flag_negative_or_null` 770 (all null history values; no negatives), `flag_sentinel` 0, `flag_out_of_range` 0, `flag_stuck` 0.
- `recon_live_vs_history`: 167 comparable live station-hours (of 181 live stations, 167 with a complete 18+ hour history window), `agrees` 167, share 1.0000 (100%). The warn threshold (below 90%) is not reached.
- Build: `Done. PASS=73 WARN=0 ERROR=0 SKIP=0` (`dbt build --no-partial-parse`, 73 nodes: 2 seeds, models, 42 unit tests, data and singular tests).
