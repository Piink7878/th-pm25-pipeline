"""Streamlit page smoke tests: loaders are monkeypatched, so no database and no network."""

from pathlib import Path

import pandas as pd
import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from app import data, render

APP = str(Path(__file__).resolve().parents[1] / "app" / "streamlit_app.py")


@pytest.fixture(autouse=True)
def _clear_cache():
    st.cache_data.clear()
    yield
    st.cache_data.clear()


def _province(day, province="Alpha", status="complete", pm=20.0, closed=True):
    return {"province": province, "date_bkk": pd.Timestamp(day), "source": "live", "pm25_mean": pm,
            "status": status, "hours_behind": 23 if pm == pm else 5, "stations_used": 3,
            "day_closed": closed, "built_at": pd.Timestamp("2026-12-24", tz="UTC")}


def _frame(rows, columns):
    return pd.DataFrame(rows, columns=columns)


@pytest.fixture
def loaders(monkeypatch):
    provinces = _frame([
        _province("2026-12-22", "Alpha", pm=30.0),
        _province("2026-12-22", "Beta", status="missing", pm=float("nan")),
        _province("2026-12-23", "Alpha", pm=10.0, closed=False),
    ], data.PROVINCE_COLUMNS)
    collection = _frame([{"date_bkk": pd.Timestamp("2026-12-22"), "ok_polls": 40, "expected_polls": 48,
                          "history_syncs_ok": 1, "history_syncs_failed": 0, "history_revisions": 2,
                          "live_revisions": 0, "stations_reporting": 12}], data.COLLECTION_COLUMNS)
    rejections = _frame([{"date_bkk": pd.Timestamp("2026-12-22"), "source": "live", "reason": "bad_value",
                          "rows": 3}], data.REJECTIONS_COLUMNS)
    coverage = _frame([{"date_bkk": pd.Timestamp("2026-12-22"), "live_station_hours": 100,
                        "history_station_hours": 50, "both_station_hours": 40, "history_only_station_hours": 10,
                        "live_only_station_hours": 60, "ok_polls": 40, "expected_polls": 48}],
                      data.COVERAGE_COLUMNS)
    as_of = pd.Timestamp("2026-12-24 02:00", tz="UTC")
    pipeline = _frame([{"as_of": as_of, "last_ok_poll_at": as_of - pd.Timedelta(minutes=10),
                        "last_history_sync_ok_at": as_of - pd.Timedelta(hours=5),
                        "last_dbt_run_ok_at": as_of - pd.Timedelta(hours=10),
                        "last_dbt_run_github_run_id": 1}], data.PIPELINE_COLUMNS)
    fakes = {"load_province_day": provinces, "load_collection_day": collection,
             "load_rejections_day": rejections, "load_source_coverage_day": coverage,
             "load_pipeline_status": pipeline}
    for name, frame in fakes.items():
        monkeypatch.setattr(data, name, lambda frame=frame: frame.copy())
    return fakes


def _run():
    at = AppTest.from_file(APP, default_timeout=30).run()
    assert not at.exception, [e.value for e in at.exception]
    return at


def _tables(at):
    return [el.value for el in at.dataframe]


def _text(at):
    parts = [str(v) for f in _tables(at) for v in f.astype(str).values.ravel()]
    return " ".join(parts + [el.value for el in at.caption] + [el.value for el in at.error]
                    + [el.value for el in at.info])


def _raise_db():
    raise data.AppDataError("OperationalError")


def test_app_renders_both_tabs(loaders):
    at = _run()
    assert [t.label for t in at.tabs] == ["Province PM2.5", "Pipeline reliability"]
    assert not at.error
    assert len(at.dataframe) >= 2
    assert len(at.metric) == 3


def test_app_shows_missing_badge_not_zero(loaders):
    at = _run()
    table = next(f for f in _tables(at) if "Province" in f.columns)
    beta = table[table["Province"] == "Beta"].iloc[0]
    assert "missing" in beta["Status"]
    assert pd.isna(beta["PM2.5 daily mean"])


def test_app_marks_open_day_provisional(loaders):
    at = _run()
    assert "provisional" in _text(at)


def test_app_survives_data_error(loaders, monkeypatch):
    monkeypatch.setattr(data, "load_province_day", _raise_db)
    at = _run()
    assert len(at.error) == 1
    assert "OperationalError" in at.error[0].value
    assert "@" not in _text(at) and "localhost" not in _text(at)
    assert len(at.metric) == 3  # the other tab still renders


def test_app_handles_empty_views(loaders, monkeypatch):
    empties = {"load_province_day": data.PROVINCE_COLUMNS, "load_collection_day": data.COLLECTION_COLUMNS,
               "load_rejections_day": data.REJECTIONS_COLUMNS, "load_source_coverage_day": data.COVERAGE_COLUMNS,
               "load_pipeline_status": data.PIPELINE_COLUMNS}
    for name, columns in empties.items():
        monkeypatch.setattr(data, name, lambda columns=columns: pd.DataFrame(columns=columns))
    at = _run()
    assert not at.error
    info = [el.value for el in at.info]
    assert "No province data yet." in info
    assert "No pipeline status yet." in info


def test_app_isolates_a_failed_section(loaders, monkeypatch):
    monkeypatch.setattr(data, "load_collection_day", _raise_db)
    at = _run()
    assert len(at.error) == 1
    assert any("Province" in f.columns for f in _tables(at))


def _dbt_age(monkeypatch, loaders, hours):
    aged = loaders["load_pipeline_status"].copy()
    aged["last_dbt_run_ok_at"] = aged["as_of"] - pd.Timedelta(hours=hours)
    monkeypatch.setattr(data, "load_pipeline_status", lambda: aged)
    return _run()


def test_app_shows_late_dbt_tile(loaders, monkeypatch):
    at = _dbt_age(monkeypatch, loaders, hours=40)  # between the 36 h warn and 72 h error thresholds
    assert any(m.value == "late" for m in at.metric)


def test_app_shows_stale_dbt_tile_above_error_threshold(loaders, monkeypatch):
    at = _dbt_age(monkeypatch, loaders, hours=80)
    assert any(m.value == "stale" for m in at.metric)


def test_app_lists_a_province_with_no_row_on_the_picked_day(loaders, monkeypatch):
    # Gamma has a row only on the open day, so on the closed default day it must show as missing
    extra = loaders["load_province_day"]
    gamma = pd.DataFrame([_province("2026-12-23", "Gamma", pm=9.0, closed=False)])
    both = pd.concat([extra, gamma], ignore_index=True)
    monkeypatch.setattr(data, "load_province_day", lambda: both)
    at = _run()
    table = next(f for f in _tables(at) if "Province" in f.columns)
    gamma_row = table[table["Province"] == "Gamma"].iloc[0]
    assert "missing" in gamma_row["Status"]
    assert pd.isna(gamma_row["PM2.5 daily mean"])


def test_app_marks_open_day_when_it_is_the_default(loaders, monkeypatch):
    open_only = pd.DataFrame([_province("2026-12-23", "Alpha", pm=10.0, closed=False)], columns=data.PROVINCE_COLUMNS)
    monkeypatch.setattr(data, "load_province_day", lambda: open_only)
    at = _run()  # no closed day, so the picker defaults to the open day
    table = next(f for f in _tables(at) if "Province" in f.columns)
    assert "provisional" in table["Status"].iloc[0]
    assert "provisional" in at.get("vega_lite_chart")[0].proto.spec


def test_app_marks_open_day_when_picked(loaders):
    at = AppTest.from_file(APP, default_timeout=30).run()
    at.date_input[0].set_value(pd.Timestamp("2026-12-23").date()).run()
    assert not at.exception
    table = next(f for f in _tables(at) if "Province" in f.columns)
    assert "provisional" in table["Status"].iloc[0]


def test_app_shows_attribution(loaders):
    at = _run()
    assert any(render.ATTRIBUTION in c.value for c in at.caption)


def test_app_scrubs_host_text_from_a_real_loader_error(monkeypatch):
    # the real loaders run here; only the connection is faked, so the scrub in data.py is exercised end to end
    import psycopg

    def refuse(dsn=None):
        raise psycopg.OperationalError("could not connect to db.example.supabase.co at 203.0.113.5")

    monkeypatch.setattr(data, "connect_app", refuse)
    at = _run()
    text = _text(at)
    assert len(at.error) >= 1
    assert "db.example.supabase.co" not in text and "203.0.113.5" not in text
    assert "OperationalError" in text


def test_app_shows_legend_unit_note_and_one_status_load(loaders, monkeypatch):
    calls = []
    real = data.load_pipeline_status
    monkeypatch.setattr(data, "load_pipeline_status", lambda: calls.append(1) or real())
    at = AppTest.from_file(APP, default_timeout=30).run()
    assert not at.exception
    assert render.UNIT_NOTE in _text(at)
    assert all(meaning in at.markdown[i].value for _, meaning in render.LEGEND
               for i in [next(j for j, m in enumerate(at.markdown) if "| Badge |" in m.value)])
    assert len(calls) == 1


def test_faded_bar_caption_only_when_the_window_has_an_open_day(loaders, monkeypatch):
    assert "faded bar" in _text(_run())
    closed_only = pd.DataFrame([_province("2026-12-22", "Alpha", pm=10.0)], columns=data.PROVINCE_COLUMNS)
    monkeypatch.setattr(data, "load_province_day", lambda: closed_only)
    st.cache_data.clear()
    assert "faded bar" not in _text(_run())
