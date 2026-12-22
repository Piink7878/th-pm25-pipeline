# dbt quality gate (Part 3, Task 4)

Date: 2026-12-23. Local database only (localhost:5433, pm25). Aggregates only: no data rows.

## Gate on real local data

`python scripts/run_dbt.py --target local -- build` after restore: `Done. PASS=50 WARN=0 ERROR=0 SKIP=0 TOTAL=50`
(47 from Tasks 1-3 plus the 3 gate tests `gate_valid_share_recent_days`, `gate_future_hours`, `gate_unmapped_station_share`).

## Seeded fault, local only

Command: `python scripts/seeded_fault_demo.py` with `DATABASE_URL` set to localhost:5433/pm25 (the demo refuses anything else before connecting).

Seeded batch: a `raw.air4thai_revision` row with `pm25 = "-1"` and `poll_id = -1` for every station-hour in raw in the latest 3 BKK days (177 rows), so it wins the latest-version rule in staging. Seeded rows are deleted before, after and at step 5.

```
PASS 0 guard and precondition largest recent day has 162 raw rows
  recorded status=ok seeded_fault=False built=10 skipped=0 passed=40 failed=0 warned=0
PASS 1 baseline build passes status=ok mart_rows=31867 checksum=d584b455d0c5
PASS 2 seeded batch inserted rows=177
  dbt: Completed with 1 error, 0 partial successes, and 0 warnings
  recorded status=blocked seeded_fault=True built=7 skipped=3 passed=22 failed=1 warned=0
PASS 3a valid-share gate fails
PASS 3b mart_province_day skipped
PASS 3c mart unchanged mart_rows=31867
PASS 4 seeded run recorded status=blocked seeded_fault=True
PASS 5 restored build passes removed=177 status=ok
DEMO PASS
cleanup removed=0
```

Step 3's checksum is md5 over province, date, source, value, station count, hours, status and day_closed (built_at excluded).

## ops.dbt_run rows (local)

| run_id | seeded_fault | status | models_built | models_skipped | tests_passed | tests_failed | tests_warned |
|---|---|---|---|---|---|---|---|
| 2 | false | ok | 10 | 0 | 40 | 0 | 0 |
| 3 | true | blocked | 7 | 3 | 22 | 1 | 0 |

The failed test in run 3 is `gate_valid_share_recent_days`. Three nodes were skipped downstream of it, including `mart_province_day` (checked in step 3b).

## Known limit

`mart.mart_station_day` is published without a candidate gate. Its only gate is the upstream clean-layer tests. Its tests do not stop the table being rebuilt when the mart is wrong. Mart tests attach to `clean.mart_province_day_candidate`, so only `mart_province_day` is protected. Upgrade: add a candidate model for `mart_station_day` if it is ever read by consumers outside the gate.
