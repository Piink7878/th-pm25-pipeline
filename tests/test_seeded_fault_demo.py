from scripts import seeded_fault_demo as demo


def test_build_result_error_accepts_pass_and_expected_fail_exit_codes():
    assert demo.build_result_error(0, True) is None
    assert demo.build_result_error(1, True) is None


def test_build_result_error_rejects_wrapper_or_dbt_crash():
    assert demo.build_result_error(2, True) == "dbt build exit code 2"


def test_build_result_error_rejects_missing_results_file():
    assert demo.build_result_error(0, False) == "dbt build wrote no run_results.json"
