# Scheduling findings (Part 4, Task 6)

Counts and run IDs only. All times UTC unless marked BKK. Queries are in `sql/queries/reliability.sql`; the blocks marked `-- supabase only` or `-- needs dbt` need Supabase or a built mart.

## Measured baseline: GitHub `schedule` (investigation, 2026-12-22 19:52 to 2026-12-23 07:12)

- `ingest-live` cron `7,37 * * * *`: 23 slots from 20:07 to 07:07, 2 scheduled runs (about 9%). First scheduled run 51207160377 at least 14 min late; second run 51266067536 at least 21 min late. Each run started about 38 s after it was created, so the delay came before GitHub created the run.
- No declared GitHub Actions incident in the window. The cause is not established; it is recorded as the reason for the move to pg_cron.
- Manual runs (`workflow_dispatch`) are excluded from the hit rate and are marked as manual in every table.

## pg_cron dispatch (Supabase)

- `ingest-live-dispatch` (`7,37 * * * *`) is already live. Its first slot was 13:37:00 UTC with a 1 s delay. Its command is not copied here.
- Cutover time: PENDING. It is recorded in `docs/decisions.md` after the user creates the two jobs below. Before the cutover, polls on `:07/:37` are GitHub-scheduled; after it, they are pg_cron-dispatched.
- Actions run ID of the first pg_cron dispatch: PENDING.

### Scheduling order (why the times are what they are)

`ingest-history` runs at 02:17 UTC and the build at 03:30 UTC. So when the build runs, the 02:17 history sync has finished and yesterday (Bangkok) is closed with its history in place. The build at 03:30 is therefore the first build of the day that sees a complete history for the previous day. The second history sync (14:17 UTC) is the recovery path for any hour that the morning sync missed.

GitHub `schedule` is the backstop only: `dbt-build` at `30 9 * * *` (in `.github/workflows/dbt-build.yml`), `ingest-history` and `ingest-live` as before. A second build is idempotent.

### Jobs to create (the user runs these in the Supabase SQL editor)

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

2027-03-23: rotate the token in Vault with one `vault.update_secret` call (the new value is entered by the user). An expired token stops all three pg_cron jobs at once; the GitHub `schedule` backstops are then the only trigger. `sql/queries/reliability.sql` (`dbt_runs_by_day`, `cron_runs_by_day`) shows zero dispatches when that happens.

## How to read the evidence queries

- `slot_hit_rate_by_day`: distinct 30-minute slots (BKK) with at least one ok live poll, out of 48 expected. Manual polls count, so compare with `polls_by_trigger_by_day`.
- `polls_by_trigger_by_day`: polls per trigger per BKK day. `trigger` NULL is a poll logged before the column existed or a manual run.
- `failed_and_stale_polls`: failed live polls, live polls still running after 10 min, history syncs still running after 30 min. Any non-zero `running_stale` needs a look at the Actions run.
- `history_syncs_by_day`: syncs per status, capped runs, request failures and inserted or conflicting rows.
- `history_revisions_by_day`: revisions stored per BKK day; `late_beyond_window` counts revisions stored more than 96 h after their hour.
- `live_revisions_by_day`: live revisions per BKK day.
- `source_coverage` (needs dbt): the daily coverage mart, one row per BKK day.
- `dbt_runs_by_day`: build outcomes per BKK day with the freshness status; `seeded_fault` rows are demo evidence only.
- `cron_runs_by_day` (supabase only): pg_cron runs per job per BKK day, by status, with the seconds after the slot minute (lateness).

## Measurements

PENDING (Task 6 Step 5, controller): first pg_cron dispatch run ID, lateness of the next scheduled slots, `cron_runs_by_day` counts, and the Actions log check for hosts and URLs (0 hits expected).
