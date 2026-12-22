{{ config(severity='error') }}

-- Gate: no station-hour may lie more than an hour in the future (clock or parse fault).
select station_id, hour_utc
from {{ ref('clean_station_hour') }}
where hour_utc > now() + interval '1 hour'
