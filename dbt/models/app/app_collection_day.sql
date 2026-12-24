-- Public app: one row per BKK day of the raw-retention window (last 60 days), counts only.
-- The spine and poll counts come from mart_source_coverage_day. Revisions are counted by ingested_at day (as in sql/queries).
with window_days as (
    select {{ bkk_today() }} - 59 as first_day
),

syncs as (
    select
        (started_at at time zone 'Asia/Bangkok')::date as date_bkk,
        count(*) filter (where status in ('ok', 'partial'))::int as history_syncs_ok,
        count(*) filter (where status = 'failed')::int as history_syncs_failed
    from {{ source('ops', 'history_sync_log') }}
    where (started_at at time zone 'Asia/Bangkok')::date >= (select first_day from window_days)
    group by 1
),

history_revs as (
    select (ingested_at at time zone 'Asia/Bangkok')::date as date_bkk, count(*)::int as history_revisions
    from {{ source('raw', 'air4thai_history_revision') }}
    where (ingested_at at time zone 'Asia/Bangkok')::date >= (select first_day from window_days)
    group by 1
),

live_revs as (
    select (ingested_at at time zone 'Asia/Bangkok')::date as date_bkk, count(*)::int as live_revisions
    from {{ source('raw', 'air4thai_revision') }}
    where (ingested_at at time zone 'Asia/Bangkok')::date >= (select first_day from window_days)
    group by 1
),

reporting as (
    select date_bkk, count(distinct lower(station_id))::int as stations_reporting
    from {{ ref('clean_station_hour') }}
    where is_valid and date_bkk >= (select first_day from window_days)
    group by 1
)

select
    c.date_bkk,
    c.ok_polls,
    c.expected_polls,
    coalesce(s.history_syncs_ok, 0) as history_syncs_ok,
    coalesce(s.history_syncs_failed, 0) as history_syncs_failed,
    coalesce(h.history_revisions, 0) as history_revisions,
    coalesce(l.live_revisions, 0) as live_revisions,
    coalesce(r.stations_reporting, 0) as stations_reporting
from {{ ref('mart_source_coverage_day') }} as c
left join syncs as s on s.date_bkk = c.date_bkk
left join history_revs as h on h.date_bkk = c.date_bkk
left join live_revs as l on l.date_bkk = c.date_bkk
left join reporting as r on r.date_bkk = c.date_bkk
where c.date_bkk >= (select first_day from window_days)
