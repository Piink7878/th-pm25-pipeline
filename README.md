# Thai PM2.5: how far to trust a province-day number

**Question:** can a daily PM2.5 value for a Thai province be trusted, and does the pipeline behind it keep up?
**Answer:** only with its status. Each province-day is published from its valid hourly readings: `complete` from 22 or more of 24 hours, `partial` from 12 to 21, and `missing` below 12, which is shown as a gap and never as zero. The public app shows those statuses next to the pipeline's own reliability evidence.

[![ci](https://github.com/Piink7878/th-pm25-pipeline/actions/workflows/ci.yml/badge.svg)](https://github.com/Piink7878/th-pm25-pipeline/actions/workflows/ci.yml)

- Live app: [th-pm25-pipeline.streamlit.app](https://th-pm25-pipeline.streamlit.app/)
- ![Province PM2.5 tab](docs/img/app.png)
- ![Pipeline reliability tab](docs/img/app-reliability.png)

## Architecture

```mermaid
graph LR
  pgcron["Supabase pg_cron: dispatch jobs at fixed UTC minutes"]
  schedule["GitHub schedule: backstop only (measured 2 of 23 slots)"]
  gha["GitHub Actions: ingest-live, ingest-history, dbt-build"]
  live["Air4Thai live feed: 24-hour rolling mean, reconciliation only"]
  history["Air4Thai history service: one-hour values per station"]
  subgraph supa ["Supabase Postgres"]
    raw["raw: payloads, revisions (60-day retention)"]
    ops["ops: poll_log, history_sync_log, dbt_run"]
    clean["clean: typed station-hours, flags, gate inputs"]
    mart["mart: province-day, status, gate-checked"]
    app["app: five aggregate views, no station ids"]
  end
  streamlit["Streamlit Community Cloud: reader role pm25_reader, TLS verify-full"]
  pgcron -->|"HTTP dispatch"| gha
  schedule -.->|"backstop"| gha
  gha -->|"ingest"| live
  gha -->|"sync"| history
  live --> raw
  history --> raw
  gha -->|"log"| ops
  raw -->|"dbt clean"| clean
  clean -->|"dbt mart"| mart
  mart -->|"dbt app"| app
  app --> streamlit
```

Supabase pg_cron dispatches the GitHub Actions jobs at fixed UTC minutes. Actions ingests the Air4Thai history service (hourly values, the source of truth) and the live feed (a 24-hour rolling mean, used only for reconciliation). dbt builds the clean layer, the gate-checked province-day mart and five aggregate `app` views. Streamlit reads only those views through a read-only role. Decisions and evidence: [docs/decisions.md](docs/decisions.md). Source of the diagram: [docs/img/architecture.md](docs/img/architecture.md).

## Headline metrics

Every number links to an Actions run, a query in `sql/queries/reliability.sql`, or a findings file.

| Metric | Value | Evidence |
|---|---|---|
| pg_cron dispatch of `ingest-live` | 38 of 38 slots succeeded, 2026-12-23 13:37 to 2026-12-24 08:07 UTC, slot hit counted from the cron run record | [scheduling.md, Measurements](docs/findings/scheduling.md) |
| GitHub `schedule` alone, same job | 2 of 23 slots, 2026-12-22 20:07 to 2026-12-23 07:07 UTC | [scheduling.md, baseline](docs/findings/scheduling.md) (counted with `gh run list`) |
| First pg_cron history sync | [Actions run 51489998296](https://github.com/Piink7878/th-pm25-pipeline/actions/runs/51489998296), success | [scheduling.md, cutover log](docs/findings/scheduling.md) |
| First incremental dbt build | [Actions run 51500885552](https://github.com/Piink7878/th-pm25-pipeline/actions/runs/51500885552): 71 tests passed, 0 failed, 0 warned, freshness pass, `clean_station_hour` INSERT 0 18126 in 3.77 s | [scheduling.md, cutover log](docs/findings/scheduling.md); `dbt_runs_by_day` |
| Reader role and `app` views on Supabase | [Actions run 51584483190](https://github.com/Piink7878/th-pm25-pipeline/actions/runs/51584483190) created the role and the five views | [decisions.md, reader role](docs/decisions.md) |
| Archive coverage | 49,692 station-days, 2023-01-01 to 2023-06-30 and calendar 2024 (about 1.5 years) | [decisions.md, Part 2](docs/decisions.md) |
| Live revisions stored | 26 rows in `raw.air4thai_revision` (2026-12-23) | [decisions.md, Part 3](docs/decisions.md); `live_revisions_by_day` |
| Source coverage per BKK day | live, history, both, history-only and live-only station-hours per day | `source_coverage` (needs a built database) |
| Storage at 12 months, 60-day raw retention | 240.9 MB = 48.2% of the 500 MB cap; the gate line is 250 MB (50% of cap), 9 MB headroom | [storage.md, projection](docs/findings/storage.md) |

Operations dates (certificate, token, intermediates, retention review) are in [docs/decisions.md](docs/decisions.md#operations-calendar).

## Lineage

Models and sources, generated from the dbt manifest by `scripts/dbt_lineage.py` (output: [docs/img/lineage.md](docs/img/lineage.md)). Regenerate with a parse only, no database build:

```sh
export DATABASE_URL=postgresql://pm25:pm25@localhost:5433/pm25   # parse still needs a DSN; it opens no connection
python scripts/run_dbt.py --target local -- parse
python scripts/dbt_lineage.py
```

The diagram:

```mermaid
graph LR
  model_pm25_app_collection_day["app.app_collection_day"]
  model_pm25_app_pipeline_status["app.app_pipeline_status"]
  model_pm25_app_province_day["app.app_province_day"]
  model_pm25_app_rejections_day["app.app_rejections_day"]
  model_pm25_app_source_coverage_day["app.app_source_coverage_day"]
  model_pm25_clean_station_day_archive["clean.clean_station_day_archive"]
  model_pm25_clean_station_hour["clean.clean_station_hour"]
  model_pm25_collection_start["clean.collection_start"]
  model_pm25_dim_station["clean.dim_station"]
  model_pm25_mart_province_day["mart.mart_province_day"]
  model_pm25_mart_province_day_candidate["clean.mart_province_day_candidate"]
  model_pm25_mart_source_coverage_day["mart.mart_source_coverage_day"]
  model_pm25_mart_station_day["mart.mart_station_day"]
  model_pm25_recon_live_vs_history["clean.recon_live_vs_history"]
  model_pm25_stg_air4thai_history_hour["staging.stg_air4thai_history_hour"]
  model_pm25_stg_air4thai_station_hour["staging.stg_air4thai_station_hour"]
  model_pm25_stg_archive_station_day["staging.stg_archive_station_day"]
  source_pm25_ops_dbt_run["ops.dbt_run"]
  source_pm25_ops_history_sync_log["ops.history_sync_log"]
  source_pm25_ops_poll_log["ops.poll_log"]
  source_pm25_raw_air4thai_history_hour["raw.air4thai_history_hour"]
  source_pm25_raw_air4thai_history_revision["raw.air4thai_history_revision"]
  source_pm25_raw_air4thai_revision["raw.air4thai_revision"]
  source_pm25_raw_air4thai_station_hour["raw.air4thai_station_hour"]
  source_pm25_raw_archive_station_day["raw.archive_station_day"]
  source_pm25_ref_station["ref.station"]
  model_pm25_clean_station_hour --> model_pm25_app_collection_day
  model_pm25_mart_source_coverage_day --> model_pm25_app_collection_day
  source_pm25_ops_history_sync_log --> model_pm25_app_collection_day
  source_pm25_raw_air4thai_history_revision --> model_pm25_app_collection_day
  source_pm25_raw_air4thai_revision --> model_pm25_app_collection_day
  source_pm25_ops_dbt_run --> model_pm25_app_pipeline_status
  source_pm25_ops_history_sync_log --> model_pm25_app_pipeline_status
  source_pm25_ops_poll_log --> model_pm25_app_pipeline_status
  model_pm25_mart_province_day --> model_pm25_app_province_day
  source_pm25_ops_history_sync_log --> model_pm25_app_rejections_day
  source_pm25_ops_poll_log --> model_pm25_app_rejections_day
  model_pm25_mart_source_coverage_day --> model_pm25_app_source_coverage_day
  model_pm25_stg_archive_station_day --> model_pm25_clean_station_day_archive
  model_pm25_stg_air4thai_history_hour --> model_pm25_clean_station_hour
  model_pm25_clean_station_hour --> model_pm25_collection_start
  source_pm25_ref_station --> model_pm25_dim_station
  model_pm25_mart_province_day_candidate --> model_pm25_mart_province_day
  model_pm25_clean_station_day_archive --> model_pm25_mart_province_day_candidate
  model_pm25_clean_station_hour --> model_pm25_mart_province_day_candidate
  model_pm25_collection_start --> model_pm25_mart_province_day_candidate
  model_pm25_dim_station --> model_pm25_mart_province_day_candidate
  model_pm25_mart_station_day --> model_pm25_mart_province_day_candidate
  model_pm25_collection_start --> model_pm25_mart_source_coverage_day
  model_pm25_dim_station --> model_pm25_mart_source_coverage_day
  model_pm25_stg_air4thai_history_hour --> model_pm25_mart_source_coverage_day
  model_pm25_stg_air4thai_station_hour --> model_pm25_mart_source_coverage_day
  source_pm25_ops_poll_log --> model_pm25_mart_source_coverage_day
  model_pm25_clean_station_hour --> model_pm25_mart_station_day
  model_pm25_clean_station_hour --> model_pm25_recon_live_vs_history
  model_pm25_stg_air4thai_station_hour --> model_pm25_recon_live_vs_history
  source_pm25_raw_air4thai_history_hour --> model_pm25_stg_air4thai_history_hour
  source_pm25_raw_air4thai_history_revision --> model_pm25_stg_air4thai_history_hour
  source_pm25_raw_air4thai_revision --> model_pm25_stg_air4thai_station_hour
  source_pm25_raw_air4thai_station_hour --> model_pm25_stg_air4thai_station_hour
  source_pm25_raw_archive_station_day --> model_pm25_stg_archive_station_day
```

## Run it locally

Fresh clone, then the unit tests (no database needed):

```sh
git clone https://github.com/Piink7878/th-pm25-pipeline.git
cd th-pm25-pipeline
python -m venv .venv
.venv/Scripts/activate        # cmd (PowerShell: .venv\Scripts\Activate.ps1; Git Bash: source .venv/Scripts/activate; macOS/Linux: source .venv/bin/activate)
pip install -r requirements.txt
pytest
```

The fresh-clone run and its counts are in [docs/findings/app.md](docs/findings/app.md).

Database tests and the local stack:

```sh
PM25_DB_PORT=5433 docker compose up -d        # 5433 keeps clear of a local Postgres on 5432
export DATABASE_URL=postgresql://pm25:pm25@localhost:5433/pm25
export APP_DB_URL=$DATABASE_URL                # the app reads this one; use the local owner DSN
pytest -m integration                         # wipes raw, ref and ops: use a disposable database
python scripts/run_dbt.py --target local -- seed
python scripts/run_dbt.py --target local -- build
streamlit run app/streamlit_app.py            # reads APP_DB_URL; locally use the owner DSN above, the reader role is NOLOGIN until you enable it
```

Python does not read `.env`; export the variables in the shell.

## Simulated consumer

The app is checked the way a reader would use it. `tests/test_app_smoke.py` opens the page with Streamlit's `AppTest` on fake loaders (no database) and checks both tabs, that a missing day shows as a gap, that today is marked provisional, that a data error shows only its type, and that the attribution is present. `tests/test_app_role.py` runs on a built database and checks that the reader role can select the five `app` views and no table in the project's own schemas (the Supabase `net` exposure is listed under Limitations).

## Limitations

- **History depth is measured on one station.** The 144 h recovery bound is not proven for every station ([decisions.md, open items](docs/decisions.md)).
- **Archive covers about 1.5 years** (2023-01-01 to 2023-06-30 and 2024). 2023 H2 and 2025 are not loaded, so those days have no province-day values.
- **The live value is a 24-hour rolling mean.** It is used only for reconciliation and coverage, never published as an hour ([decisions.md, verdict](docs/decisions.md)).
- **Terms of use:** no licence or rate-limit statement was found for the Air4Thai live feed or the history service. The app therefore shows aggregates only, with attribution. The archive datasets are published on data.go.th, whose DGA Open Government License is expected to apply (the licence label was not re-confirmed on the dataset page). Details: [docs/findings/terms.md](docs/findings/terms.md).
- **Community Cloud sleeps idle apps.** The first visit after a quiet period may take a moment; there is no keep-alive job (Part 5 plan, decision on hosting).
- **Not a measure of sensor accuracy.** The pipeline measures collection, coverage and agreement between two feeds, not whether a sensor is right.
- **Hourly batch, not real-time.** Live polls run at :07 and :37, history syncs at 02:17 and 14:17 UTC, and the build at 03:30 UTC. GitHub `schedule` backstops run at :07 and :37 (live, the measured 2 of 23), 05:17 and 17:17 (history) and 09:30 (build).
- **Retention limits.** Raw is kept 60 days; revisions later than the 96 h reprocess window are not reflected in clean. The clean layer grows, and the 250 MB gate is reached after about 13 months at this retention ([storage.md](docs/findings/storage.md)). The 12-month figure is a local projection that leaves out both revision tables, late-arrival raw rows and dead tuples, and it holds only while `recon_live_vs_history` stays a view (as a table it would be about 261 MB, over the gate); headroom is about 9 MB.
- **Reader role is limited to five views, except for a Supabase default.** On Supabase, schema `net` (pg_net) grants PUBLIC read access to its request queue and `EXECUTE` on `net.http_*`, and the project owner cannot revoke it. Anyone holding the reader connection string could read a queued dispatch token or make the database send HTTP requests. The string lives only in the app's secrets; the token is fine-grained and expires 2027-03-23 ([decisions.md, reader role](docs/decisions.md)).
- **Provinces with one station** publish that single station's value; the `Hours and stations` column shows the station count ([terms.md](docs/findings/terms.md)).
- **No alert for a dead build.** Freshness is checked inside the build; a build that never starts shows only as a stale dbt-build tile on the reliability tab (36 h late, error at 72 h), plus the GitHub backstop and manual checks.
