-- Part 5: read-only role for the public app. NOLOGIN, no password here: the owner turns on LOGIN and sets the
-- password by hand in the database console. The app views live in schema app (built by dbt, granted to this role).
do $$
begin
    if not exists (select 1 from pg_roles where rolname = 'pm25_reader') then
        create role pm25_reader nologin;
    end if;
end
$$;

-- idempotent; no LOGIN here, so re-applying never reverts a LOGIN the owner set by hand
alter role pm25_reader connection limit 5;
alter role pm25_reader set statement_timeout = '10s';

create schema if not exists app;
grant usage on schema app to pm25_reader;
