{{ config(severity='error') }}

-- returns duplicate (station_id, hour_utc) keys; the generic unique test takes one column only
select station_id, hour_utc, count(*) as n
from {{ ref('clean_station_hour') }}
group by station_id, hour_utc
having count(*) > 1
