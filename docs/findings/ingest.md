# Live ingest findings

Measured up to 2026-12-22 21:22 UTC (live). Archive loads ran against Supabase at about 2026-12-22 20:00 UTC (controller). All timestamps are UTC; archive year ranges are Bangkok calendar days (`date_bkk`). Aggregates only. The SQL is in "Queries" below; the database summary is `python scripts/db_summary.py --target supabase`.

## Collection start

- Collection start: run 51154244678, started 2026-12-22 19:52:42 UTC (poll_id 1, manual `workflow_dispatch`).
- First scheduled run (superseded, Part 4): GitHub's own `schedule` trigger fired for only 2 of 23 slots on 2026-12-23 (00:20 and 06:28 UTC, at least 14 minutes late), so it is now only a backstop. The collector is triggered by Supabase pg_cron dispatch (`7,37 * * * *`) since 2026-12-23 13:37 UTC: 38 of 38 slots succeeded up to 2026-12-24 08:07 UTC, each run created about 1 s after the slot (see `docs/findings/scheduling.md`).
- Observed trigger delay: GitHub `schedule` at least 14 minutes late, pg_cron dispatch about 1 s (`docs/findings/scheduling.md`).

## Runs

Live polls (`ops.poll_log` on Supabase, one row per Actions run):

| run id | trigger | poll_id | status | rows_inserted | rows_existing | rows_conflicting | rows_rejected | started_at (UTC) | scheduled delay |
|---|---|---|---|---|---|---|---|---|---|
| 51154244678 | workflow_dispatch | 1 | ok | 181 | 0 | 0 | 0 | 2026-12-22 19:52:42 | n/a (manual) |
| 51170010395 | workflow_dispatch | 2 | ok | 160 | 21 | 0 | 0 | 2026-12-22 21:07:23 | n/a (manual) |

Scheduled runs: observed, see `docs/findings/scheduling.md` (GitHub `schedule` 2 of 23 slots; pg_cron dispatch 38 of 38). The Part 2 exit check asked for 4 scheduled polls: met by the pg_cron dispatches.

Archive loads: Supabase only, run outside Actions (no Actions run ID). Controller run at about 2026-12-22 20:00 UTC with `python scripts/backfill_archive.py --years 2566 2567 --target supabase`. Run 2 was immediately after run 1. No local archive counts are kept in this doc.

| file | CE year | covers | run 1 (Supabase) | run 2 (Supabase, re-run) |
|---|---|---|---|---|
| 2566.csv | 2023 | 2023-01-01 to 2023-06-30 | days=15272 stations=87 inserted=15272 updated=0 unchanged=0 | inserted=0 updated=0 unchanged=15272 |
| 2567.csv | 2024 | 2024-01-01 to 2024-12-31 | days=34420 stations=96 inserted=34420 updated=0 unchanged=0 | inserted=0 updated=0 unchanged=34420 |

## Step 1 measurements

| measure | value | source |
|---|---|---|
| raw.air4thai_station_hour rows | 341 | db_summary |
| distinct stations in raw.air4thai_station_hour | 181 | db_summary |
| ref.station rows | 181 | db_summary |
| raw.archive_station_day rows | 49692 (2566: 15272, 2567: 34420) | db_summary, query Q2 |
| raw.air4thai_revision rows | 0 | db_summary |
| hour_utc min / max | 2026-11-11 07:00 / 2026-12-22 21:00 UTC | db_summary |
| database size | 17159859 B = 3.43% of 500,000,000 B cap | db_summary, query Q2 |
| growth above empty baseline (11.1 MB, decisions.md) | about 6.1 MB | arithmetic |
| bytes per row, raw.air4thai_station_hour (incl. indexes) | 408.4 B (139264 / 341) | query Q2 |
| bytes per row, raw.archive_station_day (incl. indexes) | 112.6 B (5595136 / 49692) | query Q2 |
| JSON text per live payload, average | 107.5 B (length of payload::text) | query Q3 |

Mismatch check against the 282.8 B estimate in `docs/findings/storage.md` (threshold 25%):

- Live raw table: not comparable yet. 341 rows fill 8 heap pages (65536 B heap), so page granularity dominates. Recheck when the table has tens of thousands of rows. Payload JSON 107.5 B is 15% below the 126.8 B estimate (inside 25%).
- Archive table: 112.6 B per row vs 77.2 B for the `arch_sd` estimate: +46%, over the 25% threshold. Explained by shape, not by storage: the loaded table has three columns the estimate did not include. Average stored sizes (query Q6): `source` 18 B, `source_file` 9 B, `loaded_at` 8 B, about 35 B together, which matches the 35.4 B gap. The storage model is not wrong for the shape it measured.

Payload shape (query Q3): every live row has the same six keys (`station_id`, `time`, `aqi`, `pm25`, `date`, `color_id`). The plan's feed field `AQILast.PM25.value` is stored as payload key `pm25`, read as `payload->>'pm25'`. The plan is correct; only the stored key differs. Part 3 must read `payload->>'pm25'`.

Sentinels so far (query Q3, 341 rows): `pm25` is `-1` in 6 rows and numeric in 335 rows. No null, empty or non-numeric strings yet. `aqi` is `-1` in 6 rows. Numeric readings (excluding -1): min 8.8, median 24.0, mean 24.38, max 58.9. The parser stores a missing `pm25`, `aqi` or `color_id` as JSON null; none seen so far. `->>` returns SQL NULL for JSON null, so Part 3 flags these rows `negative_or_null`, together with `-1`.

Hour semantics: 11 distinct `hour_utc` values across 341 rows, and the oldest is 2026-11-11. The feed's per-station timestamp can be days old, so `hour_utc` is the station's reported hour, not the poll time.

### Hourly vs 24-hour rolling (query Q4)

Method: for each station, consecutive valid readings (numeric, not `-1`) ordered by `hour_utc`. Compared the value with the previous one.

| comparison | pairs | identical values | median abs change | correlation |
|---|---|---|---|---|
| exactly 1 hour apart | 39 | 3 (7.7%) | 0.5 | 0.996 |
| any gap | 157 | 8 (5.1%) | 0.5 | 0.993 |

Answer: **inconclusive, recheck after 24 hours of data.** The sample is 181 stations over 2 polls, with only 39 one-hour pairs. A 24-hour rolling mean also changes slowly from hour to hour, so these numbers do not separate the two cases. Part 3's stuck rule and station-day means assume hourly readings; that assumption is unverified until the recheck. The web label check was NOT done.

Gate for Part 3: superseded (Part 4). Verdict: the live `value` is a 24-hour rolling mean; see `docs/decisions.md`, 'Hourly vs 24-hour rolling (verdict)'. The answer and the gate above are kept as history of the investigation.

## Step 2 exit check: re-run changes nothing

- Local (port 5433): stub tests (md5 over the table before and after) are `tests/test_ingest_live.py::test_second_identical_run_inserts_nothing` and `tests/test_archive_load.py` (lines 30-33).
- Test note (final review runs, local port 5433): at 27ba7b2 the full suite was 116 passed (92 unit + 24 integration); at 7234492 it is 118 passed (93 unit + 25 integration).
- Supabase: archive run 2 (re-run) reports `unchanged` 15272 (2566) and 34420 (2567), table above. Query Q5: 49692 rows, 0 duplicate `(station_id, date_bkk)`.
- Live back-to-back polls: run 51154244678 inserted 181 (all at 19:00 UTC except 21 older hours); run 51170010395 inserted 160, existing 21, conflicting 0. Query Q6 shows the 160 inserted rows are all newer than the same station's poll-1 hour (0 of 160 joined stations went backwards), and they sit at 20:00 (39) and 21:00 (121). The 21 existing are the 21 stations whose poll-1 hour was older than 19:00 (11 at 16:00, 4 at 10:00, 6 singles). This matches the counts; it is inferred, because existing rows are not logged per row.
- The 21 existing are 12% of the stations, not a high share. The brief's "rows_existing high" expectation applies to 30-minute back-to-back polls, which need the scheduled runs (resolved in Part 4: pg_cron dispatch, see scheduling.md). The two manual runs were 75 minutes apart, so most stations had advanced.
- Verdict: the archive path shows the re-run change-nothing result on Supabase. The live path shows it only through the stub test and one re-poll with 21 existing and 0 conflicting. The scheduled-run evidence for the live exit check came in Part 4 (see scheduling.md).

## Open items

- Scheduled-run evidence: resolved in Part 4 (pg_cron dispatch, 38 of 38 slots; run IDs and delays in `docs/findings/scheduling.md`).
- PENDING: certificate outcome. The leaf expires 2026-12-29 07:32 UTC, which has not passed. Record the poll outcome after that time (see Known limits).

## Queries

Command: `set -a; . ./.env; set +a; .venv/Scripts/python.exe scripts/db_summary.py --target supabase`. The `.env` file is loaded without printing it.

The extra queries ran through `src.target.connect_target("supabase")` from scratch scripts that are not committed. The SQL below is verbatim.

Q1 (payload shape, run as `select distinct k from raw.air4thai_station_hour, jsonb_object_keys(payload) k` and guarded variants):

```sql
select distinct k from raw.air4thai_station_hour, jsonb_object_keys(payload) k;
select jsonb_typeof(payload->'pm25') t, count(*) from raw.air4thai_station_hour group by 1;
select count(*) filter (where payload ? 'AQILast'), count(*) from raw.air4thai_station_hour;
```

Q2 (sizes and counts):

```sql
select pg_total_relation_size('raw.air4thai_station_hour') total_tbl, pg_relation_size('raw.air4thai_station_hour') heap, pg_indexes_size('raw.air4thai_station_hour') idx, (select avg(pg_column_size(payload)) from raw.air4thai_station_hour) avg_payload_bytes, (select count(*) from raw.air4thai_station_hour) n;
select pg_database_size(current_database()), round(100.0*pg_database_size(current_database())/500000000.0, 2);
select pg_total_relation_size('raw.archive_station_day'), (select count(*) from raw.archive_station_day), (select count(distinct station_id) from raw.archive_station_day);
select source_file, count(*), min(date_bkk), max(date_bkk), count(distinct station_id) from raw.archive_station_day group by 1 order by 1;
```

Q3 (value classes and JSON length):

```sql
select case when payload->>'pm25' is null then 'null'
   when payload->>'pm25' = '-1' then 'minus1'
   when payload->>'pm25' ~ '^-?[0-9]+(\.[0-9]+)?$' then 'numeric'
   when payload->>'pm25' = '' then 'empty' else 'other' end c, count(*) from raw.air4thai_station_hour group by 1 order by 1;
select count(*), round(avg(v)::numeric,2), min(v), max(v), percentile_cont(0.5) within group (order by v) from (select (payload->>'pm25')::numeric v from raw.air4thai_station_hour where payload->>'pm25' ~ '^-?[0-9]+(\.[0-9]+)?$' and payload->>'pm25' <> '-1') t;
select count(*) filter (where payload->>'aqi' ~ '^-?[0-9]+$'), count(*) filter (where payload->>'aqi' = '-1'), count(*) from raw.air4thai_station_hour;
select round(avg(length(payload::text)),1), count(*) from raw.air4thai_station_hour;
```

Q4 (consecutive hours, hourly vs 24-hour rolling):

```sql
-- exact 1-hour gaps
with v as (select station_id, hour_utc, (payload->>'pm25')::numeric val from raw.air4thai_station_hour where payload->>'pm25' ~ '^-?[0-9]+(\.[0-9]+)?$' and payload->>'pm25' <> '-1'),
p as (select station_id, hour_utc, val, lag(hour_utc) over w ph, lag(val) over w pv from v window w as (partition by station_id order by hour_utc)),
c as (select *, abs(val-pv) d from p where ph is not null and hour_utc - ph = interval '1 hour')
select count(*), count(*) filter (where val=pv), round(100.0*count(*) filter (where val=pv)/count(*),1), percentile_cont(0.5) within group (order by d), corr(val,pv) from c;

-- any gap
with v as (select station_id, hour_utc, (payload->>'pm25')::numeric val from raw.air4thai_station_hour where payload->>'pm25' ~ '^-?[0-9]+(\.[0-9]+)?$' and payload->>'pm25' <> '-1'),
p as (select val, lag(val) over w pv from v window w as (partition by station_id order by hour_utc))
select count(*), count(*) filter (where val=pv), percentile_cont(0.5) within group (order by abs(val-pv)), corr(val,pv) from p where pv is not null;
```

Q5 (archive integrity): `select count(*) - count(distinct (station_id, date_bkk)) from raw.archive_station_day;` returned 0.

Q6 (live poll split and archive column sizes):

```sql
-- poll 2 hours vs the same station's poll 1 hour (0 = no inserted hour is older)
select count(*) filter (where p2.hour_utc <= p1.hour_utc), count(*) from raw.air4thai_station_hour p2 join raw.air4thai_station_hour p1 using (station_id) where p2.poll_id = 2 and p1.poll_id = 1;
select hour_utc, count(*) from raw.air4thai_station_hour where poll_id = 2 group by 1 order by 1;
select hour_utc, count(*) from raw.air4thai_station_hour where poll_id = 1 group by 1 order by 2 desc limit 3;
-- average stored size per archive column, and per whole row
select round(avg(pg_column_size(station_id)),1), round(avg(pg_column_size(date_bkk)),1), round(avg(pg_column_size(pm25)),1), round(avg(pg_column_size(source)),1), round(avg(pg_column_size(source_file)),1), round(avg(pg_column_size(loaded_at)),1), round(avg(pg_column_size(t.*)),1) from raw.archive_station_day t;
```

Results of Q6: 0 of 160 joined stations have a poll-2 hour at or before the poll-1 hour; poll 2 inserted 39 rows at 20:00 and 121 at 21:00; poll 1 has 160 rows at 19:00, 11 at 16:00, 4 at 10:00 and 6 others. Archive averages: station_id 4.1 B, date 4.0 B, pm25 4.0 B, source 18.0 B, source_file 9.0 B, loaded_at 8.0 B, whole row 72.9 B.

## Known limits

- If `connect()` itself fails there is no `ops.poll_log` row; the failed Actions run is the record.
- A job killed by the timeout leaves a `running` row. Part 4 treats `running` rows older than 10 minutes as failed.
- If the failure write itself cannot run, the original error is still raised (its type is printed) and the row stays `running`.
- `rows_conflicting` repeats on every poll while the feed keeps returning the same revised payload. Revision counts come from `raw.air4thai_revision`.
- Identity: `stations_in_payload = inserted + existing + conflicting + rejected + duplicates` (`rows_*` columns; `duplicates` is the in-payload repeat count, not logged).
- The feed is latest-only, so a missed run is unrecoverable.
- GitHub scheduled workflows can be delayed. They are disabled after 60 days without repo activity and must be re-enabled manually.
- Air4Thai server certificate leaf expires 2026-12-29 07:32 UTC. Polls are expected to fail cleanly (not yet observed) while it is invalid; verification is never disabled. The pinned intermediates bundle needs refreshing before 2027-03-12. User-approved rule: check daily; if the certificate lapses, polls fail cleanly, the gap is reported, verification is never disabled, and the bundle is refreshed if the chain changes. If the certificate lapses, about 48 failure emails per day are expected.
- `ops.poll_log.error_type` holds fixed type names only: the exception class, or `ProbeError:<CauseTypeName>` when a ProbeError has a cause (for example `ProbeError:SSLError`). Exception messages are never stored, because they can contain the host or DSN.
