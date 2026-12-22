-- One row per dbt build recorded by scripts/record_dbt_run.py (seeded_fault rows are demo evidence only).
create table if not exists ops.dbt_run (
    run_id bigserial primary key,
    recorded_at timestamptz not null default now(),
    github_run_id text,
    target text not null,
    status text not null check (status in ('ok', 'blocked', 'error')),
    models_built int,
    models_skipped int,
    tests_passed int,
    tests_failed int,
    tests_warned int,
    failed_tests jsonb,
    skipped_models jsonb,
    seeded_fault boolean not null default false
);
