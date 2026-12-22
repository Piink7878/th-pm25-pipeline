# Live ingest findings

## Collection start

- Collection start (first scheduled run that wrote to Supabase): PENDING
- Observed cron delay (scheduled time vs `started_at`): PENDING

## Runs

| run id | trigger | rows_inserted | rows_existing | rows_conflicting | started_at | scheduled delay |
|---|---|---|---|---|---|---|
| PENDING | PENDING | PENDING | PENDING | PENDING | PENDING | PENDING |

## Known limits

- If `connect()` itself fails there is no `ops.poll_log` row; the failed Actions run is the record.
- A job killed by the timeout leaves a `running` row. Part 4 treats `running` rows older than 10 minutes as failed.
- If the failure write itself cannot run, the original error is still raised (its type is printed) and the row stays `running`.
- `rows_conflicting` repeats on every poll while the feed keeps returning the same revised payload. Revision counts come from `raw.air4thai_revision`.
- Identity: `stations_in_payload = inserted + existing + conflicting + rejected + duplicates` (`rows_*` columns; `duplicates` is the in-payload repeat count, not logged).
- The feed is latest-only, so a missed run is unrecoverable.
- GitHub scheduled workflows can be delayed. They are disabled after 60 days without repo activity and must be re-enabled manually.
- Air4Thai server certificate leaf expires 2026-12-29 07:32 UTC. Polls are expected to fail cleanly (not yet observed) while it is invalid; verification is never disabled. The pinned intermediates bundle needs refreshing before 2027-03-12.
