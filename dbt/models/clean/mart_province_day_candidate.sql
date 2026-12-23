-- Province-day rows with trust status (spec section 8). Archive covers its province-days; live fills the rest.
-- Station ids: history-derived and live-derived ids (and dim_station) are compared lower-cased on both sides.
with first_day as (
    select first_day as d
    from {{ ref('collection_start') }}
),

mapped_stations as (
    select station_id, province
    from {{ ref('dim_station') }}
    where province is not null and not is_mobile
),

provinces as (
    select distinct province from mapped_stations
),

archive_days as (
    select
        m.province,
        a.date_bkk,
        count(*) filter (where a.is_valid)::int as stations_used,
        avg(a.pm25) filter (where a.is_valid) as pm25_mean
    from {{ ref('clean_station_day_archive') }} as a
    join mapped_stations as m on lower(m.station_id) = lower(a.station_id)
    group by m.province, a.date_bkk
),

spine as (
    select p.province, g.d::date as date_bkk
    from provinces as p
    cross join first_day as f
    cross join generate_series(f.d::timestamp, {{ bkk_today() }}::timestamp, interval '1 day') as g(d)
),

-- hours_behind counts distinct valid hours of true one-hour readings (clean is built on history values)
hour_counts as (
    select m.province, c.date_bkk, count(distinct c.hour_utc)::int as hours_behind
    from {{ ref('clean_station_hour') }} as c
    join mapped_stations as m on lower(m.station_id) = lower(c.station_id)
    where c.is_valid
    group by m.province, c.date_bkk
),

station_days as (
    select m.province, d.date_bkk, count(*)::int as stations_used, avg(d.pm25_mean) as station_mean
    from {{ ref('mart_station_day') }} as d
    join mapped_stations as m on lower(m.station_id) = lower(d.station_id)
    group by m.province, d.date_bkk
),

live as (
    select
        s.province,
        s.date_bkk,
        coalesce(h.hours_behind, 0) as hours_behind,
        coalesce(sd.stations_used, 0) as stations_used,
        sd.station_mean
    from spine as s
    left join hour_counts as h
        on h.province = s.province and h.date_bkk = s.date_bkk
    left join station_days as sd
        on sd.province = s.province and sd.date_bkk = s.date_bkk
    where not exists (
        select 1 from archive_days as a
        where a.province = s.province and a.date_bkk = s.date_bkk
    )
)

select
    province,
    date_bkk,
    'live'::text as source,
    case when stations_used > 0 and hours_behind >= 12 then station_mean end as pm25_mean,
    stations_used,
    hours_behind,
    (case
        when stations_used = 0 then 'missing'
        when hours_behind >= 22 then 'complete'
        when hours_behind >= 12 then 'partial'
        else 'missing'
    end)::text as status,
    date_bkk < {{ bkk_today() }} as day_closed,
    now() as built_at
from live

union all

select
    province,
    date_bkk,
    'archive'::text,
    pm25_mean,
    stations_used,
    null::int,
    (case when stations_used = 0 then 'missing' else 'archive' end)::text,
    date_bkk < {{ bkk_today() }},
    now()
from archive_days
