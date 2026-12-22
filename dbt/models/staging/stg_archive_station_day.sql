select
    station_id,
    date_bkk,
    pm25::text::numeric as pm25
from {{ source('raw', 'archive_station_day') }}
