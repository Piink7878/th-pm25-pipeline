-- latest ingested_at wins per station-hour across the first payload (raw) and later payloads (revision)
with unioned as (
    select station_id, hour_utc, payload, ingested_at, poll_id
    from {{ source('raw', 'air4thai_station_hour') }}
    union all
    select station_id, hour_utc, payload, ingested_at, poll_id
    from {{ source('raw', 'air4thai_revision') }}
),

ranked as (
    select
        station_id,
        hour_utc,
        payload,
        ingested_at,
        row_number() over (
            partition by station_id, hour_utc
            order by ingested_at desc, poll_id desc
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
