"""Record the outcome of the last dbt build (dbt/target/run_results.json) in ops.dbt_run.

Usage: python scripts/record_dbt_run.py [--target local|supabase] [--results PATH] [--freshness PATH] [--seeded-fault]
Only unique_ids are stored, never messages: a connection error message can contain the host.
Does not run migrations; run python -m src.migrate first.
"""

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from psycopg.types.json import Jsonb  # noqa: E402

from src.target import add_target_argument, connect_target  # noqa: E402

DEFAULT_RESULTS = ROOT / "dbt" / "target" / "run_results.json"
DEFAULT_FRESHNESS = ROOT / "dbt" / "target" / "sources.json"
FRESHNESS_RANK = {"pass": 0, "warn": 1, "error": 2}


def is_build_result(data: dict) -> bool:
    # dbt-build.yml records with `if: always()`, so a failed seed step would reach here too
    return (data.get("args") or {}).get("which") == "build"


def summarize_run_results(data: dict) -> dict:
    built = skipped = passed = failed = warned = 0
    errored = False
    failed_tests: list[str] = []
    skipped_models: list[str] = []
    for item in data.get("results", []):
        uid, status = item["unique_id"], item["status"]
        if uid.startswith(("model.", "seed.")):
            if status == "success":
                built += 1
            elif status == "skipped":
                skipped += 1
                skipped_models.append(uid)
            else:  # error or an unknown status: never silently ok
                errored = True
        elif uid.startswith(("test.", "unit_test.")):
            if status == "pass":
                passed += 1
            elif status == "warn":
                warned += 1
            elif status == "skipped":
                continue
            else:
                failed += 1
                failed_tests.append(uid)
                if status != "fail":
                    errored = True
    if errored:
        overall = "error"
    elif failed or skipped:
        overall = "blocked"
    else:
        overall = "ok"
    return {
        "models_built": built,
        "models_skipped": skipped,
        "tests_passed": passed,
        "tests_failed": failed,
        "tests_warned": warned,
        "failed_tests": failed_tests,
        "skipped_models": skipped_models,
        "status": overall,
    }


def summarize_freshness(data: dict) -> dict:
    sources: dict[str, str] = {}
    for item in data.get("results", []):
        status = "error" if item.get("status") == "runtime error" else item.get("status")
        # unknown statuses are never ok
        sources[item["unique_id"]] = status if status in FRESHNESS_RANK else "error"
    if not sources:
        return {"status": "none", "sources": {}}
    worst = max(sources.values(), key=FRESHNESS_RANK.__getitem__)
    return {"status": worst, "sources": sources}


STALE_AFTER_RESULTS_SECONDS = 3600


def load_freshness(path: Path, results: Path | None = None) -> dict:
    # a missing file means the source freshness step did not run; it is recorded, not a failure
    if not path.exists():
        return {"status": "none", "sources": {}}
    # shortcut: staleness is judged by file mtime, which a fresh checkout resets; if CI stops preserving
    # mtimes, compare the run's start time or the sources.json generated_at field instead
    if results is not None and path.stat().st_mtime < results.stat().st_mtime - STALE_AFTER_RESULTS_SECONDS:
        # left over from an earlier build: its statuses describe another run
        return {"status": "none", "sources": {}}
    try:
        return summarize_freshness(json.loads(path.read_text(encoding="utf-8")))
    except (ValueError, KeyError, TypeError, AttributeError):
        # a corrupt or unexpected file must not lose the build row: record it as an error
        return {"status": "error", "sources": {}}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python scripts/record_dbt_run.py")
    add_target_argument(parser)
    parser.add_argument("--results", type=Path, default=DEFAULT_RESULTS)
    parser.add_argument("--freshness", type=Path, default=DEFAULT_FRESHNESS)
    parser.add_argument("--seeded-fault", action="store_true")
    args = parser.parse_args(argv)
    try:
        data = json.loads(args.results.read_text(encoding="utf-8"))
        if not is_build_result(data):
            print("not a build result")
            return 1
        summary = summarize_run_results(data)
        freshness = load_freshness(args.freshness, args.results)
        with connect_target(args.target) as conn:
            with conn.transaction():
                conn.execute(
                    "insert into ops.dbt_run (github_run_id, target, status, models_built, models_skipped, "
                    "tests_passed, tests_failed, tests_warned, failed_tests, skipped_models, seeded_fault, "
                    "freshness_status, freshness) "
                    "values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                    (
                        os.environ.get("GITHUB_RUN_ID"),
                        args.target,
                        summary["status"],
                        summary["models_built"],
                        summary["models_skipped"],
                        summary["tests_passed"],
                        summary["tests_failed"],
                        summary["tests_warned"],
                        Jsonb(summary["failed_tests"]),
                        Jsonb(summary["skipped_models"]),
                        args.seeded_fault,
                        freshness["status"],
                        Jsonb(freshness),
                    ),
                )
    except Exception as exc:
        # driver messages can echo the DSN or host, so only the exception type is printed
        print(f"failed: {type(exc).__name__}")
        return 1
    print(
        f"recorded status={summary['status']} seeded_fault={args.seeded_fault} "
        f"built={summary['models_built']} skipped={summary['models_skipped']} "
        f"passed={summary['tests_passed']} failed={summary['tests_failed']} "
        f"warned={summary['tests_warned']} freshness={freshness['status']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
