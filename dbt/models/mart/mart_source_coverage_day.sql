-- Source coverage per BKK day (Part 4): each non-MOBILE station-hour is in the live feed, the history
-- service, both, or only one of them. MOBILE stations are never requested from history, so they are excluded.
-- Station ids are compared lower-cased on both sides (history ids are stored lower-case).
-- Bounded by raw retention: a day whose raw rows were deleted shows 0 station-hours, not an outage.
-- live_only = hours with no hourly source; history_only = hours the collector missed and history recovered.
with station_hours as (
    select lower(l.station_id) as station_id, l.hour_utc, l.date_bkk, true as in_live, false as in_history
    from {{ ref('stg_air4thai_station_hour') }} as l
    join {{ ref('dim_station') }} as d
        on lower(d.station_id) = lower(l.station_id) and not d.is_mobile
    union all
    select lower(h.station_id), h.hour_utc, h.date_bkk, false, true
    from {{ ref('stg_air4thai_history_hour') }} as h
    join {{ ref('dim_station') }} as d
        on lower(d.station_id) = lower(h.station_id) and not d.is_mobile
),

keys as (
    select
        station_id,
        hour_utc,
        date_bkk,
        bool_or(in_live) as in_live,
        bool_or(in_history) as in_history
    from station_hours
    group by station_id, hour_utc, date_bkk
),

per_day as (
    select
        date_bkk,
        count(*) filter (where in_live)::int as live_station_hours,
        count(*) filter (where in_history)::int as history_station_hours,
        count(*) filter (where in_live and in_history)::int as both_station_hours,
        count(*) filter (where in_history and not in_live)::int as history_only_station_hours,
        count(*) filter (where in_live and not in_history)::int as live_only_station_hours
    from keys
    group by date_bkk
),

-- a poll belongs to the BKK day of its start time
polls as (
    select (started_at at time zone 'Asia/Bangkok')::date as date_bkk, count(*)::int as ok_polls
    from {{ source('ops', 'poll_log') }}
    where status = 'ok'
    group by 1
),

spine as (
    select g.d::date as date_bkk
    from {{ ref('collection_start') }} as f
    cross join generate_series(f.first_day::timestamp, {{ bkk_today() }}::timestamp, interval '1 day') as g(d)
)

select
    s.date_bkk,
    coalesce(p.live_station_hours, 0) as live_station_hours,
    coalesce(p.history_station_hours, 0) as history_station_hours,
    coalesce(p.both_station_hours, 0) as both_station_hours,
    coalesce(p.history_only_station_hours, 0) as history_only_station_hours,
    coalesce(p.live_only_station_hours, 0) as live_only_station_hours,
    coalesce(po.ok_polls, 0) as ok_polls,
    48 as expected_polls
from spine as s
left join per_day as p on p.date_bkk = s.date_bkk
left join polls as po on po.date_bkk = s.date_bkk
