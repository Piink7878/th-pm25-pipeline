-- Public app: rejected rows per BKK day, source and reason (counts only), last 60 days.
-- rejected_by_reason is a jsonb object of reason -> count; zero counts are dropped.
with window_days as (
    select {{ bkk_today() }} - 59 as first_day
),

rejections as (
    select
        (started_at at time zone 'Asia/Bangkok')::date as date_bkk,
        'live'::text as source,
        r.key as reason,
        r.value::int as n
    from {{ source('ops', 'poll_log') }} as p
    cross join lateral jsonb_each_text(p.rejected_by_reason) as r
    union all
    select
        (started_at at time zone 'Asia/Bangkok')::date,
        'history'::text,
        r.key,
        r.value::int
    from {{ source('ops', 'history_sync_log') }} as h
    cross join lateral jsonb_each_text(h.rejected_by_reason) as r
)

select date_bkk, source, reason, sum(n)::int as rows
from rejections
where date_bkk >= (select first_day from window_days) and n > 0
group by date_bkk, source, reason
