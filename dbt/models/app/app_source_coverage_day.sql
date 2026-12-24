-- Public app: the columns of mart_source_coverage_day for the last 60 BKK days (raw-retention window).
select
    date_bkk,
    live_station_hours,
    history_station_hours,
    both_station_hours,
    history_only_station_hours,
    live_only_station_hours,
    ok_polls,
    expected_polls
from {{ ref('mart_source_coverage_day') }}
where date_bkk >= {{ bkk_today() }} - 59
