# Project-data

Thai PM2.5 data pipeline (work in progress).

status: work in progress

## Data collection

The Air4Thai live feed is latest-only: it shows the current readings and no history. The pipeline polls it every 30 minutes, so hours missed while polling is down are unrecoverable. GitHub scheduled workflows can be delayed. They are disabled after 60 days without repo activity and must be re-enabled manually.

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
