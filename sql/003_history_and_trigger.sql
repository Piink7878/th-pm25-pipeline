-- Part 4: hourly history source (raw + sync log) and the trigger column on the live poll log.
alter table ops.poll_log add column if not exists trigger text;

create table if not exists raw.air4thai_history_hour (
    station_id text not null,
    hour_utc timestamptz not null,
    payload jsonb not null,
    ingested_at timestamptz not null default now(),
    sync_id bigint not null,
    primary key (station_id, hour_utc)
);

create table if not exists raw.air4thai_history_revision (
    station_id text not null,
    hour_utc timestamptz not null,
    payload jsonb not null,
    sync_id bigint not null,
    ingested_at timestamptz not null default now(),
    primary key (station_id, hour_utc, payload)
);

create table if not exists ops.history_sync_log (
    sync_id bigserial primary key,
    started_at timestamptz not null default now(),
    finished_at timestamptz,
    status text not null check (status in ('running', 'ok', 'partial', 'failed')),
    error_type text,
    github_run_id text,
    trigger text,
    mode text check (mode in ('window', 'since')),
    window_start_utc timestamptz,
    window_end_utc timestamptz,
    stations_requested int,
    requests_made int,
    requests_failed int,
    rows_inserted int,
    rows_existing int,
    rows_conflicting int,
    rows_rejected int,
    rejected_by_reason jsonb,
    hit_request_cap boolean not null default false,
    max_hour_utc timestamptz
);
