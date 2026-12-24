# Scheduling findings (Part 4, Task 6)

Counts and run IDs only. All times UTC unless marked BKK. Queries are in `sql/queries/reliability.sql`; the blocks marked `-- supabase only` or `-- needs dbt` need Supabase or a built mart.

## Measured baseline: GitHub `schedule` (investigation, 2026-12-22 19:52 to 2026-12-23 07:12)

- `ingest-live` cron `7,37 * * * *`: 23 slots from 20:07 to 07:07, 2 scheduled runs (about 9%). First scheduled run 51207160377 at least 14 min late; second run 51266067536 at least 21 min late. Each run started about 38 s after it was created, so the delay came before GitHub created the run.
- No declared GitHub Actions incident in the window. The cause is not established; it is recorded as the reason for the move to pg_cron.
- Manual runs (`workflow_dispatch`) are excluded from the hit rate and are marked as manual in every table.

## pg_cron dispatch (Supabase)

- Live ingest cutover: `ingest-live-dispatch` (`7,37 * * * *`) is live since 2026-12-23 13:37:00 UTC (1 s delay). Its first Actions run is 51345663393 (workflow_dispatch, success). From that slot on, live polls on `:07/:37` are pg_cron-dispatched. Its command is not copied here.
- History cutover: `ingest-history-dispatch` (`17 2,14 * * *`), created on the evening of 2026-12-23. First fired 2026-12-24 02:17:00 UTC (0.15 s after the minute), HTTP 204, Actions run 51489998296.
- Build cutover: `dbt-build-dispatch` (`30 3 * * *`), created on the evening of 2026-12-23. First fired 2026-12-24 03:30:00 UTC (0.14 s after the minute), HTTP 204, Actions run 51500885552 (success).
- Measured hit rate and the log check: see "Measurements" below.

### Scheduling order (why the times are what they are)

`ingest-history` runs at 02:17 UTC and the build at 03:30 UTC. So when the build runs, the 02:17 history sync has finished and yesterday (Bangkok) is closed with its history in place. The build at 03:30 is therefore the first build of the day that sees a complete history for the previous day. The second history sync (14:17 UTC) is the recovery path for any hour that the morning sync missed.

GitHub `schedule` is the backstop only: `dbt-build` at `30 9 * * *` (in `.github/workflows/dbt-build.yml`), `ingest-history` and `ingest-live` as before. A second build is idempotent.

### Job definitions (created by the user in the Supabase SQL editor; reference copy)

The assistant never sees the token. It lives only in Supabase Vault under the name `github_dispatch_token` (fine-grained, Actions read/write on this repository, expires 2027-03-23). The job body looks the secret up by name at run time, so the command text holds no secret.

```sql
select cron.schedule(
  'ingest-history-dispatch',
  '17 2,14 * * *',
  $$
  select net.http_post(
    url := 'https://api.github.com/repos/Piink7878/th-pm25-pipeline/actions/workflows/ingest-history.yml/dispatches',
    headers := jsonb_build_object(
      'Authorization', 'Bearer ' || (select decrypted_secret from vault.decrypted_secrets where name = 'github_dispatch_token'),
      'Accept', 'application/vnd.github+json',
      'Content-Type', 'application/json',
      'X-GitHub-Api-Version', '2022-11-28',
      'User-Agent', 'pm25-pipeline-dispatch'
    ),
    body := '{"ref":"master"}'::jsonb,
    timeout_milliseconds := 10000
  ) as request_id;
  $$
);

select cron.schedule(
  'dbt-build-dispatch',
  '30 3 * * *',
  $$
  select net.http_post(
    url := 'https://api.github.com/repos/Piink7878/th-pm25-pipeline/actions/workflows/dbt-build.yml/dispatches',
    headers := jsonb_build_object(
      'Authorization', 'Bearer ' || (select decrypted_secret from vault.decrypted_secrets where name = 'github_dispatch_token'),
      'Accept', 'application/vnd.github+json',
      'Content-Type', 'application/json',
      'X-GitHub-Api-Version', '2022-11-28',
      'User-Agent', 'pm25-pipeline-dispatch'
    ),
    body := '{"ref":"master"}'::jsonb,
    timeout_milliseconds := 10000
  ) as request_id;
  $$
);
```

A dispatch returns 204 and no run ID; the run ID is read from the Actions run list afterwards.

### Checks (booleans only; never select `cron.job.command`)

```sql
select jobname, schedule, active from cron.job;

select jobname, schedule, active,
       command like '%vault.decrypted_secrets%' as uses_vault,
       command ~ '(ghp_|github_pat_)' as has_literal
from cron.job;

select status, count(*) from cron.job_run_details
where start_time > now() - interval '1 day' group by 1;
```

If `has_literal` is `true` for any job, stop and tell the user to remove the literal and rotate the token.

### Token expiry

2027-03-23: rotate the token before it expires. Preferred: edit the secret `github_dispatch_token` in the Supabase Vault UI. The SQL form takes the secret id, and the new value is typed by the user in the SQL editor only (the editor keeps query history, which is why the UI is preferred):

```sql
select vault.update_secret((select id from vault.secrets where name = 'github_dispatch_token'), '<new value>');
```

An expired or rejected token does not stop the pg_cron jobs from showing success: `net.http_post` only queues the request, so `cron.job_run_details` still reports `succeeded` while GitHub returns 401. The check is the response status code (status codes only; the table keeps about 6 hours of responses):

```sql
select status_code, count(*) from net._http_response group by 1;
```

The in-data symptom is a shift in `polls_by_trigger_by_day` from `workflow_dispatch` to `schedule`, because only the GitHub backstops still fire. Any non-200/204 status code in the response check is a reason to stop and check the token.

## How to read the evidence queries

- `slot_hit_rate_by_day`: distinct 30-minute slots (BKK) with at least one ok live poll, out of 48 expected. Manual polls count, so compare with `polls_by_trigger_by_day`.
- `polls_by_trigger_by_day`: polls per trigger per BKK day. `trigger` NULL is a poll logged before the column existed or a manual run.
- `failed_and_stale_polls`: failed live polls, live polls still running after 10 min, history syncs still running after 30 min. Any non-zero `running_stale` needs a look at the Actions run.
- `history_syncs_by_day`: syncs per status, capped runs, request failures and inserted or conflicting rows.
- `history_revisions_by_day`: revisions stored per BKK day; `late_beyond_window` counts revisions stored more than 96 h after their hour.
- `live_revisions_by_day`: live revisions per BKK day.
- `source_coverage` (needs dbt): the daily coverage mart, one row per BKK day.
- `dbt_runs_by_day`: build outcomes per BKK day with the freshness status; `seeded_fault` rows are demo evidence only.
- `cron_runs_by_day` (supabase only): pg_cron runs per job per BKK day, by status, with `seconds_after_minute` (average and max). It is seconds past the minute of start, which wraps after 60 s (a 75 s delay reads as 15).
- `http_status_recent` (supabase only): pg_net response status codes, status code only. Read it with the `cron_runs_by_day` counts: a job that succeeded in pg_cron but got 401 here did not dispatch.

## Measurements

Window: 2026-12-23 13:37 UTC (first pg_cron `ingest-live` slot) to 2026-12-24 08:07 UTC. Counts only.

- pg_cron hit rate, `ingest-live-dispatch`: 38 of 38 slots (`:07` and `:37`) show `succeeded` in `cron.job_run_details`.
- GitHub side (`gh run list --workflow ingest-live.yml`): 38 runs with event `workflow_dispatch` and conclusion `success` in the same window, the first being 51345663393. The same window also has 4 runs with event `schedule` (GitHub backstop, all `success`). They add polls on top of the pg_cron ones, so 38 is the pg_cron hit count, not the total number of polls.
- `ops.poll_log.trigger` is NULL for polls logged before migration 003 reached Supabase (about 16:52 UTC on 2026-12-23). A count from `poll_log` alone therefore undercounts the early slots. That is a logging gap, not a missed slot. Use the pg_cron and GitHub counts above.
- Actions log check (grepped for the pooler host, `postgres://` and GitHub token patterns): 0 hits in the logs of the first pg_cron-dispatched history sync (51489998296), the first pg_cron-dispatched build (51500885552) and run 51345663393.
- Hour-of-day agreement: the share of agreeing hours dips to 88-90% for live hours around 17-22 UTC (figure from the 2026-12-23 22:22 UTC build). Reproduce with the `recon_agreement_by_hour` block in `sql/queries/reliability.sql` (needs dbt).

## Cutover log

- first history dispatch: 2026-12-24 02:17:00 UTC pg_cron `ingest-history-dispatch` (0.15 s after the minute), HTTP 204, Actions run 51489998296 (workflow_dispatch, success).
- first dbt-build dispatch: 2026-12-24 03:30:00 UTC pg_cron `dbt-build-dispatch` (0.14 s after the minute), HTTP 204, Actions run 51500885552 (success; first incremental clean build on Supabase: `INSERT 0 18126` in 3.77 s; 71 tests passed, 0 failed, 0 warned; freshness `pass`; retention step success). All 14 recorded dispatch responses up to 08:07 UTC were 204. Earlier manual Supabase build 51451678803 (22:22 UTC 2026-12-23) warned once, `recon_agreement_rate`: live and history agree on 92.2% of 3,284 pairs in the later build; the share dips to 88-90% for live hours around 17-22 UTC.
