# History service findings

Part 4, Task 1. Probe of the Air4Thai history service. Counts and shapes only: no values, labels, station ids, hosts or data rows are recorded here. Script: `scripts/probe_history.py`; tests: `tests/test_probe_history.py`.

## Endpoint

- Path: `/forweb/getHistoryData.php` on the same host as the live feed (the URL is derived from `AIR4THAI_URL`, not written out here).
- Query: `stationID`, `param=PM25`, `type=hr`, `sdate` and `edate` as `YYYY-MM-DD`, `stime=00`, `etime=23`. Taken from the earlier investigation's working probe (`.superpowers/sdd/investigation-pm25-semantics.md`).
- Request headers: generic `User-Agent: th-pm25-pipeline (portfolio project)`, `timeout=20`, `verify=src.tls.ca_bundle()`.
- Response shape (from the earlier investigation, not yet re-confirmed by this probe): `{result, error, stations: [{stationID, params, data: [{DATETIMEDATA, PM25}], summary}]}`.

## Run 1 (did not return data)

- 28 requests, 12.9 s, sequential, delay 0.5 s, against 171 non-mobile stations in the local `ref.station` (stations loaded with `python -m src.ingest.live --target local`: 181 rows, 171 non-mobile).
- Every response was not JSON (`body is not JSON`, 28 of 28). The probe sent `fromDate` and `toDate`, which are not the endpoint's parameter names. The error is therefore a bug in the probe, not a property of the service.
- The run produced no shape, row, depth or header data. `MAX_DAYS_PER_REQUEST` was not decided from it.
- Error type and content-type were not recorded for run 1 (the diagnostic was added after the run).

## Probe design after the fix (run 2 pending approval)

- (a) 20 stations, 2-day window ending yesterday: requests 20.
- (b) one station, 1, 7, 31 and 60 complete days ending yesterday: requests 4. Rows per day = rows / (24 x days); a value near 1.0 means no truncation.
- (c) same station, today only (`etime=23`): rows labelled after the current Bangkok hour, and how many of them have a null value. Requests 1.
- (d) same station with the opposite-case id, yesterday only: row count compared with (b). Requests 1.
- (f) same station, one day each at 2026-11-01, 2026-08-01, 2026-01-01: row present or not. Requests 3.
- Total 29 requests per run. The combined ceiling across run 1 and run 2 is 80, so run 2 may send at most 52 (`--max-requests 52`).

## Results (run 2)

PENDING. Not yet run. Requires controller approval.

## Decisions

- `MAX_DAYS_PER_REQUEST = 7`

  Provisional: this is the default used because the probe has not decided the limit yet. Task 3 reads this line. Revisit after run 2 using the (b) rows-per-day figures.

## Open items (carried, not closed by this probe)

- History service terms of use and rate limits: unknown. PCD was asked only informally. The User-Agent is generic; requests are sequential, delayed and capped.
- Air4Thai terms of use: unknown. This blocks Part 5 serving.
- Leaf certificate expires 2026-12-29 07:32 UTC. Polls must fail cleanly; verification stays on.
- Dispatch token expires 2027-03-23.
- Pinned intermediates expire 2027-03-12.
- Archive daily mean against the 00..23 label window: unverified.
