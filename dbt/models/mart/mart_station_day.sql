-- Station-days with at least 12 valid hours (spec section 8). Province values are means of these.
select
    station_id,
    date_bkk,
    count(*)::int as valid_hours,
    avg(pm25) as pm25_mean
from {{ ref('clean_station_hour') }}
where is_valid
group by station_id, date_bkk
having count(*) >= 12
