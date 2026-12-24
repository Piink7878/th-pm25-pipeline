# Part 5: Public App, README, DECISIONS Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Serve the province-day PM2.5 mart and the pipeline's own reliability evidence in a public Streamlit app that shows consumers how far to trust each number, and finish the README and DECISIONS so a recruiter can check every claim in about 60 seconds.

**Architecture:** dbt builds a small `app` schema of aggregate-only views (no station ids) from the mart and the ops tables; a read-only Postgres role `pm25_reader` can select from that schema and nothing else; a Streamlit app (pure render logic separated from page code) reads those views over verified TLS and is deployed on Streamlit Community Cloud. A terms-of-use gate runs first and can change what the app may show.

**Tech Stack:** Python 3.11, Streamlit (pinned when installed), pandas, psycopg 3, dbt-core 1.12.8 + dbt-postgres 1.11.0 (pinned), Supabase Postgres, pytest (+ `streamlit.testing.v1.AppTest`).

**Spec:** `C:\Users\acer\.claude\plans\i-choose-project-1-cheerful-brook-of-19b834b8-be83-4003-ab14-552ad35ac4d2.md` (v2), G5-G7, section 9 Part 5, section 11 (evidence artifacts). Part 4 facts: `docs/decisions.md`, `docs/findings/`.

**Time:** the user set Part 5 to days 5-6 of the week (two days). Day 5: Tasks 1-4. Day 6: Tasks 5-8. **Cut order if time slips:** Task 6 minors (the shared TLS guard moves to Task 3), the dbt lineage graph, the province detail chart, architecture-diagram polish. The station-uptime count is required by G5(b) and stays. **Never cut:** the terms gate (Task 1), the read-only role and its privilege test, TLS verification, status badges with no silent gap-filling, the limitations section.

## Global Constraints
- CI: the `test` job installs only `requirements.txt`, so `streamlit` and `pyyaml` are added there, pinned to the versions tested (and `pip check` is clean with the existing pandas 3.1.2 and psycopg 3.3.10 pins; if streamlit rejects pandas 3, say so in `docs/findings/app.md` and pin the compatible pair in both files). `app/requirements.txt` (what Streamlit Cloud installs) lists only `streamlit`, `pandas`, `psycopg[binary]` at the same pins. Tests that need `dbt` and a built database (`tests/test_app_role.py`) carry `@pytest.mark.needs_dbt` (registered in `pytest.ini`), are deselected in the `test` job and run in the CI job that has dbt and the service database, after `dbt build`.
- Free only; no service that can bill silently. Repo public, code only: no government data rows in docs or commits (counts and aggregates only); `.env`, `samples/`, `dbt/target/`, `dbt/logs/`, `.streamlit/secrets.toml` gitignored. Never read `.env`; never print hosts, URLs with credentials, passwords, tokens or the user's email. **No personal details in the public repo or app beyond the GitHub handle `Piink7878`** (no name, email, school).
- TLS verification is never disabled (no `verify=False`, no `sslmode=disable|allow|prefer` for a remote host). The app connects with `sslmode=verify-full` and the public Supabase root CA committed at `certs/supabase-prod-ca-2021.crt` (supplied by the user; a public certificate).
- **The reader password and the app's DSN are never seen by the assistant:** the user sets the password in the Supabase SQL editor and pastes the DSN only into Streamlit Cloud secrets. Verification of the role uses `has_schema_privilege`/`has_table_privilege` from the owner connection (on Supabase the creating role may get ADMIN but not SET on a new role, so `set role` can be refused there), never its password; `set role` is an extra check on local/CI where the owner is a superuser.
- Python: `D:\Project-data\.venv\Scripts\python.exe` (written `python` below). Local Postgres is port 5433, **never port 5432**. Integration tests wipe `raw/ref/ops`: run them only on the disposable database (`DATABASE_URL=postgresql://pm25:pm25@localhost:5433/pm25_test`; `pm25_test` exists, recreate it if missing); never on `pm25`.
- Scripts start with the `ROOT` + `sys.path.insert` header from `scripts/measure_storage.py`; `app/streamlit_app.py` uses the same header. Network is never used in tests (inject loaders/clock). DB-touching tests carry `@pytest.mark.integration`.
- dbt rules from Parts 3-4 still bind: gate/singular tests select only through `ref()`/`source()` and set `severity`; every unit test lists every direct parent in `given`; no `built_at`/today in `expect`; `dbt debug` never in CI; `dbt/logs` and `dbt/target` never uploaded.
- Store UTC; "day" = Asia/Bangkok. Status values come from the mart exactly: `complete`, `partial`, `missing`, `archive`. A `missing` day is shown as missing, never as 0, never interpolated.
- Git: configured noreply identity (never `-c user.email`); trailer `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>`; implementers are Haiku, reviewers Opus; pushing is the controller's job. Subagent reports are never user approval.
- Nothing is "verified" without command output, a row count, an Actions run ID or a recorded user confirmation in `docs/findings/`.
- **Open items carried, never closed by assertion:** history-service and Air4Thai terms (Task 1 decides what the app may show; it does not "close" them unless the text says so); leaf certificate lapses 2026-12-29 07:32 UTC (polls fail cleanly; outcome recorded by the controller after that time); pinned intermediates expire 2027-03-12; dispatch token expires 2027-03-23; clean-table growth reaches the 250 MB gate after about 13 months at 60-day raw retention (revisit before month 10); history depth measured on one station; archive covers about 1.5 years.

## Decisions I made [my call; the reviewer should attack these]
1. **The app reads dbt views in an `app` schema, not the mart tables directly.** Why: one place that states what is public (aggregates only, no station ids), one grant target, and the app does not break if a clean/mart column changes. dbt creates them (not a hand-run SQL migration) because a dbt `table` rebuild drops dependent plain views silently. Cost: five more dbt models.
2. **The role `pm25_reader` is created by an idempotent migration (`sql/005_app_reader_role.sql`) as NOLOGIN; the user turns on LOGIN and sets the password.** Why: no secret in the repo or in assistant hands. The migration also sets `statement_timeout = '10s'` and `connection limit 5` on the role. Cost: one manual step.
3. **Aggregates only on the public app** (user default): province-day values, daily counts, per-day source coverage. No station ids, names or coordinates, no station-hour rows. Attribution to the Pollution Control Department (Air4Thai) and data.go.th is shown on the page; its exact wording is fixed by Task 1.
4. **Freshness tiles use thresholds equal to the dbt source-freshness ones for the poll (75 min warn) and the history sync (18 h warn)**, held in `app/render.py` and checked against `dbt/models/staging/sources.yml` by a test. The status view uses the same filters as dbt freshness: the poll age comes from `finished_at` of the last `ok` poll; the history sync counts `ok` and `partial`; the dbt-run tile uses the last `ok` run with `seeded_fault` false (36 h warn, 72 h error, app-only). A stale dbt-run tile is the in-band detector for a dead `dbt-build` (it had none).
5. **The app never fills a gap:** a missing day is a gap in the chart and a `missing` badge; today's partial day is labelled provisional (`day_closed = false`). Province value copy states what it is: the mean of station-day means over the Bangkok day, with the hours and stations behind it.
6. **Streamlit Community Cloud sleeps idle apps.** Accepted and documented (the README says the first visit may take a moment); no keep-alive job (a ping job is tool-stacking and may breach the platform's terms).
7. **The terms gate is controller work (research), not an implementer task.** Tasks 2-3 do not depend on its verdict and may start before it finishes; Task 4's attribution text and Task 5 do. The user already chose the default for unclear terms (aggregates only with attribution). If the text explicitly forbids redistribution or any derived publication, the plan stops before Task 5 and the user decides; the honest exit is no live link (a screenshot is also a derived publication), with Tasks 6-7 continuing. If the pages are unreadable or ambiguous, the controller asks the user rather than reading silence as permission.
8. **App views cover the raw-retention window only** (last 60 days) for collection, rejections, revisions and source coverage, because raw rows (including both revision tables) are deleted after 60 days and an older day would read as 0 instead of unknown; `app_province_day` keeps the whole mart. This also keeps the `clean_station_hour` scan inside the role's 10 s timeout.
9. **The app degrades per section:** dbt can leave `app_collection_day` and `app_source_coverage_day` dropped after a failed clean/coverage test (a table swap drops dependents with `cascade`; they return on the next good build), so each section handles `AppDataError` on its own and the rest of the page still renders.

## Review Focus
1. A province-day with status `missing` (no data, or fewer than 12 valid hours) must render as missing in table, chart and detail view: not 0, not interpolated, not dropped from the chart axis. (`test_series_keeps_missing_days_as_gaps`, `test_province_chart_spec_has_a_row_per_day_and_null_for_missing` Task 3; `test_app_shows_missing_badge_not_zero` Task 4)
2. Today's partial day (`day_closed = false`) must be labelled provisional wherever its number appears. (`test_badge_marks_open_day_provisional` Task 3)
3. Database unreachable, view empty, or the view missing: the page shows a clear message, no stack trace, no host or DSN text; only the exception type is shown. (`test_load_errors_expose_only_the_type` Task 3; `test_app_survives_data_error`, `test_app_handles_empty_views`, `test_app_isolates_a_failed_section` Task 4)
4. The reader role can select the `app` views and nothing else (not `raw`, `ref`, `ops`, `clean`, `mart`), and the `app` schema has no station-level columns. (`test_reader_role_is_least_privilege`, `test_reader_role_has_no_privilege_outside_app`, `test_app_schema_has_no_station_level_columns` Task 2)
5. Stale data must not look fresh: freshness tiles are not cached longer than 60 s and show the age and the state (`fresh`/`late`/`stale`); a stale dbt-run tile is visible. (`test_freshness_state_thresholds`, `test_thresholds_match_dbt_sources` Task 3)

---

### Task 1: Terms-of-use gate (controller, research; no implementer)

**Files:**
- Create: `docs/findings/terms.md`
- Modify: `docs/decisions.md` (open items: terms lines 58-59, 180-181; the "Terms of use" row)

**Interfaces:**
- Produces: `docs/findings/terms.md` ending in a one-line **App mode** verdict: `public-aggregates-with-attribution` (default), `public-restricted` (with the restriction), or `blocked` (stop; user decides). The attribution wording used by Task 4 is quoted verbatim there.

- [ ] **Step 1:** Fetch (via the web-fetch agent) and read, recording URL, retrieval date (2026-12-24 or later) and the relevant sentences: the PCD/Air4Thai site terms, disclaimer and contact/about pages; the data.go.th licence text for the dataset licence label "Open Data Common" and the Thai Government open data licence it refers to; any terms on the host that serves the history service (same domain as the live feed). No scraping beyond reading these pages.
- [ ] **Step 2:** Write `docs/findings/terms.md`: a table of source / what it says about reuse, derived works, redistribution, attribution, rate limits / quote / URL. State plainly what was not found. No inference stated as fact.
- [ ] **Step 3:** Decide the App mode. Default `public-aggregates-with-attribution` only if the text permits reuse with attribution (open-data licence) or is silent on reuse of public government data and says nothing restrictive. If the text forbids redistribution or derived publication: stop, set `blocked`, tell the user. Never mark the open items closed unless a source text closes them; otherwise rewrite them as "reviewed on <date>: <what the text says, what is still not stated>".
- [ ] **Step 4: Commit** `docs: terms-of-use gate for the public app`. Task 2 does not start until the verdict is not `blocked`.

### Task 2: Read-only role and `app` views

**Files:**
- Create: `sql/005_app_reader_role.sql`, `dbt/models/app/app_province_day.sql`, `app_collection_day.sql`, `app_rejections_day.sql`, `app_source_coverage_day.sql`, `app_pipeline_status.sql`, `dbt/models/app/app.yml`, `dbt/tests/app_province_day_unique.sql` (singular, through `ref()`; no dbt_utils exists), `tests/test_app_role.py`
- Modify: `dbt/dbt_project.yml` (the `app` folder: schema `app`, `materialized: view`, grants), `dbt/models/staging/sources.yml` (add `ops.dbt_run`; this is the only sources file, do not create another), `.github/workflows/ci.yml` (install pins, deselect `needs_dbt` in `test`, run it after the dbt build in the dbt CI job), `pytest.ini` (marker), `docs/findings/dbt.md` (one section)

**Interfaces:**
- Consumes: `mart_province_day`, `mart_source_coverage_day`, `clean_station_hour`, `ops.poll_log`, `ops.history_sync_log`, `ops.dbt_run`, `raw.air4thai_history_revision`, `raw.air4thai_revision`.
- Produces (view columns the app reads; no station-level columns):
  - `app.app_province_day(province text, date_bkk date, source text, pm25_mean numeric, status text, hours_behind int, stations_used int, day_closed boolean, built_at timestamptz)`
  - `app.app_collection_day(date_bkk date, ok_polls int, expected_polls int, history_syncs_ok int, history_syncs_failed int, history_revisions int, live_revisions int, stations_reporting int)` (one row per Bangkok day of the last 60, spine from `mart_source_coverage_day` whose `ok_polls`/`expected_polls` it reuses; `history_syncs_ok` counts `ok` and `partial` like dbt freshness; `stations_reporting` = distinct stations with at least one valid clean hour that day, a count only)
  - `app.app_rejections_day(date_bkk date, source text, reason text, rows int)` (`source` is `live` from `ops.poll_log.rejected_by_reason` or `history` from `ops.history_sync_log.rejected_by_reason`; last 60 days)
  - `app.app_source_coverage_day(...)`: the columns of `mart_source_coverage_day`, last 60 days
  - `app.app_pipeline_status(as_of timestamptz, last_ok_poll_at timestamptz, last_history_sync_ok_at timestamptz, last_dbt_run_ok_at timestamptz, last_dbt_run_github_run_id text)` (one row; poll = max `finished_at` where status `ok`; history sync = max `finished_at` where status in (`ok`, `partial`); dbt run = max `recorded_at` where status `ok` and not `seeded_fault`)
  - role `pm25_reader`: `select` on those five views, `usage` on schema `app`, nothing else.

- [ ] **Step 1: Write failing tests** (`tests/test_app_role.py`, `@pytest.mark.integration` and `@pytest.mark.needs_dbt`, on `pm25_test`; the fixture migrates, then runs `scripts/run_dbt.py ... -- seed` and a **full** `build` (a `--select app+` run builds children but never the mart/clean parents, which do not exist on a fresh CI database); no role password is ever set): `test_reader_role_is_least_privilege` (`has_schema_privilege('pm25_reader','app','usage')` true; `has_table_privilege(..., 'select')` true for the five app views and false for `raw.air4thai_history_hour`, `ref.station`, `ops.poll_log`, `clean.clean_station_hour`, `mart.mart_province_day`, `vault.decrypted_secrets`, `net.http_request_queue`, `cron.job` where those exist; `has_schema_privilege(..., 'create')` false on `app` and `public`; and, only when the owner is a superuser, `set role pm25_reader` selects from an app view and is refused on `ops.poll_log`), `test_reader_role_has_no_privilege_outside_app` (a sweep over `pg_class` joined to `pg_namespace`: zero relations outside `app`, `pg_catalog` and `information_schema` have `select` for the role), `test_pipeline_status_matches_dbt_freshness_filters` (seed a `partial` history sync, a failed poll newer than the last ok poll and a `seeded_fault` dbt run: the status row ignores the failed poll and the seeded run and counts the partial sync), `test_app_schema_has_no_station_level_columns` (no column named `station_id`, `station_name`, `lat`, `long` or `latitude`/`longitude` in `information_schema.columns` for schema `app`), `test_reader_role_has_timeout_and_connection_limit` (`pg_roles.rolconnlimit = 5`; `rolconfig` contains `statement_timeout=10s`), `test_migration_is_idempotent` (execute the text of `sql/005_app_reader_role.sql` twice directly: `apply_migrations` skips applied files, so applying it twice proves nothing; no error). dbt data tests in `app.yml`: `not_null` and `accepted_values` for `status` (`complete`, `partial`, `missing`, `archive`), the singular `app_province_day_unique` test for `(province, date_bkk, source)`.
- [ ] **Step 2:** FAIL. **Step 3: Implement.** `sql/005_app_reader_role.sql`: `do $$ ... create role pm25_reader nologin ... $$` guarded by `pg_roles`, `alter role pm25_reader set statement_timeout = '10s'`, `connection limit 5`, `create schema if not exists app`, `grant usage on schema app to pm25_reader`; no password, no `login`. dbt `app` models follow Interfaces; `+grants: {select: ['pm25_reader']}` on the folder; set the schema the way `clean`/`mart` are set in `dbt_project.yml` (check `generate_schema_name`). Check that `ci.yml` and `dbt-build.yml` apply migrations before dbt (the role must exist before the grant); fix the order if not.
- [ ] **Step 4:** tests PASS; on the local `pm25` DB only `python -m src.migrate`, `-- seed` and a full `-- build` (no integration tests there). The controller confirms `ci.yml` is green after the push. Record view row counts (counts only) in `docs/findings/dbt.md`.
- [ ] **Step 5: Commit** `feat: reader role and app views`.

### Task 3: App data layer and render logic (pure, tested)

**Files:**
- Create: `app/__init__.py`, `app/data.py`, `app/render.py`, `tests/test_app_data.py`, `tests/test_app_render.py`, `app/requirements.txt`, `docs/findings/app.md`
- Modify: `.gitignore` (`.streamlit/secrets.toml`), `requirements.txt` (streamlit, pyyaml pins), `src/db.py` and `scripts/run_dbt.py` (the shared TLS rule below), `tests/test_db.py`, `tests/test_run_dbt.py`

**Interfaces:**
- Consumes: the `app` views from Task 2.
- Produces:
  - `app/data.py`: `class AppDataError(Exception)` (message is only the exception type name); `connect_app(dsn: str | None = None) -> psycopg.Connection` (DSN from the argument, else env `APP_DB_URL`, else `st.secrets["APP_DB_URL"]` when running under Streamlit; for a remote host the connection is **forced** to `sslmode=verify-full` with `sslrootcert=certs/supabase-prod-ca-2021.crt` resolved from the repo root, overriding any `sslmode` in the pasted DSN; a local host stays as given); `load_province_day() -> pd.DataFrame`, `load_collection_day()`, `load_rejections_day()`, `load_source_coverage_day()`, `load_pipeline_status() -> pd.DataFrame` (one row). Any failure raises `AppDataError` with only the type name.
  - `app/render.py`: `STATUS_LABELS: dict[str, str]`; `badge(status: str, day_closed: bool) -> str` (open day gets `provisional`); `trust_text(row: pd.Series) -> str` (hours behind, stations used, source, in words); `latest_closed_day(df: pd.DataFrame) -> date | None`; `province_series(df: pd.DataFrame, province: str, days: int) -> pd.DataFrame` (one row per calendar day, missing days kept with `pm25_mean = NaN`); `province_chart_spec(series: pd.DataFrame) -> dict` (a Vega-Lite bar spec: one datum per calendar day with `date_bkk`, `pm25_mean` (null for a missing day) and `status`; missing days carry a visible `missing` marker and no bar value, so no line is drawn across a gap); `freshness_state(age_minutes: float | None, warn: float, error: float) -> str` (`fresh`/`late`/`stale`/`unknown`); `THRESHOLDS: dict[str, tuple[float, float]]` (`poll` 75/360 min, `history` 18/36 h in minutes, `dbt` 36 h warn, 72 h error in minutes); `ATTRIBUTION: str` (verbatim from Task 1).
  - `app/requirements.txt`: `streamlit`, `pandas`, `psycopg[binary]` pinned to the versions installed and tested (record them in `docs/findings/app.md`).

- [ ] **Step 1: Write failing tests:** `test_badge_marks_open_day_provisional`, `test_series_keeps_missing_days_as_gaps` (a 5-day range with 2 absent days returns 5 rows, the absent ones NaN, never 0), `test_trust_text_names_hours_and_stations`, `test_latest_closed_day_ignores_open_day`, `test_freshness_state_thresholds` (boundaries: equal to warn is `fresh`, above warn `late`, above error `stale`, `None` is `unknown`), `test_thresholds_match_dbt_sources` (the poll and history numbers equal those in `dbt/models/staging/sources.yml`, parsed with pyyaml), `test_province_chart_spec_has_a_row_per_day_and_null_for_missing`, `test_load_errors_expose_only_the_type` (a loader whose connection raises with a message containing a fake hostname raises `AppDataError` and the message does not contain it), `test_connect_app_forces_verify_full_for_remote` (a remote DSN with no sslmode, with `sslmode=require` and with `sslmode=disable` all end up `verify-full` with the cert path), `test_connect_app_local_host_unchanged`, and the shared TLS guard moved here from Task 6: `test_connect_kwargs_rejects_insecure_sslmode_for_remote_host` and `test_build_env_rejects_insecure_sslmode_for_remote_host` (`disable`, `allow`, `prefer` from a DSN or `PM25_SSLMODE` raise `DbError` for a remote host; local hosts unchanged).
- [ ] **Step 2:** FAIL. **Step 3: Implement** per Interfaces (the insecure-sslmode rule is one function in `src/db.py` used by `connect_kwargs`, `build_env` and `connect_app`); loaders use plain `select` on the five views and `pd.DataFrame(rows, columns=...)`; no ORM.
- [ ] **Step 4:** `pytest -m "not integration" -q` PASS. **Step 5: Commit** `feat: app data layer and render logic`.

### Task 4: The Streamlit page

**Files:**
- Create: `app/streamlit_app.py`, `.streamlit/config.toml` (`[browser] gatherUsageStats = false`, minimal theme), `certs/supabase-prod-ca-2021.crt` (copy of the user-supplied public root CA), `tests/test_app_smoke.py` (with an autouse fixture calling `st.cache_data.clear()` before and after each test, because the cache lives for the whole process)
- Modify: `README.md` (run-the-app line only; the full README is Task 7)

**Interfaces:**
- Consumes: `app.data` loaders, `app.render` helpers (Task 3).
- Produces: `app/streamlit_app.py` runnable with `streamlit run app/streamlit_app.py` (`APP_DB_URL` env pointing at local `pm25`: `postgresql://pm25:pm25@localhost:5433/pm25`, which needs the `app` views from Task 2).

Page content (decisions, not code):
- Header with a one-sentence question the app answers, the as-of time, and the attribution line (`ATTRIBUTION`). A "How far to trust a number" legend: `complete` (22+ hours behind), `partial` (12-21), `missing` (fewer than 12 valid hours: no number shown), `archive` (older yearly archive, no hour count), `provisional` (today, not closed).
- Tab 1, "Province PM2.5": a day picker (default `latest_closed_day`), a table sorted by `pm25_mean` descending with the badge and `trust_text`, missing provinces listed with a `missing` badge and no number; a province selector with the last 30 days bar chart from `province_chart_spec` (gaps stay gaps) and the badge per day.
- Tab 2, "Pipeline reliability": freshness tiles (`app_pipeline_status` with `freshness_state`, not cached more than 60 s; the stale dbt-run tile is the dead-build detector); charts per day for poll hit rate (`ok_polls / expected_polls`), history syncs, revisions (history and live), rejected rows by reason (live and history), source coverage (history-only / both / live-only share), stations reporting. A short plain-language "what this shows" line under each.
- Data caching: `st.cache_data(ttl=300)` for province and daily frames, `ttl=60` for pipeline status. Each section wraps its loader: on `AppDataError` that section shows one `st.error` with the type and a retry hint and the other sections still render; no traceback.

- [ ] **Step 1: Write failing tests** (`tests/test_app_smoke.py`, `AppTest.from_file`, loaders monkeypatched with small DataFrames, no DB, no network): `test_app_renders_both_tabs`, `test_app_shows_missing_badge_not_zero` (a province-day with status `missing` appears as `missing` and its value cell in the table frame is null, not `0`, `0.0` or `0.00`), `test_app_marks_open_day_provisional`, `test_app_survives_data_error` (a loader raising `AppDataError` yields an error element, no exception in `at.exception`, and no hostname-like text), `test_app_handles_empty_views` (all loaders return empty frames: the page renders a plain no-data message, no exception), `test_app_isolates_a_failed_section` (only `load_collection_day` raises: the province tab still shows its table), `test_app_shows_attribution`.
- [ ] **Step 2:** FAIL. **Step 3: Implement** the page per the content above; keep logic in `app/render.py`. Run it locally against `pm25` once and record in `docs/findings/app.md` what rendered (counts of provinces shown per status, no values).
- [ ] **Step 4:** tests PASS; `pytest -m "not integration" -q` PASS. **Step 5: Commit** `feat: streamlit app (province PM2.5 and reliability)`.

### Task 5: Deploy and verify (controller + user)

**Files:**
- Modify: `docs/findings/app.md`, `README.md` (live link, after the user confirms)

- [ ] **Step 1 (controller):** push; confirm CI green; dispatch `dbt-build` once (`gh workflow run dbt-build.yml`) so the migration creates `pm25_reader` and the `app` views exist on Supabase. Verify with the owner connection (counts and booleans only): `pg_roles` has `pm25_reader` NOLOGIN; `has_table_privilege('pm25_reader','app.app_province_day','select')` true; false for `ops.poll_log`, `raw.air4thai_history_hour`, `clean.clean_station_hour`, `vault.decrypted_secrets`, `net.http_request_queue`, `cron.job`; the `pg_class` sweep finds zero selectable relations outside `app`; record in `docs/findings/app.md`.
- [ ] **Step 2 (user, exact steps given by the controller):** in the Supabase SQL editor: `alter role pm25_reader login password '<a new password only you know>';`; read the pooler connection string for user `pm25_reader.<project-ref>`; on share.streamlit.io create the app from repo `Piink7878/th-pm25-pipeline`, branch `master`, main file `app/streamlit_app.py`, advanced setting Python 3.11, secrets `APP_DB_URL = "postgresql://..."`; send back only the public app URL and a screenshot saved to `docs/img/app.png` (no browser chrome or personal details).
- [ ] **Step 3 (controller):** open the URL with the web-fetch agent (HTTP 200 and the app shell); the user confirms both tabs show data; record URL, date and the user's confirmation in `docs/findings/app.md`. If the app cannot connect, the controller diagnoses from the error type only (pooler user form `pm25_reader.<ref>`, SSL file path, role password) and tells the user which one to check.
- [ ] **Step 4: Commit** `docs: app deployment record`.

### Task 6: Cleanup of the deferred minors (Haiku; first to cut)

**Files:**
- Modify: `src/ingest/history.py`, `scripts/record_dbt_run.py`, `dbt/models/clean/recon_live_vs_history.sql`, `dbt/models/clean/clean.yml`, `tests/test_history_sync.py`, `tests/test_record_dbt_run.py`

- [ ] **Step 1: Write failing tests:** `test_run_sync_marks_running_row_failed_on_base_exception` (m1; a `KeyboardInterrupt` from the fetch leaves the `history_sync_log` row `failed`, not `running`, then re-raises), `test_stations_requested_counts_only_requested_stations_when_capped` (m3), `test_stale_sources_json_is_ignored` (m8; `sources.json` older than `run_results.json` by more than 1 hour records no freshness), and dbt unit tests `unit_recon_tolerance_boundary_agrees` (a difference of exactly the tolerance agrees) and `unit_stg_history_ties_break_on_latest_sync_id` (T4m4).
- [ ] **Step 2:** FAIL. **Step 3: Implement:** `try/finally` marking the sync row; distinct requested stations; ignore a stale `sources.json`; `recon_live_vs_history.sql` uses `not exists` instead of `not in (select token ...)`.
- [ ] **Step 4:** `pytest -m "not integration" -q` PASS; integration tests on `pm25_test` PASS; `dbt build --select recon_live_vs_history+ stg_air4thai_history_hour+` PASS on `pm25_test`. **Step 5: Commit** `fix: deferred Part 3-4 minors`.

### Task 7: README, DECISIONS, operations calendar

**Files:**
- Modify: `README.md`, `docs/decisions.md`
- Create: `docs/findings/app.md` (if not yet), `docs/img/architecture.md` (mermaid source, also embedded in the README)

**Interfaces:**
- Consumes: terms verdict (Task 1), app URL and screenshot (Task 5), run IDs and queries from `docs/findings/*.md` and `sql/queries/reliability.sql`.

- [ ] **Step 1:** README top-to-bottom for a recruiter: one-sentence question and answer, the live app link and screenshot, a mermaid architecture diagram (pg_cron dispatch -> GitHub Actions -> ingest -> raw -> dbt clean/mart/app -> Streamlit), a CI badge, a headline-metrics table where **every number links to an Actions run ID or a query in the repo** (the 38 of 38 pg_cron slots, GitHub `schedule` 2 of 23, first incremental build run 51500885552, history sync run 51489998296, tests passed counts from `ops.dbt_run`, source coverage, revisions), "Run it locally" (fresh clone, one command path), the simulated-consumer statement, Limitations (history depth on one station, archive about 1.5 years, 24-hour-rolling live value used only for reconciliation, Air4Thai terms per `docs/findings/terms.md`, Community Cloud sleep, not a measure of sensor accuracy, hourly batch not real-time), and no personal details beyond the handle.
- [ ] **Step 2:** `docs/decisions.md`: the 5-6 headline decisions at the top (why Postgres; why pg_cron dispatch plus GitHub Actions and not Airflow, with the "what I would use at scale" line; why dbt as the gate; history as the hourly source and live as reconciliation; status thresholds 22/12 and the 96 h reprocess window; 60-day retention with guarded deletes), each two to four sentences with a link to its evidence; an **Operations calendar** table (2026-12-29 07:32 UTC leaf certificate: polls must fail cleanly, outcome recorded after; 2027-03-12 pinned intermediates expire; 2027-03-23 dispatch token expires and how to renew via Vault; revisit raw retention and clean growth before month 10 (about October 2027); history service terms). Reword every PENDING line that is no longer true.
- [ ] **Step 3: Lineage graph (spec section 11):** `scripts/dbt_lineage.py` writes a mermaid model graph from `dbt/target/manifest.json` into `docs/img/lineage.md` (models and sources only, no data); embed it in the README. Cut first if time slips.
- [ ] **Step 4: Verify:** a test `tests/test_docs_links.py` (non-integration) that every `docs/...` and `sql/...` path linked from `README.md` exists, and that `README.md` and every file under `docs/` contain no email pattern, no `postgres://`, no `supabase.co`/`supabase.com` host string and no `pooler` host. PASS. **Fresh clone (G7):** `git clone` the pushed repo into the scratchpad, create a venv, `pip install -r requirements.txt`, run `pytest -m "not integration" -q` and the documented local-run commands; record the result in `docs/findings/app.md`.
- [ ] **Step 5: Commit** `docs: README, decisions and operations calendar`.

### Task 8: Final whole-branch review and certificate outcome

- [ ] **Step 1 (controller):** Opus whole-branch review of Part 5 with the package; one fix wave; one scoped re-review; push; CI green.
- [ ] **Step 2 (controller, after 2026-12-29 07:32 UTC):** record the poll outcome around the certificate lapse in `docs/findings/ingest.md` and `docs/decisions.md` from `ops.poll_log` and Actions runs (counts and error types only), and clear that open item or restate it.
- [ ] **Step 3:** update the memory file and delete the plan workspace.

---

## Exit check (spec section 9, Part 5)
Live app link and screenshot in the README; an architecture diagram; 5-6 decisions with evidence; a Limitations section; every README metric linked to a run ID or query; fresh clone + documented commands run locally; the terms verdict recorded; the reader role verified least-privilege.
