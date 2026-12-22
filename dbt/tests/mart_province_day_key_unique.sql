{{ config(severity='error') }}

-- returns duplicate (province, date_bkk) keys; the generic unique test takes one column only
select province, date_bkk, count(*) as n
from {{ ref('mart_province_day_candidate') }}
group by province, date_bkk
having count(*) > 1
