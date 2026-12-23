-- Part 4: source freshness outcome stored with each dbt build (scripts/record_dbt_run.py --freshness).
alter table ops.dbt_run
    add column if not exists freshness_status text,
    add column if not exists freshness jsonb;
