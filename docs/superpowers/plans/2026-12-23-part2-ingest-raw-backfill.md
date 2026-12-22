# Part 2: Ingest + Raw + Backfill Implementation Plan (v2, after Opus review)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Start collecting the live Air4Thai feed every 30 minutes into Supabase (raw layer, idempotent), load a 2-year nationwide daily archive as a typed station-day table, and log every poll so "we did not poll" is distinguishable from "the station did not report".

**Architecture:** A pure parser turns one feed payload into station-hour rows; a loader inserts them idempotently into `raw` and writes one `ops.poll_log` row per run; a scheduled GitHub Actions workflow runs the loader against Supabase. A separate archive parser melts the wide PCD daily CSVs into station-day rows loaded the same way. Plain SQL migrations create the schema; dbt (Part 3) reads from it.

**Tech Stack:** Python 3.11, requests (+ certifi), pandas, psycopg 3, pytest, Postgres 16 (local Docker, port 5433 via `PM25_DB_PORT`), Supabase Postgres (Session pooler), GitHub Actions.

**Spec:** `docs/superpowers/specs/2026-12-22-pm25-pipeline-design.md` (approved v2), section 9 Part 2, plus the rulings in `docs/decisions.md` (Part 1 go/no-go) and `docs/findings/*.md`.

## Global Constraints
- Free only; nothing that can bill silently; no card. Repo public, code only: `samples/` and `.env` gitignored, no downloaded government data and no raw data rows in docs or commits.
- Credentials only via env vars locally and GitHub Secrets in CI (`SUPABASE_DB_URL`); error output must never print hostnames, URLs or connection strings. Use `src.db.connect`. No python-dotenv: the controller exports variables in the shell.
- TLS verification stays on everywhere, never `verify=False`. The Air4Thai server omits its Let's Encrypt intermediate, so requests use a CA bundle made of certifi plus `certs/le-intermediates.pem` (Task 3).
- Store UTC (timezone-aware); "day" = Asia/Bangkok. Keys: raw/clean unique on `(station_id, hour_utc)`. Flags, never deletes (clean layer is Part 3).
- **Target safety (all CLIs):** `src.migrate`, `src.ingest.live`, `scripts/backfill_archive.py`, `scripts/db_summary.py` take `--target local|supabase`, default `local`. `local` requires `DATABASE_URL` to be set and fails with `DATABASE_URL is empty` if not (never fall back to `src.db.DEFAULT_URL`, which points at port 5432, another project's database). `supabase` requires `SUPABASE_DB_URL` and fails with `SUPABASE_DB_URL is empty`. Workflows pass `--target supabase` explicitly. Local DB: `PM25_DB_PORT=5433`, `DATABASE_URL=postgresql://pm25:pm25@localhost:5433/pm25`.
- Git identity is the preconfigured noreply identity; never pass `-c user.email/-c user.name`. Commit trailer: `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>`. Pushing is the controller's job.
- **Transactions:** `connect_target` and the `migrated_db` fixture set `conn.autocommit = True`; every write happens inside `with conn.transaction():` (no bare write statements), otherwise an implicit transaction swallows the later `with conn.transaction()` blocks as savepoints and a closed connection rolls everything back.
- **Scripts** run as `python scripts/x.py` must start with the `ROOT` + `sys.path.insert` header used in `scripts/measure_storage.py` so `import src...` works. DB tests carry `@pytest.mark.integration` (`pytest.ini` skips them by default; run with `-o addopts=""`).
- Storage design (decisions.md gate d): raw payload is trimmed (about 130 B JSON); archive is a typed station-day table with no JSONB raw copy; 6 months live data fits at about 181 MB. Raw retention (60 days) is a Part 4 job, not built here.
- Nothing is "verified" without a command output, row count or Actions run ID recorded in `docs/findings/ingest.md`.

## Decisions taken in this plan [my call, all tunable]
- **Poll every 30 min** (cron `7,37 * * * *`), not hourly: GitHub cron is best-effort and the feed is latest-only, so a skipped hour is lost for good. Rows dedupe on the station's own timestamp.
- **Raw keeps the first payload; conflicting later payloads are kept too.** `raw.air4thai_station_hour` is `ON CONFLICT DO NOTHING`; if the feed later returns a different payload for an existing station-hour, it is written to `raw.air4thai_revision` (idempotent) and counted `rows_conflicting`. This deviates from spec section 8 ("duplicates resolved by latest `ingested_at`"): Part 3 decides which version wins, and the deviation is recorded in `docs/decisions.md` (Task 7). It is the only revision signal a latest-only feed can give G4.
- **Station time is Asia/Bangkok** (`AQILast.date` `YYYY-MM-DD`, `AQILast.time` `HH:MM`, observed always `HH:00`); `hour_utc` = that instant floored to the hour, as timezone-aware UTC. Values arrive as strings and are stored as received. **`24:00` is rejected** (`bad_timestamp`), not normalised.
- **Rows with PM2.5 null/empty/sentinel are still stored** (flagging is Part 3; the live feed has `"-1"` for a few stations). Rows with a missing station id or an unparseable timestamp are **rejected and counted by reason**, never silently dropped, never failing the poll.
- **Province:** `ref.station.province_label` stores the last comma-separated segment of `areaEN`, whitespace collapsed (no case folding, no canonical list). Canonicalisation against 77 provinces is Part 3 (dbt seed).
- **Archive window: 2566 and 2567 (2023 and 2024).** The hole from 2025-01-01 to the first live hour is documented, not filled. Archive rows are daily, `station_id` normalised like the live ids; Part 3 gives them their own status value.
- **Archive date order is detected per file** (2564 is month-first, 2567 is day-first): see Task 5.
- **Database TLS:** `src/db.py` uses `sslmode=require` (encrypts, does not verify the server). Accepted for Part 2 and recorded in decisions; upgrading to `verify-full` with Supabase's CA is a Part 4 hardening item.

## Review Focus
1. Station timestamp missing, malformed or `24:00` -> row rejected with reason; the poll still succeeds. (Task 2)
2. Two polls in a row return the same station-hours (always true at 30 min) -> 0 inserts, no error; changed payload for an existing station-hour -> original kept, new payload stored once in the revision table, counted. (Task 3)
3. Feed unreachable, TLS failure or non-JSON -> `ops.poll_log` row `failed` with an error type, no host anywhere (also not in a traceback), non-zero exit, no partial raw rows. (Task 3)
4. Archive quirks: cp874 vs UTF-8, month-first (2564) and day-first (2567) dates, duplicated date, ~4,000 blank trailing rows, empty cells, code change `72T(เก่า)`/`72T(ใหม่)`. (Task 5)
5. Bangkok midnight boundary: `2026-12-22 00:00` BKK is `2026-12-21 17:00` UTC; `2026-12-21 23:00` BKK is `2026-12-21 16:00` UTC and belongs to BKK day 21 December. (Task 2)
6. Local test runs can never touch Supabase or the other project's port-5432 database; test fixtures that drop schemas refuse non-local hosts. (Task 1)

---

### Task 1: Schema, migrations, test isolation

**Files:**
- Create: `sql/001_init.sql`, `src/migrate.py`, `src/target.py`, `tests/conftest.py`, `tests/test_migrate.py`, `tests/test_target.py`

**Interfaces:**
- Produces `src/target.py: connect_target(target: str) -> psycopg.Connection` (`"local"` -> `DATABASE_URL`, `"supabase"` -> `SUPABASE_DB_URL`; empty/unset -> `SystemExit` with the exact messages in Global Constraints; uses `src.db.connect`; returns the connection with `autocommit = True`); `add_target_argument(parser: argparse.ArgumentParser) -> None` adds `--target` (choices `local`, `supabase`, default `local`).
- Produces `src/migrate.py: apply_migrations(conn: psycopg.Connection, directory: str | None = None) -> list[str]`: `directory` defaults to `<repo root>/sql` resolved from `Path(__file__)`. Before reading `ops.schema_version` it runs `create schema if not exists ops` and `create table if not exists ops.schema_version(...)`. As the very first statement it takes the session-level `select pg_advisory_lock(4242)` (two workflows may migrate at once; a transaction-level lock would be released at once under autocommit) and releases it with `select pg_advisory_unlock(4242)` in a `finally`; then it creates the schema/table above and applies each `NNN_*.sql` not yet recorded, in filename order, each in its own transaction, and returns the names applied this call (second call returns `[]`). `python -m src.migrate [--target ...]` prints only file names; its `main(argv=None) -> int` catches `Exception`, prints `failed: <TypeName>`, returns 1.
- Produces `tests/conftest.py` fixture `migrated_db`: connects with `DATABASE_URL`; sets `autocommit = True` and **refuses (pytest fails) unless the host is `localhost`/`127.0.0.1`/`::1` and `current_database() = 'pm25'`**; runs `drop schema if exists raw, ref, ops cascade`, then `apply_migrations`, and yields the connection. Note: this drop also removes dbt's `staging` views built on these tables; run dbt after any integration test run.
- Tables created by `001_init.sql` (all `create ... if not exists`; schemas `raw`, `ref`, `ops`):
  - `raw.air4thai_station_hour(station_id text not null, hour_utc timestamptz not null, payload jsonb not null, ingested_at timestamptz not null default now(), poll_id bigint not null, primary key (station_id, hour_utc))`
  - `raw.air4thai_revision(station_id text not null, hour_utc timestamptz not null, payload jsonb not null, poll_id bigint not null, ingested_at timestamptz not null default now(), primary key (station_id, hour_utc, payload))`
  - `raw.archive_station_day(station_id text not null, date_bkk date not null, pm25 real, source text not null default 'pcd_daily_archive', source_file text not null, loaded_at timestamptz not null default now(), primary key (station_id, date_bkk))`
  - `ref.station(station_id text primary key, name_th text, name_en text, area_en text, province_label text, lat double precision, lon double precision, station_type text, first_seen_at timestamptz not null, last_seen_at timestamptz not null)`
  - `ops.poll_log(poll_id bigserial primary key, started_at timestamptz not null default now(), finished_at timestamptz, status text not null check (status in ('running','ok','failed')), error_type text, github_run_id text, stations_in_payload int, rows_inserted int, rows_existing int, rows_conflicting int, rows_rejected int, rejected_by_reason jsonb, feed_max_hour_utc timestamptz)`
  - `ops.schema_version(filename text primary key, applied_at timestamptz not null default now())`

- [ ] **Step 1: Write failing tests:** `tests/test_target.py` (no DB): `test_local_target_requires_database_url` (env unset -> `SystemExit` containing `DATABASE_URL is empty`), `test_supabase_target_requires_secret` (`SUPABASE_DB_URL is empty`), `test_target_never_falls_back_to_default_url`. `tests/test_migrate.py` (integration, uses `migrated_db`): `test_apply_migrations_creates_tables` (all six tables in `information_schema.tables`), `test_apply_migrations_is_idempotent` (second call `[]`), `test_raw_primary_key_rejects_duplicate_station_hour` (`psycopg.errors.UniqueViolation`), `test_migrate_cli_failure_prints_type_only` (`capsys`; unreachable DSN with host `zz-fake.invalid`; output contains `failed:` and not `zz-fake.invalid`).
- [ ] **Step 2: Run** `pytest -o addopts="" tests/test_target.py tests/test_migrate.py` -> FAIL (modules missing).
- [ ] **Step 3: Implement** `src/target.py`, `src/migrate.py`, `sql/001_init.sql`, `tests/conftest.py` per the Interfaces.
- [ ] **Step 4: Run** the tests -> PASS; run `python -m src.migrate` twice with `DATABASE_URL` on 5433 (second prints nothing applied). Note in the task report that running the integration tests wipes the local `raw/ref/ops` schemas, so real-feed local runs (Tasks 3, 6) must come after the test runs.
- [ ] **Step 5: Commit** `feat: schema, migrations and target safety`.

### Task 2: Live feed parser (pure functions)

**Files:**
- Create: `src/ingest/__init__.py`, `src/ingest/air4thai_parse.py`, `tests/test_air4thai_parse.py`
- Reuse: `tests/fixtures/air4thai_sample.json` (synthetic; extend it with extra synthetic stations if a case needs one, never real rows)

**Interfaces:**
- Produces in `src/ingest/air4thai_parse.py`:
  - `@dataclass(frozen=True) class StationHour: station_id: str; hour_utc: datetime; payload: dict`. `hour_utc` is timezone-aware UTC. `payload` holds exactly these keys: `station_id` (normalised: stripped, lowercased), `date`, `time`, `pm25`, `aqi`, `color_id` where `pm25`, `aqi`, `color_id` come from `AQILast.PM25.value`, `.aqi`, `.color_id` (strings as received; all three `None` if the `PM25` block is null or missing).
  - `@dataclass(frozen=True) class StationRef: station_id: str; name_th: str | None; name_en: str | None; area_en: str | None; province_label: str | None; lat: float | None; lon: float | None; station_type: str | None` (`province_label` = last comma-separated segment of `areaEN`, whitespace collapsed; `lat`/`lon` from `lat`/`long`).
  - `@dataclass class ParsedPoll: hours: list[StationHour]; stations: list[StationRef]; rejected: dict[str, int]; duplicates_in_payload: int; feed_max_hour_utc: datetime | None`. `rejected` holds only the reasons `no_station_id` and `bad_timestamp`; `rows_rejected` downstream = sum of `rejected`. A duplicate station id within one payload keeps the last occurrence and increments `duplicates_in_payload` (not part of `rejected`).
  - `parse_payload(payload: dict) -> ParsedPoll`.

- [ ] **Step 1: Write failing tests:** `test_hour_utc_converts_bangkok_to_utc` (`2026-12-22` `03:00` -> `2026-12-21T20:00:00+00:00`, tz-aware); `test_bangkok_midnight_boundary` (`2026-12-22` `00:00` -> `2026-12-21T17:00:00+00:00`; `2026-12-21` `23:00` -> `2026-12-21T16:00:00+00:00`); `test_minutes_are_floored_to_the_hour` (`03:40` -> BKK hour `03:00`); `test_missing_station_id_is_rejected_not_fatal` (`rejected == {"no_station_id": 1, ...}`); `test_24_00_garbage_and_missing_date_are_bad_timestamp` (`24:00`, `""`, `"abc"`, missing `date`); `test_null_pm25_block_keeps_row_with_none_values` (`pm25`, `aqi`, `color_id` all `None`); `test_sentinel_pm25_string_is_kept_verbatim` (`"-1"` stays `"-1"`); `test_station_id_is_normalised_in_row_and_payload`; `test_duplicate_station_in_payload_last_wins_and_counted` (`duplicates_in_payload == 1`, not in `rejected`); `test_payload_has_exactly_six_keys`; `test_province_label_is_last_area_en_segment_whitespace_collapsed` (`"Mueang,  Lamphun"` -> `"Lamphun"`; `"Bangkok"` -> `"Bangkok"`; `"Chon buri"` stays `"Chon buri"`); `test_feed_max_hour_utc_is_latest_row_hour`.
- [ ] **Step 2: Run** `pytest tests/test_air4thai_parse.py` -> FAIL.
- [ ] **Step 3: Implement** `parse_payload` per the Interfaces, using `zoneinfo.ZoneInfo("Asia/Bangkok")`.
- [ ] **Step 4: Run** the tests -> PASS. Run once on the real sample (a local command, output not committed) and note `stations`, `hours`, `rejected`, `duplicates_in_payload` counts in the task report (expected: 182 stations, no rejects, as observed in Part 1).
- [ ] **Step 5: Commit** `feat: air4thai payload parser`.

### Task 3: Live loader, CA bundle, CLI (idempotent, with poll log)

**Files:**
- Create: `src/tls.py`, `src/ingest/live.py`, `tests/test_tls.py`, `tests/test_ingest_live.py`
- Modify (mandatory): `src/probe/air4thai.py`, `tests/test_probe_air4thai.py`

**Interfaces:**
- Consumes: `parse_payload`, `ParsedPoll`, `StationHour`, `StationRef` (Task 2); `apply_migrations`, `connect_target`, `add_target_argument`, table definitions (Task 1); `src.db.connect`, `fetch_live`, `ProbeError` (Part 1).
- Produces:
  - `fetch_live(url: str, timeout: int = 20, verify: str | bool = True) -> dict`: `verify` is passed through to `requests.get`.
  - `src/tls.py: ca_bundle() -> str`: writes a **fresh** temp file containing certifi's bundle plus `certs/le-intermediates.pem` (resolved from the repo root via `Path(__file__)`, not the current directory) and returns its path. `certifi` is pinned in `requirements.txt`.
  - `src/ingest/live.py: run_once(conn: psycopg.Connection, fetch: Callable[[], dict], github_run_id: str | None = None) -> PollResult`, `PollResult` dataclass with `poll_id: int, status: str, stations_in_payload: int, rows_inserted: int, rows_existing: int, rows_conflicting: int, rows_rejected: int, rejected_by_reason: dict[str, int], feed_max_hour_utc: datetime | None`. Timestamps use the database's `now()`; there is no `now` parameter. Design (fixed):
    1. `with conn.transaction():` insert the `running` `ops.poll_log` row (`RETURNING poll_id`).
    2. Call `fetch()` and `parse_payload()`.
    3. One `with conn.transaction():` block: `INSERT INTO raw.air4thai_station_hour (station_id, hour_utc, payload, poll_id) SELECT * FROM unnest(%s::text[], %s::timestamptz[], %s::jsonb[], %s::bigint[]) ON CONFLICT (station_id, hour_utc) DO NOTHING RETURNING station_id, hour_utc` (rows returned = `rows_inserted`); select the stored payloads for the other keys, equal jsonb -> `rows_existing`, different -> `rows_conflicting` and insert the new payload into `raw.air4thai_revision` with `ON CONFLICT DO NOTHING`; upsert `ref.station` (all descriptive columns take the latest value and `last_seen_at` updates; `first_seen_at` is kept); update the poll row to `ok` with the counts. Invariant (asserted in tests): `rows_inserted + rows_existing + rows_conflicting == len(parsed.hours)`.
    4. On any exception: `conn.rollback()`, then `with conn.transaction():` write `failed` + `error_type = type(exc).__name__` (and `finished_at`), then re-raise.
  - `main(argv: list[str] | None = None) -> int` in `src/ingest/live.py`: `--target` (Task 1 helper), reads `GITHUB_RUN_ID`, fetches with `fetch_live(URL, verify=ca_bundle())`, calls `run_once`, prints one summary line of counts, returns 0; catches `Exception`, prints only `failed: <TypeName>`, returns 1 (no traceback, no message text). `python -m src.ingest.live` calls `sys.exit(main())`.
  - `rows_conflicting` repeats on every poll while the feed keeps returning the same revised payload; G4 revision counts come from `raw.air4thai_revision` rows, not from summing `rows_conflicting`.
  - Known limits, to be written into `docs/findings/ingest.md` (Task 4): if `connect()` itself fails there is no `poll_log` row (the failed Actions run is the record); a job killed by `timeout-minutes` leaves a `running` row, which Part 4 metrics treat as failed when older than 10 minutes.

- [ ] **Step 1: Write failing tests:**
  - `tests/test_tls.py`: `test_ca_bundle_contains_certifi_and_pinned_certs` (certificate count = certifi's + the pinned file's), `test_ca_bundle_returns_fresh_file_each_call`.
  - `tests/test_probe_air4thai.py` (add): `test_fetch_live_passes_verify_to_requests` (mock `requests.get`; assert the `verify` keyword).
  - `tests/test_ingest_live.py` (integration, `migrated_db`, `fetch` stub returning the synthetic fixture): `test_first_run_inserts_rows_and_logs_ok`; `test_second_identical_run_inserts_nothing` (`rows_inserted == 0`, `rows_existing == n`, an `md5` over the ordered raw table is identical before and after); `test_changed_payload_is_counted_conflicting_original_kept_and_revision_stored_once` (also run twice: revision table still one row); `test_counts_add_up_to_hours`; `test_failed_fetch_logs_failed_row_and_inserts_nothing` (`ProbeError`; poll row `failed`, `error_type == 'ProbeError'`, raw count 0, exception re-raised); `test_rejected_rows_counted_by_reason_and_poll_ok`; `test_ref_station_keeps_first_seen_at_on_second_run`; `test_main_failure_prints_type_only` (`capsys`; monkeypatch `src.ingest.live.fetch_live`; fetch stub raises `requests.ConnectionError("host=zz-fake.invalid")`; the string `zz-fake.invalid` appears neither in captured output nor in any `poll_log` column; return code 1).
- [ ] **Step 2: Run** `pytest -o addopts="" tests/test_tls.py tests/test_probe_air4thai.py tests/test_ingest_live.py` -> FAIL.
- [ ] **Step 3: Implement** per the Interfaces.
- [ ] **Step 4: Run** the tests -> PASS (full suite too). **Then** (after the tests, since they wipe the local schemas) run `python -m src.migrate` and `python -m src.ingest.live` against the **local** DB with the **real** feed twice; record both summary lines (counts only) in the report. The second run must show `rows_inserted` 0 or only newly reported hours.
- [ ] **Step 5: Commit** `feat: idempotent live ingest with poll log`.

### Task 4: Scheduled workflow, first deployment to Supabase, certificate rule (starts the clock)

**Files:**
- Create: `.github/workflows/ingest-live.yml`, `scripts/db_summary.py`, `docs/findings/ingest.md`
- Modify: `README.md` (one short "Data collection" paragraph: latest-only feed, 30-minute polling, hours missed are unrecoverable, scheduled workflows pause after 60 days of repo inactivity)

**Interfaces:**
- Consumes: `python -m src.migrate`, `python -m src.ingest.live`, `connect_target` (Tasks 1, 3).
- Produces: `scripts/db_summary.py [--target ...]` prints aggregates only: row counts per raw table, `min/max hour_utc`, distinct stations, last 5 `ops.poll_log` rows (status, counts, `error_type` only), total database size in bytes.

- [ ] **Step 1:** Write `ingest-live.yml`: triggers `schedule: cron '7,37 * * * *'` and `workflow_dispatch`; `concurrency: group: ingest-live, cancel-in-progress: false`; `permissions: contents: read`; `timeout-minutes: 5`; steps: checkout, setup Python 3.11 with pip cache, `pip install -r requirements.txt`, `python -m src.migrate --target supabase`, `python -m src.ingest.live --target supabase` (env `SUPABASE_DB_URL` from the secret, `GITHUB_RUN_ID`), then `python scripts/db_summary.py --target supabase` (`if: always()`). No step prints the secret, host or URL.
- [ ] **Step 2: Test locally:** with the local DB (after the Task 3 runs), run `python scripts/db_summary.py` and confirm counts-only output.
- [ ] **Step 3 (controller):** push, trigger the workflow once with `workflow_dispatch`, confirm success and that the log contains no host/URL (grep the log for `pooler.supabase.com`, the project ref and the database user name -> 0 hits; the words `supabase` and `SUPABASE_DB_URL` legitimately appear in the log from `--target supabase` and the env name). Wait for the next two scheduled runs; record all run IDs, `rows_inserted/existing/conflicting` per run, and the measured scheduling delay (scheduled time vs `started_at`) in `docs/findings/ingest.md`. The second scheduled run must insert only newly reported station-hours.
- [ ] **Step 4 (controller):** the server's leaf certificate expires 2026-12-29 07:32 UTC. The user approved this rule on 2026-12-23: record it in `docs/decisions.md`: "if the leaf lapses, polls fail cleanly and the gap is reported; verification is never disabled; check daily; refresh the bundle if the new chain uses another intermediate". Note about 48 failure emails a day while it lasts. Record collection start time, observed cron delay, and the known limits listed in Task 3.
- [ ] **Step 5: Commit** `feat: scheduled live ingest workflow and summary`.

### Task 5: Archive parser (pure function)

**Files:**
- Create: `src/ingest/archive_parse.py`, `tests/test_archive_parse.py`
- Modify: `src/probe/archive.py` (make `_read_text` public as `read_text`, keep behaviour; update its callers/tests)

**Interfaces:**
- Consumes: `src.probe.archive.read_text(path) -> tuple[str, str, bool]` (text, encoding, has_bom; the existing private `_read_text` made public, and update `scripts/archive_station_join.py`, which already unpacks three values) from Part 1.
- Produces:
  - `@dataclass(frozen=True) class StationDay: station_id: str; date_bkk: date; pm25: float`
  - `@dataclass class ParsedArchive: days: list[StationDay]; encoding: str; date_order: str  # "MDY" or "DMY"; rows_read: int; blank_rows: int; duplicate_dates: int; code_merge_conflicts: int; non_numeric_cells: int; out_of_range_cells: int`. `rows_read` = rows with a non-empty `Date` (365 for 2564, 366 for 2567).
  - `parse_archive_csv(path: str, year_be: int) -> ParsedArchive`: wide format (`Date` plus one column per station code) melted to long; empty cells produce no row. **Date order is detected per file:** a format (`MDY` = `%m/%d/%Y`, `DMY` = `%d/%m/%Y`; 4-digit years, no zero padding in the samples) qualifies only if every non-blank date parses and falls in CE year `year_be - 543`; use it if exactly one qualifies, otherwise raise `ValueError("ambiguous or wrong-year dates")`. `station_id` normalised (strip, lowercase, drop `(เก่า)`/`(ใหม่)` suffix and merge the pair, newer non-null wins, disagreement counted in `code_merge_conflicts`). A repeated date keeps the first occurrence (`duplicate_dates`). Empty `Date` -> `blank_rows`. Non-numeric cells skipped and counted. Values outside 0..1000 are **kept** but counted in `out_of_range_cells`.

- [ ] **Step 1: Write failing tests** with synthetic CSVs in `tmp_path` (cp874 via `.encode("cp874")`, and UTF-8 with/without BOM): `test_melts_wide_to_long_and_skips_empty_cells`; `test_cp874_thai_headers_parse`; `test_date_order_detected_per_file` (one `12/31/2024`-style MDY file for year 2567 and one `31/12/2024`-style DMY file, both parse to the right dates); `test_ambiguous_or_wrong_year_dates_raise` (all dates ≤ 12/≤ 12 in both parts, or dates in another year -> `ValueError`); `test_duplicate_date_keeps_first_and_counts`; `test_blank_trailing_rows_counted_not_emitted` (2000 blank rows); `test_old_new_columns_merge_with_new_winning_and_conflicts_counted`; `test_station_ids_lowercased_and_trimmed`; `test_non_numeric_cell_skipped_and_counted` (`"-"`, `"N/A"`); `test_negative_and_over_1000_kept_but_counted_out_of_range`; `test_utf8_with_and_without_bom_parse`.
- [ ] **Step 2: Run** `pytest tests/test_archive_parse.py tests/test_probe_archive.py` -> FAIL.
- [ ] **Step 3: Implement** with pandas (`dtype=str`, explicit numeric conversion), using `read_text`.
- [ ] **Step 4: Run** the tests -> PASS. Then run it on `samples/pcd_bma_pm25_daily_2564.csv` (year 2564) and `samples/pcd_bma_pm25_daily_2567.csv` (year 2567); record `date_order`, `rows_read`, `blank_rows`, `duplicate_dates`, `code_merge_conflicts`, `out_of_range_cells` counts in the task report (expected `MDY`/365 and `DMY`/366; if the result differs from `docs/findings/archive.md`, say so). Note: the 2566 file is parsed in Task 6.
- [ ] **Step 5: Commit** `feat: pcd daily archive parser`.

### Task 6: Archive backfill loader (2566 and 2567) and run

**Files:**
- Create: `src/ingest/archive_load.py`, `scripts/backfill_archive.py`, `tests/test_archive_load.py`, `tests/test_backfill_script.py`
- Modify: `docs/findings/ingest.md`

**Interfaces:**
- Consumes: `parse_archive_csv`, `ParsedArchive` (Task 5); `raw.archive_station_day`; `connect_target` and `add_target_argument` (Task 1).
- Produces:
  - `src/ingest/archive_load.py: load_archive(conn, parsed: ParsedArchive, source_file: str) -> dict[str, int]` returning `{"inserted", "updated", "unchanged"}`, using `INSERT INTO raw.archive_station_day (...) SELECT ... FROM unnest(%s::text[], %s::date[], %s::real[]) ON CONFLICT (station_id, date_bkk) DO UPDATE SET pm25 = excluded.pm25, loaded_at = now() WHERE raw.archive_station_day.pm25 IS DISTINCT FROM excluded.pm25 RETURNING (xmax = 0) AS inserted`: `inserted` = rows returned with `inserted` true, `updated` = other returned rows, `unchanged` = rows sent minus rows returned. The archive is the source of record: a corrected upstream value updates and is counted.
  - `scripts/backfill_archive.py`: `pick_resource(package: dict, year_be: int) -> str` (pure): returns the URL of the single CSV resource whose URL or name contains `str(year_be - 543)` or `str(year_be)` (PCD file names carry the CE year, e.g. `pm2.52024.csv`); zero matches -> `ValueError("NOT FOUND <year>")`; more than one -> `ValueError("ambiguous <year>")`. `main(argv=None) -> int` with `--years 2566 2567` and `--target`: fetches `https://data.go.th/api/3/action/package_show?id=78495048-ce78-4b53-b6b9-63610fc9e841` with `requests` (default TLS verification), downloads each file into `samples/archive/` (gitignored; never executed), calls `parse_archive_csv(path, year_be)` and `load_archive`, prints counts only, returns 1 with `failed: <TypeName>` on any exception or `NOT FOUND`.

- [ ] **Step 1: Write failing tests:** `tests/test_archive_load.py` (integration, `migrated_db`): `test_load_inserts_then_second_run_changes_nothing` (`inserted == n`, then `{"inserted": 0, "updated": 0, "unchanged": n}`, `md5` over ordered rows identical); `test_corrected_value_is_updated_and_counted`; `test_out_of_range_value_is_stored_not_dropped`. Pure tests (no DB, in `tests/test_backfill_script.py`): `test_pick_resource_matches_ce_year_in_url`, `test_pick_resource_not_found_raises`, `test_pick_resource_ambiguous_raises` (synthetic package dicts).
- [ ] **Step 2: Run** `pytest -o addopts="" tests/test_archive_load.py tests/test_backfill_script.py` -> FAIL. **Step 3: Implement.** **Step 4: Run** -> PASS.
- [ ] **Step 5 (implementer, local DB, after the tests):** run `python scripts/backfill_archive.py --years 2566 2567` twice against local; record per-year counts (inserted/unchanged), date order detected for 2566 (never profiled before: say plainly if its layout differs and stop with `BLOCKED` if the parser cannot handle it), and `pg_total_relation_size('raw.archive_station_day')`.
- [ ] **Step 6 (controller, Supabase):** export `SUPABASE_DB_URL` in the shell and run `python scripts/backfill_archive.py --years 2566 2567 --target supabase` twice; record counts; run 2 must be all `unchanged`. If 2566 is missing or unusable, decide in `docs/decisions.md` (use 2565, or accept one year). Record per year `days`, distinct stations, min/max date; units remain unverified (assumed µg/m³).
- [ ] **Step 7: Commit** `feat: archive backfill loader and run`.

### Task 7: Part 2 exit evidence and decisions

**Files:**
- Modify: `docs/decisions.md`, `docs/findings/ingest.md`, `README.md`

- [ ] **Step 1:** Measure with `python scripts/db_summary.py --target supabase` after at least 4 scheduled polls. Also check whether `AQILast.PM25.value` is an hourly reading or a 24-hour rolling value (compare consecutive hours for the same stations in the collected rows, and look for a label on the Air4Thai site); record the answer in `docs/decisions.md`, because the stuck rule and station-day means in Part 3 assume hourly readings. Measure: rows, distinct stations, database size in bytes and % of the 0.5 GB cap, observed bytes per raw row vs the 282.8 B estimate in `docs/findings/storage.md` (mismatch above 25% is a finding).
- [ ] **Step 2: Exit check, "re-run changes nothing".** The proof is the stub tests (`md5` over the table before and after, Tasks 3 and 6). On Supabase, additionally cite the second archive run (all `unchanged`, query output) and two back-to-back live polls (`rows_existing` high, `rows_inserted` only for newly reported hours), with Actions run IDs for the live ones.
- [ ] **Step 3:** Update `docs/decisions.md`: Part 2 results; the revision-table deviation from spec section 8; archive window and the 2025 gap; archive units unverified; terms of use still unknown (blocks Part 5); G2 re-scope (replay from the clean layer; raw retained 60 days, built in Part 4); `sslmode=require` accepted, `verify-full` in Part 4; open items for Part 3 (flags for `"-1"`/empty/non-numeric strings, archive status value `archive`, province canonicalisation seed, MOBILE stations via `ref.station.station_type`); the certificate-expiry outcome if 2026-12-29 has passed.
- [ ] **Step 4:** Update the README "Data collection" paragraph with real numbers and run links. No claims without a run ID or query.
- [ ] **Step 5: Commit** `docs: part 2 results and decisions`.

---

## Exit check (from spec section 9, Part 2)
A scheduled Action (every 30 minutes) writes raw to Supabase; 2 years of nationwide daily archive loaded; re-running any ingest changes nothing; every number is backed by a run ID or query.

## If the day slips, cut in this order
Archive to 1 year (2567 only); `scripts/db_summary.py` extras; README polish. Never cut: the scheduled collector (every missed hour is lost), idempotency tests, the poll log, TLS verification, the `--target` safety.
