from conftest import _guard


def test_local_5433_pm25_is_allowed():
    assert _guard("localhost", "", 5433, "pm25", False) is None


def test_port_5432_refused_locally_but_allowed_in_ci():
    assert _guard("localhost", "", 5432, "pm25", False) is not None
    assert _guard("localhost", "", 5432, "pm25", True) is None


def test_lookalike_host_refused():
    assert _guard("localhost.evil.com", "", 5433, "pm25", False) is not None


def test_wrong_database_refused():
    assert _guard("localhost", "", 5433, "postgres", False) is not None


def test_remote_hostaddr_refused():
    assert _guard("localhost", "203.0.113.5", 5433, "pm25", False) is not None
    assert _guard("localhost", "127.0.0.1", 5433, "pm25", False) is None
