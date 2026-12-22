{{ config(severity='error') }}

-- live rows whose status, value or station count disagree with hours_behind and stations_used
select province, date_bkk, status, hours_behind, stations_used, pm25_mean
from {{ ref('mart_province_day_candidate') }}
where source = 'live'
  and (
    status is distinct from (
        case
            when stations_used = 0 then 'missing'
            when hours_behind >= 22 then 'complete'
            when hours_behind >= 12 then 'partial'
            else 'missing'
        end
    )
    or (status = 'missing') <> (pm25_mean is null)
  )
