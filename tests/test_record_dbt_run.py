import json

import pytest

from scripts import record_dbt_run as rec


def _results(*items):
    return {"results": [{"unique_id": uid, "status": status} for uid, status in items]}


def test_all_pass_is_ok():
    summary = rec.summarize_run_results(_results(
        ("model.pm25.clean_station_hour", "success"),
        ("seed.pm25.province_alias", "success"),
        ("test.pm25.gate_future_hours", "pass"),
        ("unit_test.pm25.clean_station_hour.unit_x", "pass"),
    ))
    assert summary["status"] == "ok"
    assert summary["models_built"] == 2
    assert summary["tests_passed"] == 2
    assert summary["tests_failed"] == 0
    assert summary["failed_tests"] == []


def test_failed_error_test_is_blocked_and_lists_failed_tests():
    summary = rec.summarize_run_results(_results(
        ("model.pm25.clean_station_hour", "success"),
        ("test.pm25.gate_valid_share_recent_days", "fail"),
        ("test.pm25.gate_future_hours", "pass"),
    ))
    assert summary["status"] == "blocked"
    assert summary["tests_failed"] == 1
    assert summary["failed_tests"] == ["test.pm25.gate_valid_share_recent_days"]


def test_skipped_models_listed_and_counted():
    summary = rec.summarize_run_results(_results(
        ("model.pm25.clean_station_hour", "success"),
        ("model.pm25.mart_province_day", "skipped"),
        ("model.pm25.mart_station_day", "skipped"),
    ))
    assert summary["models_skipped"] == 2
    assert summary["skipped_models"] == ["model.pm25.mart_province_day", "model.pm25.mart_station_day"]
    assert summary["status"] == "blocked"


def test_model_error_is_error_status():
    summary = rec.summarize_run_results(_results(
        ("model.pm25.clean_station_hour", "error"),
        ("test.pm25.gate_future_hours", "fail"),
    ))
    assert summary["status"] == "error"
    assert summary["models_built"] == 0


def test_warn_tests_do_not_block():
    summary = rec.summarize_run_results(_results(
        ("test.pm25.some_warning", "warn"),
        ("test.pm25.gate_future_hours", "skipped"),
    ))
    assert summary["status"] == "ok"
    assert summary["tests_warned"] == 1
    assert summary["tests_passed"] == 0


def test_test_error_marks_run_error_and_counts_as_failed():
    summary = rec.summarize_run_results(_results(("test.pm25.broken", "error")))
    assert summary["status"] == "error"
    assert summary["tests_failed"] == 1
    assert summary["failed_tests"] == ["test.pm25.broken"]


def test_unknown_status_counts_as_error():
    summary = rec.summarize_run_results(_results(("model.pm25.x", "weird")))
    assert summary["status"] == "error"


def test_build_result_is_accepted():
    assert rec.is_build_result({"args": {"which": "build"}, "results": []}) is True


def test_seed_result_is_rejected():
    assert rec.is_build_result({"args": {"which": "seed"}, "results": []}) is False


def test_missing_args_is_rejected():
    assert rec.is_build_result({"results": []}) is False
    assert rec.is_build_result({"args": None, "results": []}) is False


@pytest.mark.parametrize("which", ["seed", None])
def test_main_refuses_non_build_result_and_records_nothing(tmp_path, monkeypatch, capsys, which):
    path = tmp_path / "run_results.json"
    data = _results(("seed.pm25.province_alias", "success"))
    if which is not None:
        data["args"] = {"which": which}
    path.write_text(json.dumps(data), encoding="utf-8")

    def must_not_connect(*args, **kwargs):
        raise AssertionError("connected for a non-build result")

    monkeypatch.setattr(rec, "connect_target", must_not_connect)
    assert rec.main(["--target", "local", "--results", str(path)]) == 1
    assert capsys.readouterr().out.strip() == "not a build result"


def test_missing_results_file_prints_type_only(tmp_path, capsys):
    rc = rec.main(["--target", "local", "--results", str(tmp_path / "absent.json")])
    out = capsys.readouterr().out
    assert rc == 1
    assert out.strip() == "failed: FileNotFoundError"


@pytest.mark.integration
def test_record_inserts_one_row_and_never_prints_host(migrated_db, tmp_path, monkeypatch, capsys):
    import os

    dsn = os.environ["DATABASE_URL"]
    path = tmp_path / "run_results.json"
    path.write_text(json.dumps({"args": {"which": "build"}, **_results(
        ("model.pm25.clean_station_hour", "success"),
        ("test.pm25.gate_valid_share_recent_days", "fail"),
    )}), encoding="utf-8")
    monkeypatch.setenv("GITHUB_RUN_ID", "424242")

    assert rec.main(["--target", "local", "--results", str(path), "--seeded-fault"]) == 0

    out = capsys.readouterr().out
    assert "localhost" not in out
    assert dsn not in out
    rows = migrated_db.execute(
        "select count(*), max(status), max(github_run_id), bool_and(seeded_fault), "
        "max(tests_failed), max(failed_tests::text) from ops.dbt_run"
    ).fetchone()
    assert rows[0] == 1
    assert rows[1] == "blocked"
    assert rows[2] == "424242"
    assert rows[3] is True
    assert rows[4] == 1
    assert json.loads(rows[5]) == ["test.pm25.gate_valid_share_recent_days"]


def _fresh(*items):
    return {"results": [{"unique_id": uid, "status": status} for uid, status in items]}


def test_freshness_worst_status_wins():
    summary = rec.summarize_freshness(_fresh(
        ("source.pm25.ops.poll_log", "pass"),
        ("source.pm25.ops.history_sync_log", "warn"),
    ))
    assert summary == {
        "status": "warn",
        "sources": {"source.pm25.ops.poll_log": "pass", "source.pm25.ops.history_sync_log": "warn"},
    }
    worst = rec.summarize_freshness(_fresh(("a.x", "warn"), ("a.y", "error"), ("a.z", "pass")))
    assert worst["status"] == "error"


def test_freshness_runtime_error_is_error():
    summary = rec.summarize_freshness(_fresh(("source.pm25.ops.poll_log", "runtime error")))
    assert summary["status"] == "error"
    assert summary["sources"] == {"source.pm25.ops.poll_log": "error"}


def test_freshness_without_results_is_none():
    assert rec.summarize_freshness({"results": []}) == {"status": "none", "sources": {}}


def test_missing_sources_file_records_none(tmp_path, capsys):
    assert rec.load_freshness(tmp_path / "absent.json") == {"status": "none", "sources": {}}
    assert capsys.readouterr().out == ""


@pytest.mark.integration
def test_record_stores_freshness_columns(migrated_db, tmp_path, monkeypatch):
    results = tmp_path / "run_results.json"
    results.write_text(json.dumps({"args": {"which": "build"}, **_results(
        ("model.pm25.clean_station_hour", "success"),
    )}), encoding="utf-8")
    fresh = tmp_path / "sources.json"
    fresh.write_text(json.dumps(_fresh(("source.pm25.ops.poll_log", "warn"))), encoding="utf-8")
    monkeypatch.setenv("GITHUB_RUN_ID", "515151")

    assert rec.main(["--target", "local", "--results", str(results), "--freshness", str(fresh)]) == 0
    assert rec.main(["--target", "local", "--results", str(results),
                     "--freshness", str(tmp_path / "absent.json")]) == 0

    rows = migrated_db.execute(
        "select freshness_status, freshness from ops.dbt_run order by run_id"
    ).fetchall()
    assert rows[0][0] == "warn"
    assert rows[0][1]["sources"] == {"source.pm25.ops.poll_log": "warn"}
    assert rows[1][0] == "none"


def test_corrupt_sources_file_records_error(tmp_path):
    path = tmp_path / "sources.json"
    path.write_text("{not json", encoding="utf-8")
    assert rec.load_freshness(path) == {"status": "error", "sources": {}}


def test_freshness_item_without_unique_id_records_error(tmp_path):
    path = tmp_path / "sources.json"
    path.write_text(json.dumps({"results": [{"status": "pass"}]}), encoding="utf-8")
    assert rec.load_freshness(path) == {"status": "error", "sources": {}}


@pytest.mark.integration
def test_corrupt_freshness_keeps_the_build_row(migrated_db, tmp_path, monkeypatch):
    results = tmp_path / "run_results.json"
    results.write_text(json.dumps({"args": {"which": "build"}, **_results(
        ("model.pm25.clean_station_hour", "success"),
    )}), encoding="utf-8")
    fresh = tmp_path / "sources.json"
    fresh.write_text("{not json", encoding="utf-8")
    assert rec.main(["--target", "local", "--results", str(results), "--freshness", str(fresh)]) == 0
    row = migrated_db.execute(
        "select count(*), max(freshness_status) from ops.dbt_run"
    ).fetchone()
    assert row[0] == 1
    assert row[1] == "error"


def test_stale_sources_json_is_ignored(tmp_path):
    import os
    results = tmp_path / "run_results.json"
    results.write_text("{}", encoding="utf-8")
    fresh = tmp_path / "sources.json"
    fresh.write_text(json.dumps(_fresh(("source.pm25.ops.poll_log", "pass"))), encoding="utf-8")
    now = results.stat().st_mtime
    os.utime(fresh, (now - 3601, now - 3601))  # more than 1 hour older than run_results.json
    assert rec.load_freshness(fresh, results) == {"status": "none", "sources": {}}
    os.utime(fresh, (now - 3599, now - 3599))  # within the hour: still used
    assert rec.load_freshness(fresh, results)["status"] == "pass"
