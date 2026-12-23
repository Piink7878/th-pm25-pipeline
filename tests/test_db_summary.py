import pytest

import scripts.db_summary as db_summary
from scripts.db_summary import main


@pytest.mark.integration
def test_db_summary_prints_aggregates_only(migrated_db, capsys):
    assert main(["--target", "local"]) == 0
    out = capsys.readouterr().out
    for label in (
        "raw.air4thai_station_hour rows:",
        "raw.air4thai_revision rows:",
        "raw.air4thai_history_hour rows:",
        "raw.air4thai_history_revision rows:",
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


@pytest.mark.integration
def test_db_summary_poll_lines_include_stations_in_payload(migrated_db, capsys):
    migrated_db.execute(
        "insert into ops.poll_log (status, stations_in_payload, rows_inserted, rows_existing, "
        "rows_conflicting, rows_rejected, finished_at) values ('ok', 77, 70, 5, 1, 1, now())"
    )
    assert main(["--target", "local"]) == 0
    out = capsys.readouterr().out
    assert "stations" in out.split("last 5 polls", 1)[1].splitlines()[0]
    poll_lines = [line.split() for line in out.splitlines() if line.startswith("  ")]
    # poll_id, status, error_type, stations, inserted, existing
    assert poll_lines[0][1:6] == ["ok", "None", "77", "70", "5"]


@pytest.mark.integration
def test_db_summary_failure_prints_type_only(monkeypatch, capsys, migrated_db):
    def refuse(target):
        raise RuntimeError("postgresql://user:secret@example.invalid/db")

    monkeypatch.setattr(db_summary, "connect_target", refuse)
    assert main(["--target", "local"]) == 1
    captured = capsys.readouterr()
    assert captured.out.strip() == "failed: RuntimeError"
    assert "secret" not in captured.out + captured.err
