-- First BKK day present in clean_station_hour: the mart spine starts here. Read from clean (not raw),
-- so raw retention cannot shrink the spine. One row; null when clean is empty.
select min(date_bkk) as first_day
from {{ ref('clean_station_hour') }}
