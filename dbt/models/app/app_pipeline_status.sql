-- Public app: one row of pipeline freshness. Filters match dbt source freshness (sources.yml) and the
-- dbt-run tile: poll = status ok; history sync = ok or partial; dbt run = ok and not a seeded fault.
with last_run as (
    select recorded_at, github_run_id
    from {{ source('ops', 'dbt_run') }}
    where status = 'ok' and not seeded_fault
    order by recorded_at desc
    limit 1
)

select
    now() as as_of,
    (select max(finished_at) from {{ source('ops', 'poll_log') }} where status = 'ok') as last_ok_poll_at,
    (select max(finished_at) from {{ source('ops', 'history_sync_log') }} where status in ('ok', 'partial'))
        as last_history_sync_ok_at,
    (select recorded_at from last_run) as last_dbt_run_ok_at,
    (select github_run_id from last_run) as last_dbt_run_github_run_id
