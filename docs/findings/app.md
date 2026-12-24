# Public app findings

## Pins (Part 5, Task 3)

- `streamlit` 1.69.0 installs into the project venv alongside pandas 3.1.2 and psycopg 3.3.10. `pip check` reports no broken requirements, so no pandas downgrade was needed.
- `requirements.txt` (CI `test` job): `streamlit==1.69.0`, `pyyaml==6.0.5` added; existing pins unchanged.
- `app/requirements.txt` (Streamlit Community Cloud): `streamlit==1.69.0`, `pandas==3.1.2`, `psycopg[binary]==3.3.10`.

## TLS rule (Task 3)

- One function, `tls_kwargs` in `src/db.py`, is used by `connect_kwargs` (scripts and tests), `build_env` (`scripts/run_dbt.py`) and `connect_app` (`app/data.py`).
- For a remote host, `disable`, `allow` or `prefer` (case-insensitive) raises `DbError`. The guard checks the effective mode: `PM25_SSLMODE` overrides a DSN `sslmode`, so a DSN `disable` with `PM25_SSLMODE=require` passes. This is the accepted wording (existing case in `tests/test_run_dbt.py`).
- A host is remote when any `host` name, any `hostaddr` (or `PGHOSTADDR`) other than `127.0.0.1` or `::1`, or a `PGHOST` used with an empty host is not local.
- `connect_app` forces `verify-full` with `certs/supabase-prod-ca-2021.crt` for a remote host, ignoring any DSN or env `sslmode`. A local host gets no extra arguments.

## Notes

- The mart column `hours_behind` counts distinct valid hours in the Bangkok day, not hours behind. Task 4's legend and trust text must say "N of 24 hours with valid readings".
- Status wording: `missing` is "too few valid hours or no station"; `complete` 22+ valid hours, `partial` 12-21 (from the mart thresholds).
- Attribution wording in `app/render.py` (`ATTRIBUTION`) is the verbatim text from `docs/findings/terms.md`.

## Page (Part 5, Task 4)

- `app/streamlit_app.py` imports `from app import data` and calls the loaders through the module, so tests can monkeypatch them. Each section catches `AppDataError` on its own and shows one `st.error` with the exception type only.
- Caching: `st.cache_data(ttl=300)` for the four frames, `ttl=60` for pipeline status.
- Legend wording: complete "22+ of 24 hours with valid readings", partial "12-21 of 24 hours with valid readings", missing "too few valid hours or no station: no number is shown", archive "yearly archive, no hour count", provisional "today, not closed". Trust text uses "N of 24 hours with valid readings" (the mart `hours_behind` counts valid hours).
- Attribution: `ATTRIBUTION` in `app/render.py` is the verbatim line from the terms section above.
- `.streamlit/config.toml`: `gatherUsageStats = false`, light theme.
- Tests: `tests/test_app_smoke.py` (AppTest, monkeypatched loaders, no DB) covers both tabs, missing-not-zero, provisional, data error, empty views, failed section, stale dbt tile, attribution. Non-integration suite: 243 passed.

### Local run against `pm25` (counts only, 2026-12-24)

- Health check `ok`; the process was started for this check and stopped afterwards.
- `app_province_day`: 32105 province-days; status counts: archive 31809, missing 207, complete 88, partial 1; 74 province-days with `day_closed` false.
- `app_collection_day`: 4 days; `app_rejections_day`: 0 rows (no rejected rows in the window); `app_source_coverage_day`: 4 days; `app_pipeline_status`: 1 row.
- Page via AppTest on the real loaders: 0 exceptions, 0 errors, 2 tabs, 2 tables; freshness tiles poll `unknown`, history `unknown`, dbt build `fresh` (the local database has no ok poll or history-sync rows).


## Supabase privilege check of `pm25_reader` (2026-12-24, after Actions run 51584483190)
Owner connection, counts and booleans only. Role: `pm25_reader`, login false, connection limit 5, `statement_timeout=10s`. `has_table_privilege(..., 'select')`: true for `app_province_day`, `app_collection_day`, `app_rejections_day`, `app_source_coverage_day`, `app_pipeline_status`; false for `ops.poll_log`, `raw.air4thai_history_hour`, `clean.clean_station_hour`, `mart.mart_province_day`, `ref.station`, `vault.decrypted_secrets`. Schema `app`: usage true, create false; `public`: create false. View row counts: 32,163 / 5 / 0 / 5 / 1.

Sweep over every other schema (including PUBLIC grants): selectable relations exist in `cron` (2), `extensions` (2) and `net` (2). `cron` and `extensions`: the role has no schema `USAGE`, so they are unreachable. `net`: PUBLIC has `USAGE` on the schema and `select` on `net.http_request_queue` and `net._http_response`, granted by `supabase_admin`, not revocable by `postgres`. Accepted by the user as option A; see `docs/decisions.md` (Reader role and the pg_net exposure).

## Fresh clone (Part 5, Task 7, G7)

- Clone of the local repo at commit 6b2cf83 (`docs: README, decisions and operations calendar`), into a scratch directory, deleted after the run. The clone has its own venv: `pip install -r requirements.txt`, then `pip check`: no broken requirements.
- `pytest -m "not integration" -q`: 262 passed, 1 skipped, 65 deselected (integration and `needs_dbt` tests). The skip is `tests/test_province_seed.py`: it reads `samples/air4thai_live.json`, which is gitignored and so absent from a clone. The same suite in the working tree: 263 passed, 65 deselected, no skip.
- The lineage script needs `dbt/target/manifest.json` from `run_dbt.py -- parse`; `dbt/target` is not committed, so the clone does not have it. The command pair is in the README. Not re-run in the clone: it needs a database environment, and this check does not use a database.
- Integration tests were not run for this check (no database access in Task 7).

Redone from GitHub (2026-12-24): fresh `git clone` of `origin/master` at abf473b into a scratch directory, own venv, `pip install -r requirements.txt`, `pip check` clean, `pytest -m "not integration" -q`: 262 passed, 1 skipped, 65 deselected. CI run 51591673953 on the same commit: success. The documented docker, dbt and streamlit commands were not run in the clone.

## Deployment record (Task 5)

- Public URL: https://th-pm25-pipeline.streamlit.app/ (Streamlit Community Cloud, repo `Piink7878/th-pm25-pipeline`, branch `master`, main file `app/streamlit_app.py`). Deployed 2026-12-24; the reader DSN is only in the app's Streamlit secrets.
- First deploy showed `ProgrammingError` on every section with no SQLSTATE: the secret was a malformed connection string (a client-side parse error, no server was reached). The user corrected the secret; the app then loaded. The app now logs view, error type and SQLSTATE (never the message) to the owner-only server log (commit `1612068`).
- The user confirmed that both tabs show data and that the app opens without a login in a private window. An anonymous request with a cookie jar ends in HTTP 200 after Streamlit's three-step cookie redirect (a plain `curl` without cookies stops at a 303 to the login path, which is not a sign of a private app).
- Screenshots: `docs/img/app.png` (Province PM2.5 tab, day 2026-12-23, as of 2026-12-24 21:52 ICT) and `docs/img/app-reliability.png` (Pipeline reliability tab: poll, history sync and dbt build tiles all fresh). They show aggregates only and no account details.

## Final review checks (Part 5)

- `net.http_*` privileges (2026-12-24, owner connection, booleans only): `has_function_privilege('pm25_reader', ...)` is true for `http_get`, `http_post`, `http_delete` and `http_collect_response`. The grant is to PUBLIC by `supabase_admin`; a revoke by `postgres` in a rolled-back transaction did not change it. Recorded with the queue exposure in `docs/decisions.md` (reader role and the pg_net exposure).
- The public page labels the mart's `live` tag as "hourly history service", because those values come from `clean_station_hour` (history feed); the live feed is used only for reconciliation.
