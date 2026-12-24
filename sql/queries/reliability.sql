-- Evidence queries for the Part 4 schedule. Aggregates only; run with scripts/run_dbt.py or psql.
-- Each block starts with a "-- name:" line. Blocks marked "-- supabase only" or "-- needs dbt"
-- are skipped by tests/test_reliability_queries.py on the empty local database.

-- name: slot_hit_rate_by_day
-- a 30-minute slot is hit when at least one ok poll starts in it (BKK time); expected 48 per day
select day_bkk, count(distinct slot_bkk) as slots_hit, 48 as slots_expected
from (
    select (started_at at time zone 'Asia/Bangkok')::date as day_bkk,
           date_trunc('hour', started_at at time zone 'Asia/Bangkok')
             + make_interval(mins => (30 * floor(extract(minute from started_at at time zone 'Asia/Bangkok') / 30))::int) as slot_bkk
    from ops.poll_log
    where status = 'ok'
) s
group by day_bkk
order by day_bkk;

-- name: polls_by_trigger_by_day
-- trigger NULL = polls logged before the trigger column existed, or manual runs
select (started_at at time zone 'Asia/Bangkok')::date as day_bkk, trigger, count(*) as polls
from ops.poll_log
group by 1, 2
order by 1, 2;

-- name: failed_and_stale_polls
-- failed live polls, live polls still running after 10 minutes, history syncs still running after 30 minutes
select 'poll_log' as source, 'failed' as state, count(*) as n
from ops.poll_log
where status = 'failed'
union all
select 'poll_log', 'running_stale', count(*)
from ops.poll_log
where status = 'running' and started_at < now() - interval '10 minutes'
union all
select 'history_sync_log', 'running_stale', count(*)
from ops.history_sync_log
where status = 'running' and started_at < now() - interval '30 minutes';

-- name: history_syncs_by_day
select (started_at at time zone 'Asia/Bangkok')::date as day_bkk,
       status,
       count(*) as syncs,
       count(*) filter (where hit_request_cap) as capped,
       sum(requests_made) as requests_made,
       sum(requests_failed) as requests_failed,
       sum(rows_inserted) as rows_inserted,
       sum(rows_conflicting) as rows_conflicting
from ops.history_sync_log
group by 1, 2
order by 1, 2;

-- name: history_revisions_by_day
-- late_beyond_window: a revision stored more than 96 hours after its hour (outside the sync window)
select (ingested_at at time zone 'Asia/Bangkok')::date as day_bkk,
       count(*) as revisions,
       count(*) filter (where ingested_at - hour_utc > interval '96 hours') as late_beyond_window
from raw.air4thai_history_revision
group by 1
order by 1;

-- name: live_revisions_by_day
select (ingested_at at time zone 'Asia/Bangkok')::date as day_bkk, count(*) as revisions
from raw.air4thai_revision
group by 1
order by 1;

-- name: source_coverage
-- needs dbt: reads mart.mart_source_coverage_day (run the dbt build first)
select * from mart.mart_source_coverage_day order by date_bkk;

-- name: dbt_runs_by_day
select (recorded_at at time zone 'Asia/Bangkok')::date as day_bkk,
       status,
       freshness_status,
       seeded_fault,
       count(*) as runs
from ops.dbt_run
group by 1, 2, 3, 4
order by 1, 2, 3, 4;

-- name: cron_runs_by_day
-- supabase only: reads cron.job_run_details (pg_cron, last 7 days). seconds_after_minute is the
-- seconds past the minute of start_time. It equals the lateness only for jobs whose cron minute
-- is the start minute (docs/findings/scheduling.md). It wraps after 60 s: a 75 s delay reads as 15.
select jobid,
       (start_time at time zone 'Asia/Bangkok')::date as day_bkk,
       status,
       count(*) as runs,
       round(avg(extract(epoch from (start_time - date_trunc('minute', start_time))))::numeric, 1) as avg_seconds_after_minute,
       round(max(extract(epoch from (start_time - date_trunc('minute', start_time))))::numeric, 1) as max_seconds_after_minute
from cron.job_run_details
where start_time > now() - interval '7 days'
group by 1, 2, 3
order by 1, 2, 3;

-- name: http_status_recent
-- supabase only: pg_net response status codes of the last ~6 hours (status_code only; a 401 means a
-- rejected dispatch credential, while cron.job_run_details still shows the job as succeeded)
select status_code, count(*) as responses
from net._http_response
group by 1
order by 1;

-- name: recon_agreement_by_hour
-- needs dbt: reads clean.recon_live_vs_history (a view). Share of comparable live hours within the
-- tolerance, by UTC hour of the live value. Reproduces the hour-of-day dip reported in docs/findings/scheduling.md.
select extract(hour from hour_utc at time zone 'UTC')::int as hour_utc_hour,
       count(*) as pairs,
       round(avg(agrees::int)::numeric, 3) as agree_share
from clean.recon_live_vs_history
group by 1
order by 1;
