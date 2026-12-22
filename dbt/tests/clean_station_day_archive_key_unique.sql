{{ config(severity='error') }}

-- returns duplicate (station_id, date_bkk) keys
select station_id, date_bkk, count(*) as n
from {{ ref('clean_station_day_archive') }}
group by station_id, date_bkk
having count(*) > 1
