import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# live staging may be read only by the reconciliation (and the source coverage model, when it exists)
ALLOWED_LIVE_READERS = {
    "stg_air4thai_station_hour.sql",
    "recon_live_vs_history.sql",
    "mart_source_coverage_day.sql",
}
# the live source tables may be named only by the models below (sources.yml is YAML, not scanned);
# app_collection_day counts live revision rows per day (no values), for the public collection tile
ALLOWED_LIVE_SOURCES = {
    "stg_air4thai_station_hour.sql": {"air4thai_station_hour", "air4thai_revision"},
    "app_collection_day.sql": {"air4thai_revision"},
}
LIVE_SOURCE_NAMES = ("air4thai_station_hour", "air4thai_revision")
LIVE_SOURCE_REF = re.compile(
    r"source\(\s*'[^']+'\s*,\s*'(" + "|".join(LIVE_SOURCE_NAMES) + r")'\s*\)"
)


def _sql_models() -> dict[str, str]:
    return {
        p.name: p.read_text(encoding="utf-8")
        for p in (ROOT / "dbt" / "models").rglob("*.sql")
    }


def _violations(models: dict[str, str]) -> list[str]:
    bad = [name for name, text in models.items()
           if "stg_air4thai_station_hour" in text and name not in ALLOWED_LIVE_READERS]
    for name, text in models.items():
        for match in LIVE_SOURCE_REF.finditer(text):
            if match.group(1) not in ALLOWED_LIVE_SOURCES.get(name, set()):
                bad.append(name)
                break
    return sorted(set(bad))


def test_only_allowed_models_read_live_staging():
    assert _violations(_sql_models()) == []


def test_guard_flags_a_live_source_reference_outside_staging():
    # self-check: the guard must fail on a forbidden reader, or the test above proves nothing
    fake = {
        "stg_air4thai_station_hour.sql": "select * from {{ source('raw', 'air4thai_station_hour') }}",
        "sneaky.sql": "select * from {{ source('raw', 'air4thai_revision') }}",
        "also_sneaky.sql": "select * from {{ ref('stg_air4thai_station_hour') }}",
        "fine.sql": "select * from {{ source('raw', 'air4thai_history_hour') }}",
    }
    assert _violations(fake) == ["also_sneaky.sql", "sneaky.sql"]


def test_allowlist_is_per_source_table(tmp_path):
    # a temp model file under an allowed name but naming the station-hour source must still fail
    model = tmp_path / "app_collection_day.sql"
    model.write_text("select * from {{ source('raw', 'air4thai_station_hour') }}", encoding="utf-8")
    models = {p.name: p.read_text(encoding="utf-8") for p in tmp_path.glob("*.sql")}
    assert _violations(models) == ["app_collection_day.sql"]
    # the revision table is the one source it may name
    model.write_text("select * from {{ source('raw', 'air4thai_revision') }}", encoding="utf-8")
    models = {p.name: p.read_text(encoding="utf-8") for p in tmp_path.glob("*.sql")}
    assert _violations(models) == []


def test_clean_station_hour_is_never_full_refreshed():
    text = (ROOT / "dbt" / "models" / "clean" / "clean_station_hour.sql").read_text(encoding="utf-8")
    assert "full_refresh=false" in text
