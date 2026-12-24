"""Pure render logic for the public app: labels, trust text, gap-preserving series, chart spec, freshness state.

No Streamlit and no database here, so every rule is unit-tested.
"""

from datetime import date, timedelta, timezone

import pandas as pd

BANGKOK = timezone(timedelta(hours=7), "ICT")  # fixed offset: Thailand has no DST
STATUS_TTL = 60  # seconds: pipeline status is never cached longer, so a stale tile stays visible
DATA_TTL = 300

# (warn, error) in minutes; the poll and history pairs must equal dbt/models/staging/sources.yml (tested)
THRESHOLDS = {
    "poll": (75, 360),
    "history": (18 * 60, 36 * 60),
    "dbt": (36 * 60, 72 * 60),  # app-only: a stale dbt-run tile is the dead-build detector
}

STATUS_LABELS = {
    "complete": "complete (22+ of 24 hours with valid readings)",
    "partial": "partial (12-21 of 24 hours with valid readings)",
    "missing": "missing (too few valid hours or no station)",
    "archive": "archive (yearly archive, no hour count)",
}

# verbatim from docs/findings/terms.md (attribution wording used by the app)
ATTRIBUTION = 'Data: Pollution Control Department (กรมควบคุมมลพิษ), Air4Thai; yearly station archive: Pollution Control Department via data.go.th (the right to use the data is subject to the terms and conditions for DGA Open Government License). Province daily values are computed by this project from station readings; they are not official AQI and carry no warranty.'

LEGEND = [
    ("complete", "22+ of 24 hours with valid readings"),
    ("partial", "12-21 of 24 hours with valid readings"),
    ("missing", "too few valid hours or no station: no number is shown"),
    ("archive", "yearly archive, no hour count"),
    ("provisional", "today, not closed"),
]
UNIT_NOTE = ("PM2.5 daily mean: the mean of station-day means over the Bangkok day, in µg/m³ "
             "(the unit as published by the source; not independently confirmed).")

MISSING_TEXT = "no readings for this day (missing)"


def badge(status: str, day_closed: bool) -> str:
    label = STATUS_LABELS.get(status, "unknown status")
    return label if day_closed else f"{label}, provisional"


def _stations(n: int) -> str:
    return f"{n} station" + ("" if n == 1 else "s")


# the mart tags every non-archive day 'live'; its hourly values come from the history service
SOURCE_LABELS = {"live": "hourly history service"}


def trust_text(row: pd.Series) -> str:
    # absent days (from province_series) have NaN stations and no source: missing, never archive
    if pd.isna(row["stations_used"]):
        return MISSING_TEXT
    stations = _stations(int(row["stations_used"]))
    if row["source"] == "archive":
        return f"yearly archive, no hour count, {stations}"
    if pd.isna(row["hours_behind"]):
        return MISSING_TEXT
    # the mart column hours_behind counts valid hours, not hours behind
    return f"{int(row['hours_behind'])} of 24 hours with valid readings, {stations}, {SOURCE_LABELS.get(row['source'], row['source'])}"


def latest_closed_day(df: pd.DataFrame) -> date | None:
    closed = df[df["day_closed"].astype(bool)]
    if closed.empty:
        return None
    return pd.to_datetime(closed["date_bkk"]).max().date()


def province_series(df: pd.DataFrame, province: str, days: int) -> pd.DataFrame:
    if df.empty:
        return pd.DataFrame(columns=df.columns)
    rows = df[df["province"] == province].copy()
    rows["date_bkk"] = pd.to_datetime(rows["date_bkk"])
    # shortcut: live and archive never overlap for one province-day in the mart; if they ever do, keep the last
    rows = rows.drop_duplicates("date_bkk", keep="last").set_index("date_bkk")
    end = pd.to_datetime(df["date_bkk"]).max()
    series = rows.reindex(pd.date_range(end=end, periods=days, freq="D"))
    series.index.name = "date_bkk"
    series["status"] = series["status"].fillna("missing")
    series["day_closed"] = series["day_closed"].fillna(True)  # an absent day is in the past
    return series.reset_index()


def province_chart_spec(series: pd.DataFrame) -> dict:
    values = [
        {
            "date_bkk": pd.Timestamp(r["date_bkk"]).date().isoformat(),
            "pm25_mean": None if pd.isna(r["pm25_mean"]) else float(r["pm25_mean"]),
            "status": r["status"],
            "day_closed": bool(r["day_closed"]),
        }
        for r in series.to_dict("records")
    ]
    missing = [v for v in values if v["status"] == "missing"]
    # UTC time unit: 'YYYY-MM-DD' strings must not shift a day in a viewer's local timezone
    x = {"field": "date_bkk", "type": "temporal", "timeUnit": "utcyearmonthdate", "title": "Bangkok day"}
    return {
        "$schema": "https://vega.github.io/schema/vega-lite/v5.json",
        "data": {"values": values},
        "layer": [
            {
                "transform": [{"filter": "datum.status != 'missing'"}],
                "mark": "bar",
                "encoding": {
                    "x": x,
                    "y": {"field": "pm25_mean", "type": "quantitative", "title": "PM2.5 daily mean"},
                    "color": {"field": "status", "type": "nominal"},
                    # the open day is drawn faded and labelled, so a provisional number never reads as final
                    "opacity": {"condition": {"test": "!datum.day_closed", "value": 0.45}, "value": 1},
                },
            },
            {
                # one datum per missing day, drawn on the baseline so no bar or line crosses the gap
                "data": {"values": missing},
                "mark": {"type": "text", "text": "missing", "dy": -4},
                "encoding": {"x": x, "y": {"datum": 0}},
            },
            {
                "transform": [{"filter": "!datum.day_closed && datum.status != 'missing'"}],
                "mark": {"type": "text", "text": "provisional", "dy": -6},
                "encoding": {"x": x, "y": {"field": "pm25_mean", "type": "quantitative"}},
            },
        ],
    }


def freshness_state(age_minutes: float | None, warn: float, error: float) -> str:
    if age_minutes is None or pd.isna(age_minutes):
        return "unknown"
    if age_minutes <= warn:
        return "fresh"
    if age_minutes <= error:
        return "late"
    return "stale"


def age_minutes(as_of, ts) -> float | None:
    if pd.isna(ts) or pd.isna(as_of):
        return None
    return (pd.Timestamp(as_of) - pd.Timestamp(ts)).total_seconds() / 60


def fmt_time(ts) -> str:
    if ts is None or pd.isna(ts):
        return "unknown"
    t = pd.Timestamp(ts)
    if t.tzinfo is None:  # stored UTC; a naive value is UTC
        t = t.tz_localize("UTC")
    return t.tz_convert(BANGKOK).strftime("%Y-%m-%d %H:%M %Z")
