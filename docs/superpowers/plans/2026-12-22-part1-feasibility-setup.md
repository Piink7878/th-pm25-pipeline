# Part 1: Feasibility Gate + Setup Implementation Plan (v2, after Opus review)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** In one day, prove or disprove that the data and free infrastructure work, record a go/no-go against thresholds fixed in advance, and leave a repo with local DB, CI and secret handling ready for Part 2.

**Architecture:** Probe scripts with tested helpers write evidence into `docs/findings/` and decisions into `docs/decisions.md`. Local dev DB is Docker Compose Postgres; cloud DB is Supabase; a manual GitHub Actions workflow tests runner reachability of Air4Thai. The riskiest check (runner reachability) runs first.

**Tech Stack:** Python 3.11+ [my call], requests, pandas, psycopg[binary], pytest, Postgres 16 (Docker), GitHub Actions, gitleaks.

**Spec:** `docs/superpowers/specs/2026-12-22-pm25-pipeline-design.md` (approved v2), section 9 Part 1 only.

## Global Constraints
- Free only; nothing that can bill silently; no card.
- Repo public, code only: `samples/` and `.env` gitignored; no raw data rows in `docs/findings/` (counts and field names only).
- Credentials only via env vars locally and GitHub Secrets in CI; error output must not print hostnames or URLs.
- README/DECISIONS in English. Store UTC; day = Asia/Bangkok.
- Nothing is "verified" without a command output or Actions run ID/URL in `docs/findings/`.
- Commits and pushes only with the user's OK (asked once at the start of the day, see Task 0).

## GO thresholds (fixed before any result is seen; all [my call])
| Gate | GO | WORKAROUND | NO-GO |
|---|---|---|---|
| (a) runner reaches live feed | 3 manual Actions runs at different hours each return a parseable payload with PM2.5 for >= 50% of stations listed, and the terms permit use | runner blocked: manual catch-up runs from the laptop, readiness story stated as weaker | terms forbid use, or no usable live source |
| (b) station-hour data | payload has station id + per-station timestamp; past hours can be re-fetched or are not needed | latest-only feed: hourly collection starts now; missed hours are unrecoverable and the README says so | no station id or no timestamp: pick another live source |
| (c) province mapping | >= 90% of stations map to a province (field or coordinate lookup) | boundary-file lookup added to Part 2 | < 50% mappable: reconsider topic grain (station-level instead of province) |
| (d) storage | measured estimate for all layers (raw+clean+mart) for the chosen window <= 50% of the 0.5 GB cap | shrink the backfill window | even 1 month exceeds 50%: switch to Neon or local-only storage |

## Review Focus
1. Feed returns a non-JSON page (even with HTTP 200) -> decide by body parse and expected keys, not by content-type header.
2. Runner blocked or timing out while the laptop works -> the Actions result decides (a).
3. Archive files in cp874/TIS-620 or UTF-8 with BOM; Thai headers garble.
4. Sentinel values (-1, 999, "-", empty) inside the PM2.5 column.
5. Most stations have null PM2.5 in the feed, or station ids repeat.
6. Secrets or hostnames leak in Actions logs or exception messages; gitleaks sees only the latest commit.

---

### Task 0: Day-start asks (user actions, one message)
- [ ] Ask the user, in one message, to: start Docker Desktop; create an empty public GitHub repo; sign up for Supabase (free, no card); and say whether commits and pushes are OK for this project. Record answers in `docs/decisions.md`.
- [ ] Verify `docker info --format '{{.ServerVersion}}'` prints a version.

### Task 1: Air4Thai probe, local then from a GitHub runner (go/no-go a, b)

**Files:**
- Create: `src/probe/air4thai.py`, `tests/test_probe_air4thai.py`, `tests/fixtures/air4thai_sample.json` (synthetic, same structure as the real response), `.github/workflows/probe-air4thai.yml` (`workflow_dispatch` only), `docs/findings/air4thai.md`, `.gitignore`, `requirements.txt`, `pytest.ini`

**Interfaces:**
- Produces: `fetch_live(url: str, timeout: int = 20) -> dict` raising `ProbeError` when the body is not JSON or lacks the expected stations list (status code alone and content-type are not trusted); `summarize(payload: dict) -> dict` returning `{"stations": int, "stations_with_pm25": int, "fields": list[str], "has_station_id": bool, "has_timestamp": bool, "province_mapped": int, "provinces": int}`.

- [ ] **Step 1:** Find the live endpoint on air4thai.pcd.go.th; record URL, date and terms of use in findings.
- [ ] **Step 2:** `git init`, add `.gitignore` (`.env`, `samples/`, `__pycache__/`, `.venv/`). Fetch the real response with curl into `samples/air4thai_live.json`; inspect its structure.
- [ ] **Step 3:** Write a synthetic fixture mirroring that structure (3 stations, one with null PM2.5). Write failing tests: `test_summarize_counts_usable_stations` (`stations == 3`, `stations_with_pm25 == 2`), `test_summarize_reports_missing_station_id`, `test_summarize_reports_timestamp_presence`, `test_fetch_live_rejects_html_body_even_with_200` (mocked), `test_fetch_live_accepts_json_labelled_text_html` (mocked).
- [ ] **Step 4:** Run -> FAIL. Implement both functions with `requests`. Run -> PASS.
- [ ] **Step 5:** Run against the real feed from the laptop; record counts, field names, whether a history/past-hour parameter exists and whether it works (no raw rows) in findings.
- [ ] **Step 6:** Write `probe-air4thai.yml` (checkout, setup Python, install, run `fetch_live` + `summarize`, print the summary; fail on `ProbeError`).
- [ ] **Step 7:** With the user's OK, push and trigger the workflow 3 times at different hours. Record each run's ID/URL, status, latency and summary in findings; evaluate gates (a) and (b) against the table.
- [ ] **Step 8:** Commit `feat: air4thai probe and runner reachability workflow`.

### Task 2: Local Postgres + CI with secret scan

**Files:**
- Create: `docker-compose.yml`, `.env.example`, `src/db.py`, `tests/test_env.py`, `.github/workflows/ci.yml`; Modify: `README.md` (skeleton)

**Interfaces:**
- Produces: `src/db.py: connect(url: str | None = None) -> psycopg.Connection` (reads `DATABASE_URL`, default `postgresql://pm25:pm25@localhost:5432/pm25`); on failure raises an error whose message contains no host or URL.

- [ ] **Step 1:** Write failing tests: `test_connect_returns_select_1`; `test_connect_error_hides_host` (bad URL with a distinctive host string; assert it is not in `str(exception)`); `test_gitignore_protects_secrets`.
- [ ] **Step 2:** Run -> FAIL. Implement `connect`, `docker-compose.yml` (Postgres 16, port 5432, named volume), `.env.example` (no real values). `docker compose up -d`; run -> PASS.
- [ ] **Step 3:** `ci.yml`: Postgres service container so DB tests run for real in CI; `pytest`; gitleaks step with `fetch-depth: 0` that fails on findings. Push (with OK) and confirm the CI run is green; record the run URL in `docs/decisions.md`.
- [ ] **Step 4:** Commit `chore: local postgres, CI with secret scan`.

### Task 3: Archive profiling (data.go.th) (go/no-go c input)

**Files:**
- Create: `src/probe/archive.py`, `tests/test_probe_archive.py`, `docs/findings/archive.md`

**Interfaces:**
- Produces: `profile_csv(path: str) -> dict` with `encoding: str`, `columns: list[str]`, `rows: int`, `date_range: tuple[str, str] | None`, `sentinel_candidates: dict[str, dict]` (counts of -1, 999, "-", "", 0 per column), `null_share: dict[str, float]`.

- [ ] **Step 1:** Write failing tests with synthetic CSVs in `tmp_path`: `test_profile_detects_cp874_thai_headers`, `test_profile_detects_utf8_bom`, `test_profile_flags_sentinels` (-1 and 999 appear in `sentinel_candidates`).
- [ ] **Step 2:** Run -> FAIL. Implement (try utf-8-sig, then cp874; pandas). Run -> PASS.
- [ ] **Step 3:** Download one file per candidate dataset into `samples/` (a partial file is enough for very large ones): hourly station archive 2554-2564, daily PM2.5 2564-2566, and look for anything newer than 2566. Record license/terms per dataset.
- [ ] **Step 4:** Profile each; write columns, units, years, sentinels, and whether a station->province field exists into `archive.md`; compute province mapping counts for gate (c) using the live feed from Task 1 plus the archive fields.
- [ ] **Step 5:** Commit `feat: archive profiler and findings`.

### Task 4: Storage measurement, Supabase connection, go/no-go record (gate d)

**Files:**
- Create: `docs/findings/storage.md`, `docs/decisions.md`; Modify: `.github/workflows/probe-air4thai.yml` (optional DB check step)

- [ ] **Step 1:** Load the real live sample and a real archive sample into a scratch table in local Postgres (JSONB raw). Measure `pg_total_relation_size` (table + indexes). Scale by rows for the candidate window (1 and 2 years); multiply by 3 for raw + clean + mart [my call]. Record method and numbers in `storage.md`. Gate (d).
- [ ] **Step 2:** User creates the Supabase project and gives the **Session pooler** connection string (free tier direct connection is IPv6-only and GitHub runners lack IPv6; to be confirmed here). Store as GitHub Secret `SUPABASE_DB_URL` and in local `.env`.
- [ ] **Step 3:** Verify `select 1` locally and from the workflow; confirm the Actions log shows no host or URL, and error output stays clean.
- [ ] **Step 4:** Write `docs/decisions.md`: gates (a)-(d) each GO / WORKAROUND / NO-GO with the evidence link or run URL, chosen backfill window, province-mapping source, sentinel list, any source dropped, terms of each source.
- [ ] **Step 5:** Commit `docs: part 1 findings and go/no-go decisions`.

---

## Exit check (from spec)
Go/no-go recorded in `docs/decisions.md` against the thresholds above; repo, CI skeleton and secrets handled; storage estimate measured.

## If Day 1 slips, cut in this order
Archive samples smaller; profiler tests trimmed to encoding + sentinels; Supabase DB check in Actions deferred to Part 2. Never cut: the runner probe, the thresholds, the secret scan.
