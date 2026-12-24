{{ config(materialized='view') }}
-- Reconciliation, warn only (not a gate): each live 24 h rolling value against the mean of the
-- station's valid history hours T-23..T (inclusive). Station ids are compared lower-cased on both
-- sides, the same rule as stg_air4thai_history_hour; the output id is lower-cased.
-- Reproducible re-run of the 174/175 investigation count (docs/findings/history.md).
with live_parsed as (
    select
        lower(station_id) as station_id,
        hour_utc,
        pm25_24h_rolling_raw as raw_text,
        case when pm25_24h_rolling_raw ~ '^\s*\d+(\.\d+)?\s*$' then pm25_24h_rolling_raw::numeric end as live_num
    from {{ ref('stg_air4thai_station_hour') }}
),

live as (
    select lp.station_id, lp.hour_utc, lp.live_num as live_rolling
    from live_parsed as lp
    where lp.live_num is not null
        and lp.live_num <> 999
        and not exists (
            select 1 from {{ ref('sentinel_values') }} as sv
            where sv.token = btrim(lp.raw_text)
        )
),

windowed as (
    select
        l.station_id,
        l.hour_utc,
        l.live_rolling,
        round(avg(c.pm25), 1) as hist_mean_24h,
        count(*)::int as n_hist_hours
    from live as l
    join {{ ref('clean_station_hour') }} as c
        on lower(c.station_id) = lower(l.station_id)
        and c.is_valid
        and c.hour_utc between l.hour_utc - interval '23 hours' and l.hour_utc
    group by l.station_id, l.hour_utc, l.live_rolling
)

select
    station_id,
    hour_utc,
    live_rolling,
    hist_mean_24h,
    n_hist_hours,
    abs(live_rolling - hist_mean_24h) as abs_diff,
    abs(live_rolling - hist_mean_24h) <= {{ var('recon_tolerance', 0.5) }} as agrees
from windowed
where n_hist_hours >= {{ var('recon_min_hours', 18) }}
