"""Public app: how far to trust each province PM2.5 number, and how reliable the pipeline was.

Run: streamlit run app/streamlit_app.py   (reads APP_DB_URL from the environment or Streamlit secrets)
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import pandas as pd  # noqa: E402
import streamlit as st  # noqa: E402

from app import data, render  # noqa: E402

# Loaders are called through the module so tests can monkeypatch them.
# Each cached wrapper is cleared by the test fixture, since the cache lives for the whole process.


@st.cache_data(ttl=render.DATA_TTL)
def province_day() -> pd.DataFrame:
    return data.load_province_day()


@st.cache_data(ttl=render.DATA_TTL)
def collection_day() -> pd.DataFrame:
    return data.load_collection_day()


@st.cache_data(ttl=render.DATA_TTL)
def rejections_day() -> pd.DataFrame:
    return data.load_rejections_day()


@st.cache_data(ttl=render.DATA_TTL)
def source_coverage_day() -> pd.DataFrame:
    return data.load_source_coverage_day()


@st.cache_data(ttl=render.STATUS_TTL)
def pipeline_status() -> pd.DataFrame:
    return data.load_pipeline_status()


LEGEND = [
    ("complete", "22+ of 24 hours with valid readings"),
    ("partial", "12-21 of 24 hours with valid readings"),
    ("missing", "too few valid hours or no station: no number is shown"),
    ("archive", "yearly archive, no hour count"),
    ("provisional", "today, not closed"),
]
UNIT_NOTE = ("PM2.5 daily mean: the mean of station-day means over the Bangkok day, in µg/m³ "
             "(the unit as published by the source; not independently confirmed).")


def attempt(loader):
    """Run one section's loader. A failure returns the error, so only that section shows it."""
    try:
        return loader(), None
    except data.AppDataError as exc:
        return None, exc


def show_error(label: str, exc: Exception) -> None:
    st.error(f"{label} could not be loaded (error type: {exc}). Reload the page in a minute to retry.")


def age_text(age: float | None) -> str:
    if age is None:
        return "no successful run recorded"
    return f"{age:.0f} min ago" if age < 120 else f"{age / 60:.1f} h ago"


def province_tab(df: pd.DataFrame) -> None:
    if df.empty:
        st.info("No province data yet.")
        return
    days = pd.to_datetime(df["date_bkk"]).dt.date
    default = render.latest_closed_day(df) or days.max()
    picked = st.date_input("Bangkok day", value=default, min_value=days.min(), max_value=days.max())
    rows = df[days == picked]
    st.subheader(f"Province PM2.5 on {picked}")
    if rows.empty:
        st.info("No rows for this day.")
    else:
        # every known province appears on the picked day; one with no row there is missing, not dropped
        closed = bool(rows["day_closed"].astype(bool).all())
        day = pd.DataFrame({"province": sorted(df["province"].unique())}).merge(rows, on="province", how="left")
        day["status"] = day["status"].fillna("missing")
        day["day_closed"] = day["day_closed"].fillna(closed).astype(bool)
        day = day.sort_values("pm25_mean", ascending=False, na_position="last")
        st.dataframe(pd.DataFrame({
            "Province": day["province"].values,
            "PM2.5 daily mean": day["pm25_mean"].values,
            "Status": [render.badge(s, c) for s, c in zip(day["status"], day["day_closed"])],
            "Hours and stations": [render.trust_text(r) for _, r in day.iterrows()],
        }), hide_index=True)
        st.caption(UNIT_NOTE)
        st.caption("A missing province shows no number: its day had too few valid hours or no station.")

    province = st.selectbox("Province", sorted(df["province"].unique()))
    series = render.province_series(df, province, 30)
    st.subheader(f"{province}: last 30 days")
    st.vega_lite_chart(spec=render.province_chart_spec(series))
    st.caption("Bars are the daily mean; a gap is a day with no number (missing), never zero. "
               "The faded bar is today, not closed (provisional).")
    st.dataframe(pd.DataFrame({
        "Bangkok day": series["date_bkk"].dt.date,
        "PM2.5 daily mean": series["pm25_mean"].values,
        "Status": [render.badge(s, bool(c)) for s, c in zip(series["status"], series["day_closed"])],
        "Hours and stations": [render.trust_text(r) for _, r in series.iterrows()],
    }), hide_index=True)


def chart(frame: pd.DataFrame, note: str) -> None:
    if frame.empty:
        st.info("No rows in the last 60 days.")
        return
    st.bar_chart(frame)
    st.caption(note)


def reliability_tab(status: pd.DataFrame | None, status_error: Exception | None) -> None:
    st.subheader("Freshness")
    if status_error is not None:
        show_error("Pipeline status", status_error)
    elif status.empty:
        st.info("No pipeline status yet.")
    else:
        row = status.iloc[0]
        cols = st.columns(3)
        tiles = [("Poll", "poll", "last_ok_poll_at"), ("History sync", "history", "last_history_sync_ok_at"),
                 ("dbt build", "dbt", "last_dbt_run_ok_at")]
        for col, (label, key, field) in zip(cols, tiles):
            age = render.age_minutes(row["as_of"], row[field])
            state = render.freshness_state(age, *render.THRESHOLDS[key])
            col.metric(label, state)
            col.caption(f"last ok {render.fmt_time(row[field])}, {age_text(age)}")
        st.caption("A stale dbt build tile means the scheduled build has stopped running.")

    coll, err = attempt(collection_day)
    if err is not None:
        show_error("Collection and revisions", err)
    else:
        st.subheader("Collection per day")
        if coll.empty:
            st.info("No rows in the last 60 days.")
        else:
            by_day = coll.set_index("date_bkk")
            hit = by_day["ok_polls"] / by_day["expected_polls"].where(by_day["expected_polls"] > 0)
            chart(hit.rename("poll hit rate").to_frame(),
                  "What this shows: the share of expected polls that succeeded, per Bangkok day.")
            chart(by_day[["history_syncs_ok", "history_syncs_failed"]],
                  "What this shows: history syncs that succeeded and failed, per day.")
            chart(by_day[["history_revisions", "live_revisions"]],
                  "What this shows: values the source later changed, per day, for history and live data.")
            chart(by_day[["stations_reporting"]],
                  "What this shows: how many stations reported on each day.")

    rejections, err = attempt(rejections_day)
    if err is not None:
        show_error("Rejected rows", err)
    else:
        st.subheader("Rejected rows by reason")
        for source in ("live", "history"):
            sub = rejections[rejections["source"] == source]
            st.markdown(f"**{source}**")
            if sub.empty:
                st.info("No rejected rows in the last 60 days.")
            else:
                chart(sub.pivot_table(index="date_bkk", columns="reason", values="rows", aggfunc="sum",
                                      fill_value=0),
                      "What this shows: rows the pipeline refused, by reason, per day.")

    cov, err = attempt(source_coverage_day)
    if err is not None:
        show_error("Source coverage", err)
    else:
        st.subheader("Source coverage")
        if cov.empty:
            st.info("No rows in the last 60 days.")
        else:
            total = cov[["both_station_hours", "history_only_station_hours", "live_only_station_hours"]].sum(axis=1)
            total = total.where(total > 0)
            shares = pd.DataFrame({
                "both sources": cov["both_station_hours"].values / total.values,
                "history only": cov["history_only_station_hours"].values / total.values,
                "live only": cov["live_only_station_hours"].values / total.values,
            }, index=cov["date_bkk"])
            chart(shares, "What this shows: each station-hour's source share per day. Older days are outside the "
                          "60-day raw window, so their history is not shown here.")


st.set_page_config(page_title="PM2.5 in Thai provinces", layout="wide")
st.title("How much PM2.5 was there in each Thai province, and how far can you trust it?")

# loaded once per rerun: the header's as-of time and the freshness tiles share this frame
status, status_error = attempt(pipeline_status)
as_of = render.fmt_time(status["as_of"].iloc[0]) if status is not None and not status.empty else "unknown"
st.caption(f"As of {as_of}")
st.caption(render.ATTRIBUTION)

with st.expander("How far to trust a number"):
    st.markdown("| Badge | Meaning |\n|---|---|\n" + "\n".join(f"| {k} | {v} |" for k, v in LEGEND))

tab_province, tab_reliability = st.tabs(["Province PM2.5", "Pipeline reliability"])
with tab_province:
    frame, err = attempt(province_day)
    if err is not None:
        show_error("Province data", err)
    else:
        province_tab(frame)
with tab_reliability:
    reliability_tab(status, status_error)
