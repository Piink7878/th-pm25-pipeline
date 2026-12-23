{{ config(severity='warn') }}

-- Warn (not a gate): on each of the last 3 CLOSED BKK days (today's partial day is excluded: early in the BKK day
-- every live hour is live-only until the next sync, so it would warn every day), over half of the live station-hours have no history hour,
-- so the history sync is behind. The valid-share gate is unaffected: these hours are not in clean_station_hour.
select date_bkk, live_station_hours, live_only_station_hours
from {{ ref('mart_source_coverage_day') }}
where date_bkk >= {{ bkk_today() }} - 3
    and date_bkk < {{ bkk_today() }}
    and live_station_hours >= 100
    and live_only_station_hours::numeric / nullif(live_station_hours, 0) > 0.5
