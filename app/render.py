"""Pure render logic for the public app: labels, trust text, gap-preserving series, chart spec, freshness state.

No Streamlit and no database here, so every rule is unit-tested.
"""

from datetime import date

import pandas as pd

STATUS_TTL = 60  # seconds: pipeline status is never cached longer, so a stale tile stays visible
DATA_TTL = 300

# (warn, error) in minutes; the poll and history pairs must equal dbt/models/staging/sources.yml (tested)
THRESHOLDS = {
    "poll": (75, 360),
    "history": (18 * 60, 36 * 60),
    "dbt": (36 * 60, 72 * 60),  # app-only: a stale dbt-run tile is the dead-build detector
}

STATUS_LABELS = {
    "complete": "complete (22+ valid hours)",
    "partial": "partial (12-21 valid hours)",
    "missing": "missing (under 12 valid hours, no value shown)",
    "archive": "archive (yearly archive, no hour count)",
}

# placeholder: Task 4 sets the verbatim wording from docs/findings/terms.md
ATTRIBUTION = "ATTRIBUTION_PLACEHOLDER"


def badge(status: str, day_closed: bool) -> str:
    label = STATUS_LABELS.get(status, "unknown status")
    return label if day_closed else f"{label}, provisional"


def _stations(n: int) -> str:
    return f"{n} station" + ("" if n == 1 else "s")


def trust_text(row: pd.Series) -> str:
    stations = _stations(int(row["stations_used"]))
    if row["source"] == "archive" or pd.isna(row["hours_behind"]):
        return f"yearly archive, no hour count, {stations}"
    # the mart column hours_behind counts valid hours, not hours behind
    return f"{int(row['hours_behind'])} of 24 hours with valid readings, {stations}, {row['source']} source"


def latest_closed_day(df: pd.DataFrame) -> date | None:
    closed = df[df["day_closed"].astype(bool)]
    if closed.empty:
        return None
    return pd.to_datetime(closed["date_bkk"]).max().date()


def province_series(df: pd.DataFrame, province: str, days: int) -> pd.DataFrame:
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
        }
        for r in series.to_dict("records")
    ]
    return {
        "$schema": "https://vega.github.io/schema/vega-lite/v5.json",
        "data": {"values": values},
        "encoding": {"x": {"field": "date_bkk", "type": "temporal", "title": "Bangkok day"}},
        "layer": [
            {
                "transform": [{"filter": "datum.status != 'missing'"}],
                "mark": "bar",
                "encoding": {
                    "y": {"field": "pm25_mean", "type": "quantitative", "title": "PM2.5 daily mean"},
                    "color": {"field": "status", "type": "nominal"},
                },
            },
            {
                "transform": [{"filter": "datum.status == 'missing'"}],
                "mark": {"type": "text", "text": "missing", "dy": -4},
                "encoding": {"y": {"value": 0}},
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
