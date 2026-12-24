import re
from pathlib import Path

import pytest

SQL = Path(__file__).resolve().parents[1] / "sql" / "queries" / "reliability.sql"
SKIP_MARKERS = ("-- supabase only", "-- needs dbt")


def _blocks() -> list[tuple[str, str]]:
    text = SQL.read_text(encoding="utf-8")
    parts = re.split(r"^-- name: ", text, flags=re.M)[1:]
    blocks = []
    for part in parts:
        name, _, body = part.partition("\n")
        blocks.append((name.strip(), body.strip()))
    return blocks


def test_reliability_file_has_no_secrets():
    # two identifiers may contain "http": the pg_net system table _http_response and the block name
    # http_status_recent. Neither is a URL or a credential.
    text = SQL.read_text(encoding="utf-8").lower()
    text = text.replace("_http_response", "").replace("http_status_recent", "")
    for word in ("bearer", "token", "http"):
        assert word not in text


@pytest.mark.integration
def test_reliability_queries_run_on_empty_tables(migrated_db):
    skipped, ran = [], []
    for name, body in _blocks():
        if any(marker in body for marker in SKIP_MARKERS):
            skipped.append(name)
            continue
        migrated_db.execute(body).fetchall()
        ran.append(name)
    assert set(skipped) == {"source_coverage", "cron_runs_by_day", "http_status_recent", "recon_agreement_by_hour"}
    assert {"slot_hit_rate_by_day", "failed_and_stale_polls", "history_revisions_by_day",
            "dbt_runs_by_day"} <= set(ran)
