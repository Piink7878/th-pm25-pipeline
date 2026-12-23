# Project-data

Thai PM2.5 data pipeline (work in progress).

status: work in progress

## Data collection

The Air4Thai live feed is latest-only: it shows the current readings and no history. Hours missed while polling is down are not in the live feed; the Air4Thai history service can recover them inside its sync window (Part 4, `docs/decisions.md`). Its terms of use and rate limits are an open item. The pipeline polls the live feed every 30 minutes; GitHub scheduled workflows can be delayed. They are disabled after 60 days without repo activity and must be re-enabled manually. Scheduling: only the live ingest is dispatched by Supabase pg_cron today; the history sync and the daily build get pg_cron jobs in a later task (the cron SQL is finalised in Part 4, Task 7).

Status as of 2026-12-22 21:22 UTC (details and queries: `docs/findings/ingest.md`): collection start is run 51154244678 at 2026-12-22 19:52:42 UTC (a manual run); scheduled runs not yet observed (PENDING: the cron had not fired by 21:22 UTC). Manual Actions runs 51154244678 (181 station-hours inserted) and 51170010395 (160 inserted, 21 already stored). Supabase holds 341 live station-hours for 181 stations, 0 rejected, and 49,692 archive station-days (2023-01-01 to 2023-06-30 and calendar 2024; the upstream 2023 file stops at 2023-06-30 and there is no 2025 file; 2025 and most of 2026 are a gap until the live feed). Re-running the archive load reports every row `unchanged`. The database is 17.2 MB, 3.4% of the 0.5 GB cap. The live hour is the station's reported timestamp, which can be days old. The live `value` is a 24-hour rolling mean, not an hourly reading (verdict in `docs/decisions.md`); the hourly values come from the history service, so Part 3 is no longer provisional.

## Run dbt locally

With `DATABASE_URL` set to a local database: `python scripts/run_dbt.py --target local -- seed` then `python scripts/run_dbt.py --target local -- build`. On GitHub, the `dbt-build` workflow runs the same steps against Supabase; it is no longer manual only: it has a GitHub `schedule` backstop (`30 9 * * *`) and `workflow_dispatch`. Its pg_cron job (`dbt-build-dispatch`, `30 3 * * *`) is pending until the user creates it; it is not live yet.

## Run locally

```sh
python -m venv .venv
.venv/Scripts/activate        # Windows; on macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt

pytest                        # unit tests only, no database needed

docker compose up -d
pytest -m integration         # Postgres tests (needs the stack up)
pytest -o addopts=""          # everything, as CI runs it
```

If port 5432 is already taken on your machine, set `PM25_DB_PORT` to a free port
for `docker compose`, and export a matching `DATABASE_URL` (Python does not read `.env`):

```sh
PM25_DB_PORT=5433 docker compose up -d
export DATABASE_URL=postgresql://pm25:pm25@localhost:5433/pm25
pytest -m integration
```
