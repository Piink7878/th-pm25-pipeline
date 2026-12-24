from datetime import date
from pathlib import Path

import pandas as pd
import pytest
import yaml

from app import render

ROOT = Path(__file__).resolve().parents[1]


def _row(**kw):
    base = {"province": "P", "date_bkk": "2026-12-20", "source": "live", "pm25_mean": 20.0,
            "status": "complete", "hours_behind": 23, "stations_used": 3, "day_closed": True}
    return pd.Series({**base, **kw})


def _frame(rows):
    return pd.DataFrame(rows, columns=["province", "date_bkk", "source", "pm25_mean", "status",
                                       "hours_behind", "stations_used", "day_closed"])


def test_badge_marks_open_day_provisional():
    assert "provisional" in render.badge("complete", day_closed=False)
    assert "provisional" not in render.badge("complete", day_closed=True)
    assert render.badge("missing", True) == render.STATUS_LABELS["missing"]


def test_series_keeps_missing_days_as_gaps():
    days = ["2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04", "2026-12-05"]
    present = [days[0], days[2], days[4]]
    df = _frame([("P", d, "live", 10.0, "complete", 23, 2, True) for d in present])
    out = render.province_series(df, "P", days=5)
    assert len(out) == 5
    absent = out[~out["date_bkk"].isin(pd.to_datetime(present))]
    assert len(absent) == 2
    assert absent["pm25_mean"].isna().all()
    assert (absent["status"] == "missing").all()
    assert not (out["pm25_mean"] == 0).any()


def test_series_absent_days_are_not_provisional():
    df = _frame([("P", "2026-12-05", "live", 10.0, "partial", 14, 1, False)])
    out = render.province_series(df, "P", days=3)
    absent = out[out["pm25_mean"].isna()]
    assert len(absent) == 2
    assert absent["day_closed"].map(bool).all()
    assert all("provisional" not in render.badge(r["status"], r["day_closed"]) for _, r in absent.iterrows())
    open_day = out.iloc[-1]
    assert "provisional" in render.badge(open_day["status"], open_day["day_closed"])


def test_province_series_empty_frame_keeps_columns():
    out = render.province_series(_frame([]), "P", days=5)
    assert out.empty
    assert list(out.columns) == list(_frame([]).columns)


def test_trust_text_missing_day_does_not_crash():
    row = _row(hours_behind=float("nan"), stations_used=float("nan"), source=float("nan"))
    assert render.trust_text(row) == render.MISSING_TEXT


def test_trust_text_missing_live_day_is_not_archive():
    row = _row(hours_behind=float("nan"), stations_used=0, source="live")
    assert render.trust_text(row) == render.MISSING_TEXT


def test_trust_text_archive_day_has_no_hour_count():
    row = _row(hours_behind=float("nan"), stations_used=2, source="archive")
    assert "archive" in render.trust_text(row) and "no hour count" in render.trust_text(row)


def test_trust_text_names_hours_and_stations():
    text = render.trust_text(_row(hours_behind=23, stations_used=3, source="live"))
    assert "23" in text and "3 stations" in text
    # the mart tags these days 'live', but the hourly values come from the history service
    assert "hourly history service" in text and "live" not in text


def test_trust_text_singular_station():
    assert "1 station," in render.trust_text(_row(stations_used=1))


def test_latest_closed_day_ignores_open_day():
    df = _frame([
        ("P", "2026-12-22", "live", 10.0, "complete", 23, 2, True),
        ("P", "2026-12-23", "live", 11.0, "partial", 14, 2, True),
        ("P", "2026-12-24", "live", 5.0, "partial", 3, 1, False),
    ])
    assert render.latest_closed_day(df) == date(2026, 12, 23)


def test_latest_closed_day_none_when_empty():
    assert render.latest_closed_day(_frame([])) is None


@pytest.mark.parametrize(
    "age, expected",
    [(None, "unknown"), (0, "fresh"), (75, "fresh"), (75.5, "late"), (360, "late"), (360.1, "stale")],
)
def test_freshness_state_thresholds(age, expected):
    assert render.freshness_state(age, warn=75, error=360) == expected


def test_thresholds_match_dbt_sources():
    sources = yaml.safe_load((ROOT / "dbt/models/staging/sources.yml").read_text(encoding="utf-8"))
    ops = {t["name"]: t for s in sources["sources"] if s["name"] == "ops" for t in s["tables"]}
    minutes = {"minute": 1, "hour": 60}

    def pair(table):
        fresh = ops[table]["freshness"]
        return (fresh["warn_after"]["count"] * minutes[fresh["warn_after"]["period"]],
                fresh["error_after"]["count"] * minutes[fresh["error_after"]["period"]])

    assert render.THRESHOLDS["poll"] == pair("poll_log")
    assert render.THRESHOLDS["history"] == pair("history_sync_log")
    assert render.THRESHOLDS["dbt"] == (36 * 60, 72 * 60)


def test_province_chart_spec_has_a_row_per_day_and_null_for_missing():
    df = _frame([("P", "2026-12-01", "live", 10.0, "complete", 23, 2, True),
                 ("P", "2026-12-03", "live", 12.5, "partial", 14, 2, True)])
    spec = render.province_chart_spec(render.province_series(df, "P", days=3))
    values = spec["data"]["values"]
    assert len(values) == 3
    assert values[1]["pm25_mean"] is None and values[1]["status"] == "missing"
    assert values[2]["pm25_mean"] == 12.5 and values[2]["status"] == "partial"
    missing_layer = spec["layer"][1]
    assert missing_layer["mark"]["text"] == "missing"
    assert missing_layer["encoding"]["y"] == {"datum": 0}
    assert [v["date_bkk"] for v in missing_layer["data"]["values"]] == ["2026-12-02"]
    assert all(layer["encoding"]["x"]["timeUnit"] == "utcyearmonthdate" for layer in spec["layer"])


def test_status_ttl_is_at_most_60s():
    assert render.STATUS_TTL <= 60
    assert render.DATA_TTL == 300


def test_attribution_is_a_nonempty_string():
    assert isinstance(render.ATTRIBUTION, str) and render.ATTRIBUTION


def test_age_minutes_and_time_format():
    as_of = pd.Timestamp("2026-12-24 02:00", tz="UTC")
    assert render.age_minutes(as_of, pd.Timestamp("2026-12-24 01:30", tz="UTC")) == 30
    assert render.age_minutes(as_of, None) is None
    assert render.fmt_time(as_of) == "2026-12-24 09:00 ICT"
    assert render.fmt_time(None) == "unknown"


def test_province_chart_spec_marks_open_day_provisional():
    df = _frame([("P", "2026-12-01", "live", 10.0, "complete", 23, 2, True),
                 ("P", "2026-12-02", "live", 11.0, "partial", 14, 2, False)])
    spec = render.province_chart_spec(render.province_series(df, "P", days=2))
    assert [v["day_closed"] for v in spec["data"]["values"]] == [True, False]
    assert "day_closed" in spec["layer"][0]["encoding"]["opacity"]["condition"]["test"]
    assert spec["layer"][2]["mark"]["text"] == "provisional"


def test_status_labels_use_the_legend_wording():
    assert "22+ of 24 hours with valid readings" in render.STATUS_LABELS["complete"]
    assert "12-21 of 24 hours with valid readings" in render.STATUS_LABELS["partial"]


def test_legend_meanings_match_the_status_labels():
    meanings = dict(render.LEGEND)
    for status in ("complete", "partial", "archive"):
        assert meanings[status] in render.STATUS_LABELS[status]
    assert meanings["missing"].split(":")[0] in render.STATUS_LABELS["missing"]
    assert [k for k, _ in render.LEGEND] == ["complete", "partial", "missing", "archive", "provisional"]


def test_unit_note_names_the_unit_and_its_basis():
    assert "µg/m³" in render.UNIT_NOTE and "not independently confirmed" in render.UNIT_NOTE
