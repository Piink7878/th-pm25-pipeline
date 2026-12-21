# Spec v2: Thai PM2.5 E2E Data Pipeline & Reliability Analytics

Status: v2, APPROVED by the user on 2026-12-22. Reviewed by a builder-check agent (v1) and an Opus hiring-manager review (v1 -> v2). Nothing is built; `d:\Project-data` is empty, not a git repo.
**[my call]** = assistant decision, not agreed by the user.

## 1. Intent
A student applying for Data Engineer internships at Thai tech companies needs one E2E portfolio project: ingest -> store -> transform -> quality gate -> schedule -> serve. Recruiters should see engineering judgment and checkable numbers in 60 seconds.

**Core question (consumer is simulated; the README says so):**
> A team needs per-province daily PM2.5 numbers every morning. How does the pipeline deliver usable numbers when station data is missing, duplicated, late or wrong, and how does it show consumers how far to trust each number?

Topic stays (Opus review: it is local, explainable, and December starts the burning season, so real spikes and gaps will appear). The change is the analytics layer: a **data-reliability view**, not a pollution map.

## 2. Goals
- G1. Province-day PM2.5 mart rebuilt on a real schedule with a status per row (`complete` / `partial` / `missing`) and the hours behind it.
- G2. Idempotent loads: re-running any hour/day/month changes nothing.
- G3. dbt tests are the quality gate; failures block the mart and are recorded.
- G4. Late data revises published days; revisions are logged and counted.
- G5. Public Streamlit app: (a) province-day PM2.5 with status badge, (b) reliability panel (freshness, completeness, rejections by reason, revisions, station uptime).
- G6. Every README metric links to a GitHub Actions run ID or a SQL query in the repo.
- G7. CI runs tests on each push; fresh clone + one command runs locally.

## 3. Non-goals
Forecasting/ML, streaming, a province map as the headline, Spark/Kafka, Airflow in the live path, any claim about sensor accuracy.

## 4. Anti-goals
Silent gap-filling; metrics without a run ID; seeded-fault results mixed with real results; tool-stacking the student cannot explain; calling an hourly batch "real-time" or "production-grade"; committed credentials or committed government data.

## 5. Constraints
- Time: 1 week; cut by the order in section 9.
- Free only, **no service that can bill silently**. No card required for the chosen stack.
- Machine: Windows 11, Docker Desktop + WSL2 present (engine currently stopped), ~31.7 GB RAM; laptop is off overnight, so schedules run in the cloud.
- Repo public, code only; credentials in GitHub Secrets; a secret-scan check in CI **[my call]**.
- README and DECISIONS in English (Thai labels in charts are fine) **[my call]**.
- Store UTC; "day" = Asia/Bangkok.

## 6. Data sources (none verified yet; Part 1 verifies)
| Source | Role | Unknown |
|---|---|---|
| Air4Thai (PCD) current service | live hourly | endpoint shape, history, terms, **reachable from GitHub runners outside Thailand?** |
| data.go.th PCD station archives and daily PM2.5 | backfill, limited to 1-2 years **[my call]** | format, columns, encoding, units, license, sentinel values |
Dropped for the 1-week scope: GISTDA comparison, weather join (listed as "future work").

## 7. Architecture (my recommendation, per Opus review)
```
GitHub Actions cron --> Python ingest --> Supabase Postgres: raw --> dbt: clean --> mart --> Streamlit Community Cloud
        (hourly)         (idempotent)        (JSONB)        (tests = gate)  (province-day)   (data + reliability panel)
Local dev: Docker Compose Postgres, same CLI commands as the cloud jobs.
```
- **Scheduler:** GitHub Actions cron (hourly ingest, daily build). Free for public repos; solves the laptop-off problem. Measure and report real cron delay (cron is best-effort). Scheduled workflows are disabled after 60 days without repo activity: note in README.
- **Storage:** Supabase free Postgres (no card). Free tier is ~0.5 GB: estimate stations x hours x columns in Part 1 before loading any archive; pauses after 7 idle days, hourly ingest keeps it active. Fallback: Neon free tier (limits to be checked).
- **Transform and gate:** dbt-core (models, tests, source freshness, generated docs/lineage). Replaces a hand-rolled gate; not both.
- **Serving:** Streamlit Community Cloud reading the mart. Fallback: Looker Studio.
- **Rejected:** BigQuery sandbox (tables expire after 60 days; dashboard would break; update/merge limits risk idempotency), AWS free tier and Cloudflare R2 (card required, silent-billing risk), Airflow live (second orchestrator = tool-stacking; mentioned in DECISIONS as "what I'd use at scale").

## 8. Rules (initial, tunable; all [my call])
- Keys: raw/clean unique on (station_id, hour_utc); mart on (province, date_bkk). Archive used for dates it covers, live feed after; overlapping hours are compared and logged, not averaged.
- Flags, never deletes: `out_of_range` (outside 0-1000), `negative_or_null`, `sentinel` (e.g. -1, 999, "-", found in Part 1 sampling), `stuck` (same value >= 12 hours), duplicates resolved by latest `ingested_at`.
- Station-day counts only with >= 12 valid hours. Province value = mean of station-day means. Hours behind a province-day = distinct hours with >= 1 valid station reading. Status: `complete` >= 22, `partial` 12-21, `missing` < 12.
- Reprocess last 3 days each run (window adjusted to lag measured in Part 2); revisions beyond the window logged as `late_beyond_window`.
- Provinces with no station are absent from the mart (documented).
- If the live feed never revises past hours, `revisions` is a labelled seeded-fault demo, reported separately from real metrics.
- "Ready" = timestamp of mart commit in a real scheduled run, with Actions queue delay reported alongside.

## 9. Delivery in 5 parts (each planned only when reached)
Per part: **plan -> agent review of plan -> user OK -> build -> verify -> agent review of result.**
| # | Part | Day | Exit check |
|---|------|-----|-----------|
| 1 | Feasibility gate + setup | 1 | Go/no-go recorded (see below); repo, CI skeleton, secrets handled; storage estimate done |
| 2 | Ingest + raw + backfill | 2-3 | Hourly Action writes raw; 1-2 yr backfill loaded; re-run changes nothing |
| 3 | dbt clean + mart + gate | 4 | Tests pass; gate blocks a seeded bad file; status rule tested |
| 4 | Scheduling, revisions, metrics capture | 5 | Daily build runs on schedule; revisions logged; metrics queryable with run IDs |
| 5 | Streamlit app + README + DECISIONS | 6-7 | Live link + screenshot; architecture diagram; 5-6 decisions; limitations section |

**Part 1 go/no-go (Day 1):** (a) a one-step Actions workflow can fetch the live Air4Thai feed from a GitHub runner; (b) the feed gives station-hour PM2.5 with a station id; (c) a station-to-province mapping exists or can be built; (d) the storage estimate fits the free tier. If (a) fails: scheduler changes (manual catch-up runs or another runner) and the readiness story is weakened, stated honestly. If (b) fails: choose another live source before anything else.

Cut order if time slips: archive shrinks to 1 year, partition/index benchmark, reliability panel extras, then dbt docs. Never cut idempotency tests or the quality gate.

## 10. Left to the builder
Table/column names, exact SQL and dbt layout, Streamlit layout, test details, chart style, province mapping source.

## 11. Evidence artifacts for the recruiter
Architecture diagram on top of README; live app link + screenshot; metrics table linking to Actions runs; dbt lineage graph; green CI badge; DECISIONS.md (why Postgres, why Actions not Airflow, status thresholds, reprocess window, source precedence); honest Limitations.

## 12. Risks
Air4Thai unreachable from runners or terms forbidding use; free-tier storage too small; cron delay or disabled schedule; thin real late-data story (mitigated by separate labelled seeded faults); scope vs 1 week.

## 13. Not verified
Air4Thai and data.go.th endpoints and terms; current Supabase/Neon/Streamlit free limits (Opus read pricing pages; the assistant has not rechecked).
