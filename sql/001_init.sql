create schema if not exists raw;
create schema if not exists ref;
create schema if not exists ops;

create table if not exists raw.air4thai_station_hour (
    station_id text not null,
    hour_utc timestamptz not null,
    payload jsonb not null,
    ingested_at timestamptz not null default now(),
    poll_id bigint not null,
    primary key (station_id, hour_utc)
);

create table if not exists raw.air4thai_revision (
    station_id text not null,
    hour_utc timestamptz not null,
    payload jsonb not null,
    poll_id bigint not null,
    ingested_at timestamptz not null default now(),
    primary key (station_id, hour_utc, payload)
);

create table if not exists raw.archive_station_day (
    station_id text not null,
    date_bkk date not null,
    pm25 real,
    source text not null default 'pcd_daily_archive',
    source_file text not null,
    loaded_at timestamptz not null default now(),
    primary key (station_id, date_bkk)
);

create table if not exists ref.station (
    station_id text primary key,
    name_th text,
    name_en text,
    area_en text,
    province_label text,
    lat double precision,
    lon double precision,
    station_type text,
    first_seen_at timestamptz not null,
    last_seen_at timestamptz not null
);

create table if not exists ops.schema_version (
    filename text primary key,
    applied_at timestamptz not null default now()
);

create table if not exists ops.poll_log (
    poll_id bigserial primary key,
    started_at timestamptz not null default now(),
    finished_at timestamptz,
    status text not null check (status in ('running', 'ok', 'failed')),
    error_type text,
    github_run_id text,
    stations_in_payload int,
    rows_inserted int,
    rows_existing int,
    rows_conflicting int,
    rows_rejected int,
    rejected_by_reason jsonb,
    feed_max_hour_utc timestamptz
);
