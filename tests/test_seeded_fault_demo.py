import contextlib

from scripts import seeded_fault_demo as demo


def test_build_result_error_accepts_pass_and_expected_fail_exit_codes():
    assert demo.build_result_error(0, True) is None
    assert demo.build_result_error(1, True) is None


def test_build_result_error_rejects_wrapper_or_dbt_crash():
    assert demo.build_result_error(2, True) == "dbt build exit code 2"


def test_build_result_error_rejects_missing_results_file():
    assert demo.build_result_error(0, False) == "dbt build wrote no run_results.json"


LOCAL_DSN = "postgresql://pm25:pm25@localhost:5433/pm25"


def test_refuse_reason_accepts_local_demo_dsn():
    assert demo.refuse_reason(LOCAL_DSN) is None


def test_refuse_reason_refuses_dsn_without_explicit_host():
    assert demo.refuse_reason("postgresql://u:p@:5433/pm25") == "no explicit host in DSN"
    assert demo.refuse_reason("dbname=pm25 port=5433 user=pm25") == "no explicit host in DSN"


def test_refuse_reason_refuses_wrong_port_and_database():
    assert demo.refuse_reason("postgresql://u:p@localhost:5432/pm25") == "port is not 5433"
    assert demo.refuse_reason("postgresql://u:p@localhost:5433/other") == "database is not pm25"


class _Result:
    rowcount = 1


class _FakeConn:
    def __init__(self):
        self.sql = []

    def transaction(self):
        return contextlib.nullcontext()

    def execute(self, sql, params=None):
        self.sql.append(sql)
        return _Result()


def test_delete_seeded_targets_history_revision_by_sync_id():
    conn = _FakeConn()
    demo.delete_seeded(conn)
    assert len(conn.sql) == 1
    assert "raw.air4thai_history_revision" in conn.sql[0]
    assert "sync_id = %s" in conn.sql[0]
    assert "air4thai_revision where" not in conn.sql[0]
