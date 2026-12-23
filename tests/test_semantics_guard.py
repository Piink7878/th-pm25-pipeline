from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# live staging may be read only by the reconciliation (and the source coverage model, when it exists)
ALLOWED_LIVE_READERS = {
    "stg_air4thai_station_hour.sql",
    "recon_live_vs_history.sql",
    "mart_source_coverage_day.sql",
}


def test_only_allowed_models_read_live_staging():
    readers = sorted(
        p.name
        for p in (ROOT / "dbt" / "models").rglob("*.sql")
        if "stg_air4thai_station_hour" in p.read_text(encoding="utf-8")
    )
    assert set(readers) <= ALLOWED_LIVE_READERS, readers
