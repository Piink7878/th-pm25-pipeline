import pytest

from scripts.db_summary import main


@pytest.mark.integration
def test_db_summary_prints_aggregates_only(migrated_db, capsys):
    assert main(["--target", "local"]) == 0
    out = capsys.readouterr().out
    for label in (
        "raw.air4thai_station_hour rows:",
        "raw.air4thai_revision rows:",
        "raw.archive_station_day rows:",
        "ref.station rows:",
        "air4thai hour_utc min:",
        "air4thai hour_utc max:",
        "air4thai distinct stations:",
        "last 5 polls",
        "database size bytes:",
    ):
        assert label in out
    assert "postgresql://" not in out
