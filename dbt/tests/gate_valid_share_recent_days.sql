{{ config(severity='error') }}

-- Gate: a recent BKK day with >= 100 station-hours must be at least half valid (feed outage detector).
select
    date_bkk,
    count(*) as station_hours,
    sum(is_valid::int) as valid_hours
from {{ ref('clean_station_hour') }}
where date_bkk > {{ bkk_today() }} - 3
group by date_bkk
having count(*) >= 100
    and sum(is_valid::int)::numeric / nullif(count(*), 0) < 0.5
