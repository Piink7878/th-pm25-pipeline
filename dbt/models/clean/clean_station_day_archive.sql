-- Daily archive values with the range and null flags; no sentinel or stuck rules for daily data.
select
    station_id,
    date_bkk,
    pm25,
    coalesce(pm25 < 0 or pm25 > 1000, false) as flag_out_of_range,
    (pm25 is null or pm25 < 0) as flag_negative_or_null,
    coalesce(pm25 between 0 and 1000, false) as is_valid
from {{ ref('stg_archive_station_day') }}
