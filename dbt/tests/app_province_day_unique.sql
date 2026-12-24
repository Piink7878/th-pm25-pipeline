{{ config(severity='error') }}

-- returns duplicate (province, date_bkk, source) keys in the public view
select province, date_bkk, source, count(*) as n
from {{ ref('app_province_day') }}
group by province, date_bkk, source
having count(*) > 1
