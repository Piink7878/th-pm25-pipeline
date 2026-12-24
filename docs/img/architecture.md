# Architecture

Mermaid source of the architecture diagram embedded in the README (the README copy must match this block).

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
