"""Read-only loaders for the public app. Each loader reads one `app` view and returns a DataFrame.

Errors leave this module as AppDataError carrying only the exception type name, so no host or DSN text reaches the page.
"""

import os
import sys
from pathlib import Path

import pandas as pd
import psycopg

from src.db import tls_kwargs

ROOT = Path(__file__).resolve().parents[1]
APP_CERT = str(ROOT / "certs" / "supabase-prod-ca-2021.crt")

PROVINCE_COLUMNS = ["province", "date_bkk", "source", "pm25_mean", "status", "hours_behind",
                    "stations_used", "day_closed", "built_at"]
COLLECTION_COLUMNS = ["date_bkk", "ok_polls", "expected_polls", "history_syncs_ok",
                      "history_syncs_failed", "history_revisions", "live_revisions", "stations_reporting"]
REJECTIONS_COLUMNS = ["date_bkk", "source", "reason", "rows"]
COVERAGE_COLUMNS = ["date_bkk", "live_station_hours", "history_station_hours", "both_station_hours",
                    "history_only_station_hours", "live_only_station_hours", "ok_polls", "expected_polls"]
PIPELINE_COLUMNS = ["as_of", "last_ok_poll_at", "last_history_sync_ok_at", "last_dbt_run_ok_at",
                    "last_dbt_run_github_run_id"]


class AppDataError(Exception):
    """str() is only the exception type name."""


def _secret_dsn() -> str:
    try:
        import streamlit as st

        return str(st.secrets["APP_DB_URL"])
    except Exception:
        return ""


def connect_app(dsn: str | None = None) -> psycopg.Connection:
    url = dsn or os.environ.get("APP_DB_URL") or _secret_dsn()
    if not url:
        raise ValueError("APP_DB_URL is not set")
    return psycopg.connect(url, connect_timeout=10, **tls_kwargs(url, APP_CERT, force_verify=True))


def _select(view: str, columns: list[str], dtypes: dict[str, str]) -> pd.DataFrame:
    # shortcut: one plain select per call, no paging. The province view holds the whole mart; the other
    # views are capped to the last 60 days in their SQL (raw retention).
    sql = f"select {', '.join(columns)} from app.{view}"
    try:
        with connect_app() as conn:
            rows = conn.execute(sql).fetchall()
        frame = pd.DataFrame(rows, columns=columns)
        for col, kind in dtypes.items():
            # numeric comes back as Decimal for numeric columns; a typed frame also holds for an empty result
            frame[col] = pd.to_datetime(frame[col]) if kind == "date" else pd.to_numeric(frame[col]).astype(kind)
    except Exception as exc:
        # owner-only server log: view, type and SQLSTATE; never the message, which can carry a host or user
        print(f"app data error: {view} {type(exc).__name__} sqlstate={getattr(exc, 'sqlstate', None)}", file=sys.stderr)
        raise AppDataError(type(exc).__name__) from None
    return frame


def load_province_day() -> pd.DataFrame:
    return _select("app_province_day", PROVINCE_COLUMNS, {"date_bkk": "date", "pm25_mean": "float64"})


def load_collection_day() -> pd.DataFrame:
    counts = {c: "int64" for c in COLLECTION_COLUMNS if c not in ("date_bkk",)}
    return _select("app_collection_day", COLLECTION_COLUMNS, {"date_bkk": "date", **counts})


def load_rejections_day() -> pd.DataFrame:
    return _select("app_rejections_day", REJECTIONS_COLUMNS, {"date_bkk": "date", "rows": "int64"})


def load_source_coverage_day() -> pd.DataFrame:
    counts = {c: "int64" for c in COVERAGE_COLUMNS if c != "date_bkk"}
    return _select("app_source_coverage_day", COVERAGE_COLUMNS, {"date_bkk": "date", **counts})


def load_pipeline_status() -> pd.DataFrame:
    return _select("app_pipeline_status", PIPELINE_COLUMNS, {})
