# Project-data

Thai PM2.5 data pipeline (work in progress).

status: Part 4 built; Part 5 pending

## Data collection

The history service is the hourly source of truth: it returns one-hour values per station, and the pipeline loads them into the raw and clean layers. The Air4Thai live feed is used only for reconciliation and coverage. Its `value` is a 24-hour rolling mean, not an hourly reading, so it is never published as an hour.

Supabase pg_cron dispatches the GitHub workflows: `ingest-live` at :07 and :37, `ingest-history` at 02:17 and 14:17 UTC, and `dbt-build` at 03:30 UTC. GitHub `schedule` entries are backstops only, and they are delayed. Measured hit rates are in `docs/findings/scheduling.md`. GitHub also disables scheduled workflows after 60 days without repo activity; they must then be re-enabled manually.

Recovery: a history sync re-creates missed hours inside its window, up to about 144 hours of missed collection. Older gaps need a manual backfill. The history service's terms of use and rate limits are still an open item (`docs/decisions.md`). Details and queries: `docs/findings/ingest.md`.

## Run dbt locally

With `DATABASE_URL` set to a local database: `python scripts/run_dbt.py --target local -- seed` then `python scripts/run_dbt.py --target local -- build`. On GitHub, the `dbt-build` workflow runs the same steps against Supabase; it is no longer manual only: it has a GitHub `schedule` backstop (`30 9 * * *`) and `workflow_dispatch`. Its pg_cron job (`dbt-build-dispatch`, `30 3 * * *`) is live: first fired 2026-12-24 03:30:00 UTC (HTTP 204, Actions run 51500885552, success).

## Run locally

```sh
python -m venv .venv
.venv/Scripts/activate        # Windows; on macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt

pytest                        # unit tests only, no database needed

docker compose up -d
pytest -m integration         # Postgres tests (needs the stack up)
pytest -o addopts=""          # everything, as CI runs it

# public app (reads the local app views; the first load may take a moment)
streamlit run app/streamlit_app.py   # APP_DB_URL set to the reader role's DSN
```

If port 5432 is already taken on your machine, set `PM25_DB_PORT` to a free port
for `docker compose`, and export a matching `DATABASE_URL` (Python does not read `.env`):

```sh
PM25_DB_PORT=5433 docker compose up -d
export DATABASE_URL=postgresql://pm25:pm25@localhost:5433/pm25
pytest -m integration
```
