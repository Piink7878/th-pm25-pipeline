-- Hourly values from the Air4Thai history service: one row per station-hour, latest version wins.
-- Station ids are lower-cased here, once. Raw history stores lower-case ids (parse_history); the rule
-- for every join between history-derived and live-derived data (and dim_station) is lower(station_id)
-- on both sides. pm25_raw is the value as received (text, as in the live staging): an hourly reading.
with unioned as (
    select lower(station_id) as station_id, hour_utc, payload, ingested_at, sync_id
    from {{ source('raw', 'air4thai_history_hour') }}
    union all
    select lower(station_id) as station_id, hour_utc, payload, ingested_at, sync_id
    from {{ source('raw', 'air4thai_history_revision') }}
),

ranked as (
    select
        station_id,
        hour_utc,
        payload,
        ingested_at,
        row_number() over (
            partition by station_id, hour_utc
            order by ingested_at desc, sync_id desc
        ) as rn,
        count(*) over (partition by station_id, hour_utc) as n_versions
    from unioned
)

select
    station_id,
    hour_utc,
    (hour_utc at time zone 'Asia/Bangkok')::date as date_bkk,
    payload ->> 'pm25' as pm25_raw,
    ingested_at,
    n_versions::int as n_versions
from ranked
where rn = 1
