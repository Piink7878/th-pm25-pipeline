-- Public app: province-day values from the whole mart (no station ids). Status and day_closed pass through unchanged.
select
    province,
    date_bkk,
    source,
    pm25_mean,
    status,
    hours_behind,
    stations_used,
    day_closed,
    built_at
from {{ ref('mart_province_day') }}
