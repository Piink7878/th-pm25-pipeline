"""Seeded-fault demo, LOCAL ONLY (localhost:5433, database pm25): a bad feed batch must trip the gate.

Usage: DATABASE_URL=postgresql://pm25:pm25@localhost:5433/pm25 python scripts/seeded_fault_demo.py
Refuses any other host, port or database before connecting. Seeded rows (sync_id = -1 in
raw.air4thai_history_revision) are deleted before and after; seeded results are recorded with seeded_fault = true.
"""

import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from psycopg.conninfo import conninfo_to_dict  # noqa: E402

from scripts.record_dbt_run import summarize_run_results  # noqa: E402
from src.target import connect_target  # noqa: E402
from tests.conftest import _guard  # noqa: E402

ANSI = re.compile(r"\x1b\[[0-9;]*m")
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
LOCAL_PORT = 5433
MIN_RAW_ROWS = 100
SEED_SYNC = -1
RUN_RESULTS = ROOT / "dbt" / "target" / "run_results.json"
RUNNER = [sys.executable, str(ROOT / "scripts" / "run_dbt.py"), "--target", "local", "--"]
RECORDER = [sys.executable, str(ROOT / "scripts" / "record_dbt_run.py"), "--target", "local"]
# same day definition as the gate and the staging model: BKK date of the hour, last 3 BKK days
LATEST_3_DAYS = (
    "(hour_utc at time zone 'Asia/Bangkok')::date > (now() at time zone 'Asia/Bangkok')::date - 3"
)
MART_CHECKSUM = (
    "select count(*), md5(coalesce(string_agg(x::text, ',' order by x.province, x.date_bkk), '')) "
    "from (select province, date_bkk, source, pm25_mean, stations_used, hours_behind, status, day_closed "
    "from mart.mart_province_day) as x"
)


class DemoStop(Exception):
    pass


class Blocked(Exception):
    pass


def report(step: str, ok: bool, detail: str = "") -> None:
    print(f"{'PASS' if ok else 'FAIL'} {step}{' ' + detail if detail else ''}", flush=True)
    if not ok:
        raise DemoStop(step)


def refuse_reason(dsn: str) -> str | None:
    # checked on the DSN before connecting, so a remote URL is never even opened
    params = conninfo_to_dict(dsn)
    host = params.get("host")
    if not host:
        return "no explicit host in DSN"
    if host not in LOCAL_HOSTS:
        return "host is not local"
    if params.get("hostaddr") and params["hostaddr"] not in LOCAL_HOSTS:
        return "hostaddr is not local"
    if int(params.get("port") or 5432) != LOCAL_PORT:
        return f"port is not {LOCAL_PORT}"
    if params.get("dbname") != "pm25":
        return "database is not pm25"
    return None


def build_result_error(returncode: int, results_exist: bool) -> str | None:
    # dbt exits 1 when a test or model fails (expected in step 3); 2+ means the wrapper or dbt itself broke
    if returncode not in (0, 1):
        return f"dbt build exit code {returncode}"
    if not results_exist:
        return "dbt build wrote no run_results.json"
    return None


def run_dbt_build() -> None:
    # a stale results file must never be recorded as this build's outcome
    RUN_RESULTS.unlink(missing_ok=True)
    proc = subprocess.run(
        [*RUNNER, "build"], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace"
    )
    for line in proc.stdout.splitlines():
        clean = ANSI.sub("", line).strip()
        if "Done." in clean or "Completed with" in clean:
            print(f"  dbt: {clean}", flush=True)
    reason = build_result_error(proc.returncode, RUN_RESULTS.exists())
    if reason:
        raise DemoStop(reason)


def record(seeded: bool) -> None:
    cmd = [*RECORDER, *(["--seeded-fault"] if seeded else [])]
    proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
    print(f"  {proc.stdout.strip() or 'record failed'}", flush=True)
    if proc.returncode != 0:
        raise DemoStop("record_dbt_run")


def last_results() -> dict:
    return summarize_run_results(json.loads(RUN_RESULTS.read_text(encoding="utf-8")))


def results_by_name() -> dict[str, str]:
    data = json.loads(RUN_RESULTS.read_text(encoding="utf-8"))
    return {item["unique_id"]: item["status"] for item in data["results"]}


def mart_checksum(conn) -> tuple[int, str]:
    count, digest = conn.execute(MART_CHECKSUM).fetchone()
    return count, digest


def delete_seeded(conn) -> int:
    with conn.transaction():
        return conn.execute("delete from raw.air4thai_history_revision where sync_id = %s", (SEED_SYNC,)).rowcount


def run(conn) -> None:
    # step 0: leftovers from an earlier interrupted run, then the gate precondition
    delete_seeded(conn)
    biggest_day = conn.execute(
        f"select coalesce(max(n), 0) from (select count(*) as n from raw.air4thai_history_hour "
        f"where {LATEST_3_DAYS} group by (hour_utc at time zone 'Asia/Bangkok')::date) as d"
    ).fetchone()[0]
    if biggest_day < MIN_RAW_ROWS:
        raise Blocked(f"no BKK day in the last 3 has {MIN_RAW_ROWS} history rows (largest: {biggest_day})")
    report("0 guard and precondition", True, f"largest recent day has {biggest_day} history rows")

    # step 1: real build, recorded immediately (each build overwrites run_results.json)
    run_dbt_build()
    record(seeded=False)
    baseline = last_results()
    base_count, base_hash = mart_checksum(conn)
    report("1 baseline build passes", baseline["status"] == "ok",
           f"status={baseline['status']} mart_rows={base_count} checksum={base_hash[:12]}")

    # step 2: seeded bad batch, a later revision of every recent history station-hour (wins in staging)
    with conn.transaction():
        inserted = conn.execute(
            "insert into raw.air4thai_history_revision (station_id, hour_utc, payload, sync_id, ingested_at) "
            f"select r.station_id, r.hour_utc, jsonb_set(r.payload, '{{pm25}}', '\"-1\"'), %s, now() "
            f"from raw.air4thai_history_hour as r where {LATEST_3_DAYS} "
            "on conflict do nothing",
            (SEED_SYNC,),
        ).rowcount
    report("2 seeded batch inserted", inserted > 0, f"rows={inserted}")

    # step 3: build with the fault; the gate must fail and the mart must be skipped
    run_dbt_build()
    # step 4 must follow the step 3 build directly: no other dbt command in between
    record(seeded=True)
    names = results_by_name()
    gate_failed = any("gate_valid_share_recent_days" in k and v == "fail" for k, v in names.items())
    mart_skipped = names.get("model.pm25.mart_province_day") == "skipped"
    report("3a valid-share gate fails", gate_failed)
    report("3b mart_province_day skipped", mart_skipped)
    fault_count, fault_hash = mart_checksum(conn)
    report("3c mart unchanged", (fault_count, fault_hash) == (base_count, base_hash),
           f"mart_rows={fault_count}")

    # step 4: the seeded run is recorded as blocked with seeded_fault = true
    row = conn.execute(
        "select status, seeded_fault from ops.dbt_run order by run_id desc limit 1"
    ).fetchone()
    report("4 seeded run recorded", row == ("blocked", True), f"status={row[0]} seeded_fault={row[1]}")

    # step 5: remove the seeded batch, the build must pass again
    removed = delete_seeded(conn)
    run_dbt_build()
    restored = last_results()
    report("5 restored build passes", restored["status"] == "ok",
           f"removed={removed} status={restored['status']}")
    # Review Focus 6: removing the seeded batch must give back the baseline mart exactly
    restored_count, restored_hash = mart_checksum(conn)
    report("5b restored mart matches baseline", (restored_count, restored_hash) == (base_count, base_hash),
           f"mart_rows={restored_count} checksum={restored_hash[:12]}")


def main() -> int:
    dsn = os.environ.get("DATABASE_URL", "")
    if not dsn:
        print("DATABASE_URL is empty")
        return 2
    reason = refuse_reason(dsn)
    if reason:
        print(f"REFUSED: {reason}")
        return 2
    with connect_target("local") as conn:
        # effective host and port after libpq defaults such as PGHOST, same rule as the test fixture
        db_name = conn.execute("select current_database()").fetchone()[0]
        reason = _guard(conn.info.host, conn.info.hostaddr, conn.info.port, db_name, False)
        if reason or conn.info.port != LOCAL_PORT:
            print(f"REFUSED: {reason or 'port is not 5433'}")
            return 2
        try:
            run(conn)
            print("DEMO PASS")
            return 0
        except Blocked as exc:
            print(f"BLOCKED: {exc}")
            return 3
        except DemoStop as exc:
            print(f"DEMO FAIL at step {exc}")
            return 1
        finally:
            # seeded rows never outlive the demo, even on failure; a cleanup error must not hide the original one
            try:
                print(f"cleanup removed={delete_seeded(conn)}", flush=True)
            except Exception as exc:
                print(f"cleanup failed: {type(exc).__name__}", flush=True)


if __name__ == "__main__":
    raise SystemExit(main())
