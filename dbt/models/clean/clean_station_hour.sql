-- Typed, flagged station-hours (spec section 8), built on the hourly history values: pm25_raw here is a
-- true one-hour reading. Flags never delete rows; is_valid = no flag set.
-- Incremental: a run re-derives only hours >= W, where W = max(hour_utc) - reprocess_hours. It reads raw from
-- W - 24 h so a stuck run that straddles W is counted whole. Revisions older than the window are not
-- reflected (the sync re-fetches about 48 to 168 h). A backfill: dbt build --select clean_station_hour+
-- --vars '{reprocess_hours: 1200}' (at most retention minus 24 h). A full refresh is destructive.
{{ config(
    materialized='incremental',
    unique_key=['station_id', 'hour_utc'],
    incremental_strategy='delete+insert',
    full_refresh=false
) }}

with {% if is_incremental() %}window_bounds as (
    select coalesce((select max(hour_utc) from {{ this }}), '-infinity'::timestamptz)
        - interval '{{ var("reprocess_hours") }} hours' as w
),
{% endif %}parsed as (
    select
        s.station_id,
        s.hour_utc,
        s.date_bkk,
        s.pm25_raw,
        s.n_versions,
        case when s.pm25_raw ~ '^\s*-?\d+(\.\d+)?\s*$' then s.pm25_raw::numeric end as raw_num,
        coalesce(btrim(s.pm25_raw) in (select token from {{ ref('sentinel_values') }}), false) as is_token
    from {{ ref('stg_air4thai_history_hour') }} as s
    {% if is_incremental() %}
    where s.hour_utc >= (select w from window_bounds) - interval '24 hours'
    {% endif %}
),

flagged as (
    select
        p.*,
        coalesce(p.is_token or p.raw_num in (-1, 999), false) as flag_sentinel
    from parsed as p
),

valued as (
    select
        f.*,
        case when f.raw_num is not null and not f.flag_sentinel then f.raw_num end as pm25
    from flagged as f
),

-- stuck rule: 12 identical consecutive one-hour readings; only non-null, non-sentinel, in-range readings can form a run
eligible as (
    select station_id, hour_utc, pm25
    from valued
    where pm25 between 0 and 1000
),

steps as (
    select
        station_id,
        hour_utc,
        pm25,
        case
            when lag(hour_utc) over w = hour_utc - interval '1 hour'
                and lag(pm25) over w = pm25
            then 0 else 1
        end as is_start
    from eligible
    window w as (partition by station_id order by hour_utc)
),

runs as (
    select
        station_id,
        hour_utc,
        sum(is_start) over (partition by station_id order by hour_utc rows unbounded preceding) as run_id
    from steps
),

-- window-only: a run's length is a partition count, so no self-join (the join planned as a nested loop)
stuck_hours as (
    select station_id, hour_utc
    from (
        select station_id, hour_utc, count(*) over (partition by station_id, run_id) as run_len
        from runs
    ) as sized
    where run_len >= 12
),

with_flags as (
    select
        v.station_id,
        v.hour_utc,
        v.date_bkk,
        v.pm25_raw,
        v.pm25,
        v.n_versions,
        (v.raw_num is null or v.raw_num < 0) as flag_negative_or_null,
        v.flag_sentinel,
        coalesce(v.pm25 < 0 or v.pm25 > 1000, false) as flag_out_of_range,
        (st.hour_utc is not null) as flag_stuck
    from valued as v
    left join stuck_hours as st
        on st.station_id = v.station_id and st.hour_utc = v.hour_utc
)

select
    station_id,
    hour_utc,
    date_bkk,
    pm25_raw,
    pm25,
    n_versions,
    flag_negative_or_null,
    flag_sentinel,
    flag_out_of_range,
    flag_stuck,
    not (flag_negative_or_null or flag_sentinel or flag_out_of_range or flag_stuck) as is_valid
from with_flags
{% if is_incremental() %}
where hour_utc >= (select w from window_bounds)
{% endif %}
