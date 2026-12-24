from pathlib import Path

import psycopg
import pytest

from app import data

REMOTE = "postgresql://reader.ref:zz-pw@zz-fake.invalid:6543/postgres"
LOCAL = "postgresql://pm25:pm25@localhost:5433/pm25"


@pytest.fixture
def captured(monkeypatch):
    calls = {}

    def fake_connect(conninfo, **kwargs):
        calls["conninfo"] = conninfo
        calls["kwargs"] = kwargs
        return object()

    monkeypatch.setattr(data.psycopg, "connect", fake_connect)
    monkeypatch.delenv("APP_DB_URL", raising=False)
    return calls


@pytest.mark.parametrize("dsn", [
    "postgresql://reader.ref:zz-pw@zz-fake.invalid:6543/postgres",
    "postgresql://reader.ref:zz-pw@zz-fake.invalid:6543/postgres?sslmode=require",
    "postgresql://reader.ref:zz-pw@zz-fake.invalid:6543/postgres?sslmode=disable",
])
def test_connect_app_forces_verify_full_for_remote(captured, dsn):
    data.connect_app(dsn)
    kwargs = captured["kwargs"]
    assert kwargs["sslmode"] == "verify-full"
    assert kwargs["sslrootcert"].replace("\\", "/").endswith("certs/supabase-prod-ca-2021.crt")
    assert Path(kwargs["sslrootcert"]).is_absolute()


def test_connect_app_local_host_unchanged(captured):
    data.connect_app(LOCAL)
    assert "sslmode" not in captured["kwargs"]
    assert "sslrootcert" not in captured["kwargs"]


def test_connect_app_reads_env_when_no_argument(captured, monkeypatch):
    monkeypatch.setenv("APP_DB_URL", LOCAL)
    data.connect_app()
    assert captured["conninfo"] == LOCAL


def test_connect_app_without_any_dsn_refuses(captured, monkeypatch):
    monkeypatch.setattr(data, "_secret_dsn", lambda: "")
    with pytest.raises(ValueError):
        data.connect_app()
    assert "conninfo" not in captured


def test_load_errors_expose_only_the_type(monkeypatch):
    def boom(dsn=None):
        raise psycopg.OperationalError("could not reach zz-fake.invalid")

    monkeypatch.setattr(data, "connect_app", boom)
    with pytest.raises(data.AppDataError) as info:
        data.load_province_day()
    assert str(info.value) == "OperationalError"
    assert "zz-fake.invalid" not in str(info.value)


def test_load_returns_frame_with_declared_columns(monkeypatch):
    class FakeConn:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def execute(self, sql):
            assert "app.app_pipeline_status" in sql
            return self

        def fetchall(self):
            return [(None, None, None, None, None)]

    monkeypatch.setattr(data, "connect_app", lambda dsn=None: FakeConn())
    frame = data.load_pipeline_status()
    assert list(frame.columns) == data.PIPELINE_COLUMNS
    assert len(frame) == 1


def test_connect_app_ignores_insecure_env_mode(captured, monkeypatch):
    monkeypatch.setenv("PM25_SSLMODE", "disable")
    data.connect_app(REMOTE)
    assert captured["kwargs"]["sslmode"] == "verify-full"


@pytest.mark.parametrize(
    "loader, columns, expected",
    [
        (data.load_province_day, data.PROVINCE_COLUMNS, {"pm25_mean": "float64", "date_bkk": "datetime64[us]"}),
        (data.load_collection_day, data.COLLECTION_COLUMNS, {"ok_polls": "int64", "date_bkk": "datetime64[us]"}),
        (data.load_source_coverage_day, data.COVERAGE_COLUMNS, {"live_station_hours": "int64"}),
    ],
)
def test_empty_load_keeps_declared_dtypes(monkeypatch, loader, columns, expected):
    class Empty:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def execute(self, sql):
            return self

        def fetchall(self):
            return []

    monkeypatch.setattr(data, "connect_app", lambda dsn=None: Empty())
    frame = loader()
    assert list(frame.columns) == columns
    assert frame.empty
    for col, dtype in expected.items():
        assert str(frame[col].dtype) == dtype or str(frame[col].dtype).startswith(dtype.split("[")[0])
