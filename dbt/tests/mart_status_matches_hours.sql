{{ config(severity='error') }}

-- rows whose status, value or station count disagree with the trust rules (live and archive)
select province, date_bkk, source, status, hours_behind, stations_used, pm25_mean
from {{ ref('mart_province_day_candidate') }}
where
    -- live: status follows hours_behind and stations_used
    (source = 'live' and status is distinct from (
        case
            when stations_used = 0 then 'missing'
            when hours_behind >= 22 then 'complete'
            when hours_behind >= 12 then 'partial'
            else 'missing'
        end
    ))
    -- archive: 'archive' only with valid values, 'missing' without
    or (source = 'archive' and status not in ('archive', 'missing'))
    or (source = 'live' and status = 'archive')
    -- archive: no hour count, and missing exactly when no station contributes
    or (source = 'archive' and (hours_behind is not null or (status = 'missing') is distinct from (stations_used = 0)))
    -- any row: a null value is exactly the missing status
    or ((status = 'missing') <> (pm25_mean is null))
