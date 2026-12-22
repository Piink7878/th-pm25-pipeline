-- Published mart: the candidate's tests gate this select, so a failing test keeps the previous table.
select * from {{ ref('mart_province_day_candidate') }}
