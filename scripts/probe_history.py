"""Probe the Air4Thai history service: response shape, limits and depth.

Reads station ids from ref.station (--target local only in practice), then sends at most
--max-requests GET requests, sequentially, with --delay seconds between them. Prints aggregates
only: no values, labels, hosts or data rows. Station ids are never printed.

Run: python -I scripts/probe_history.py --target local --max-requests 60 --delay 0.5
"""

import argparse
import datetime as dt
import json
import os
import re
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import requests  # noqa: E402

from src.probe.air4thai import AIR4THAI_URL  # noqa: E402
from src.target import add_target_argument, connect_target  # noqa: E402
from src.tls import ca_bundle  # noqa: E402

HISTORY_URL = AIR4THAI_URL.rsplit("/services/", 1)[0] + "/forweb/getHistoryData.php"
USER_AGENT = "th-pm25-pipeline (portfolio project)"
REQUEST_CEILING = 80
BKK = dt.timezone(dt.timedelta(hours=7))
LABEL_RE = re.compile(r"\d{4}-\d\d-\d\d \d\d:00:00")
DATE_PREFIX_RE = re.compile(r"\d{4}-\d\d-\d\d")
PM25_KEY = re.compile(r"pm.?25", re.I)
STATION_KEY = re.compile(r"station.?id", re.I)
RATE_HEADER = re.compile(r"rate|limit|retry", re.I)
PROBE_STATIONS = 20
RANGE_DAYS = (1, 7, 31, 60)
DEPTH_DATES = ("2026-11-01", "2026-08-01", "2026-01-01")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m scripts.probe_history")
    add_target_argument(parser)
    parser.add_argument("--max-requests", type=int, default=60)
    parser.add_argument("--delay", type=float, default=0.5)
    args = parser.parse_args(argv)
    args.max_requests = min(args.max_requests, REQUEST_CEILING)
    return args


def _walk(node, pred):
    """Yield every dict at any depth for which pred(dict) is true."""
    if isinstance(node, dict):
        if pred(node):
            yield node
        for value in node.values():
            yield from _walk(value, pred)
    elif isinstance(node, list):
        for item in node:
            yield from _walk(item, pred)


def _rows(payload):
    # a data row has a scalar PM25; a station's "summary" object also has a PM25 key, but its value is a dict
    return _walk(
        payload,
        lambda d: any(PM25_KEY.fullmatch(k) and not isinstance(v, dict) for k, v in d.items()),
    )


def _pm25(row):
    return next(v for k, v in row.items() if PM25_KEY.fullmatch(k))


def _label(row):
    return next((v for v in row.values() if isinstance(v, str) and DATE_PREFIX_RE.match(v)), None)


def _short(value) -> str:
    return value[:40] if isinstance(value, str) else type(value).__name__


def summarize_response(payload: object, station_id: str | None = None) -> dict:
    """Shape and value-type counts for one response. Never returns values or labels."""
    top = payload if isinstance(payload, dict) else {}
    rows = list(_rows(payload))
    values = [_pm25(r) for r in rows]
    labels = [_label(r) for r in rows]
    ok = [lab for lab in labels if lab and LABEL_RE.fullmatch(lab)]
    hours = sorted(int(lab[11:13]) for lab in ok)
    stations = list(_walk(payload, lambda d: any(STATION_KEY.fullmatch(k) for k in d)))
    ids = [v for s in stations for k, v in s.items() if STATION_KEY.fullmatch(k)]
    return {
        "top_level_keys": sorted(top),
        "result": _short(top.get("result")),
        "error": _short(top.get("error")),
        "stations": len(stations),
        "station_keys": sorted({k for s in stations for k in s}),
        "data_rows": len(rows),
        "data_row_keys": sorted({k for r in rows for k in r}),
        "pm25_types": dict(Counter(type(v).__name__ for v in values)),
        "null_or_empty": sum(v in (None, "") for v in values),
        "minus_one": sum(v == "-1" for v in values),
        "labels_ok": len(ok),
        "labels_bad": len(labels) - len(ok),
        "label_hour_min": hours[0] if hours else None,
        "label_hour_max": hours[-1] if hours else None,
        "stationid_matches_request": (
            None if station_id is None else bool(ids) and all(i == station_id for i in ids)
        ),
    }


def future_counts(payload: object, now_hour: dt.datetime) -> tuple[int, int]:
    """(rows labelled later than the current Bangkok hour, how many of them have a null value)."""
    future = nulls = 0
    for row in _rows(payload):
        label = _label(row)
        if not label or not LABEL_RE.fullmatch(label):
            continue
        when = dt.datetime.strptime(label, "%Y-%m-%d %H:%M:%S").replace(tzinfo=BKK)
        if when > now_hour:
            future += 1
            nulls += _pm25(row) in (None, "")
    return future, nulls


def history_params(station_id: str, sdate: dt.date, edate: dt.date) -> dict:
    """Query string of the history endpoint (taken from the earlier investigation's working probe)."""
    return {
        "stationID": station_id,
        "param": "PM25",
        "type": "hr",
        "sdate": sdate.isoformat(),
        "edate": edate.isoformat(),
        "stime": "00",
        "etime": "23",
    }


def _http_fetch(verify: str):
    def fetch(params: dict):
        return requests.get(
            HISTORY_URL, params=params, headers={"User-Agent": USER_AGENT}, timeout=20, verify=verify
        )

    return fetch


def _size_bucket(n: int) -> str:
    return "0" if n == 0 else "<1k" if n < 1_000 else "1-10k" if n < 10_000 else ">=10k"


class Probe:
    """Sequential, budgeted GET to the history endpoint. Errors are counted by type, never printed with text."""

    def __init__(self, fetch, max_requests: int, delay: float, sleep=time.sleep):
        self.fetch = fetch
        self.max_requests = max_requests
        self.delay = delay
        self.sleep = sleep
        self.sent = 0
        self.errors: Counter = Counter()
        self.rate_headers: set[str] = set()
        self.elapsed = 0.0

    def get(self, station_id: str, sdate: dt.date, edate: dt.date):
        if self.sent >= self.max_requests:
            raise RuntimeError("request budget exhausted")
        if self.sent:
            self.sleep(self.delay)
        self.sent += 1
        began = time.monotonic()
        try:
            resp = self.fetch(history_params(station_id, sdate, edate))
        except requests.RequestException as exc:
            self.errors[type(exc).__name__] += 1
            return None
        finally:
            self.elapsed += time.monotonic() - began
        self.rate_headers |= {h for h in resp.headers if RATE_HEADER.search(h)}
        if resp.status_code != 200:
            self.errors[f"HTTP {resp.status_code}"] += 1
            return None
        try:
            return json.loads(resp.content)
        except ValueError:
            # content type and size bucket only: enough to tell an HTML error page from an empty body
            ctype = str(resp.headers.get("Content-Type", "none")).split(";")[0].strip().lower()
            self.errors[f"not json: type={ctype} size={_size_bucket(len(resp.content))}"] += 1
            return None


def _print(section: str, mapping: dict) -> None:
    for key, value in mapping.items():
        print(f"[{section}] {key}={value}")


def _sum_summaries(summaries: list[dict]) -> dict:
    total = Counter()
    for s in summaries:
        total.update(s["pm25_types"])
    hours_min = [s["label_hour_min"] for s in summaries if s["label_hour_min"] is not None]
    hours_max = [s["label_hour_max"] for s in summaries if s["label_hour_max"] is not None]
    return {
        "responses": len(summaries),
        "stations": sum(s["stations"] for s in summaries),
        "data_rows": sum(s["data_rows"] for s in summaries),
        "pm25_types": dict(total),
        "null_or_empty": sum(s["null_or_empty"] for s in summaries),
        "labels_ok": sum(s["labels_ok"] for s in summaries),
        "labels_bad": sum(s["labels_bad"] for s in summaries),
        "label_hour_min": min(hours_min, default=None),
        "label_hour_max": max(hours_max, default=None),
        "top_level_keys": sorted({k for s in summaries for k in s["top_level_keys"]}),
        "data_row_keys": sorted({k for s in summaries for k in s["data_row_keys"]}),
        "stationid_matches_request": (
            None if not summaries else all(s["stationid_matches_request"] for s in summaries)
        ),
    }


def run_probes(probe: Probe, station_ids: list[str]) -> None:
    now_hour = dt.datetime.now(BKK).replace(minute=0, second=0, microsecond=0)
    today = now_hour.date()
    yesterday = today - dt.timedelta(days=1)  # the last complete Bangkok day

    # (a) 20 stations, 2-day window ending yesterday
    sample = station_ids[:PROBE_STATIONS]
    responses = {sid: probe.get(sid, yesterday - dt.timedelta(days=1), yesterday) for sid in sample}
    summaries = [summarize_response(p, sid) for sid, p in responses.items() if p is not None]
    with_rows = sum(1 for s in summaries if s["data_rows"] > 0)
    _print("a", {"stations_probed": len(sample), "stations_with_rows": with_rows})
    _print("a", _sum_summaries(summaries))

    # (b) one station, ranges of n complete days ending yesterday
    first = station_ids[0]
    ranges = {}
    for days in RANGE_DAYS:
        payload = probe.get(first, yesterday - dt.timedelta(days=days - 1), yesterday)
        ranges[days] = payload
        rows = summarize_response(payload, first)["data_rows"] if payload is not None else None
        ratio = round(rows / (24 * days), 3) if rows is not None else None
        _print("b", {f"range_{days}d_rows": rows, f"range_{days}d_rows_per_day": ratio})

    # (c) today's labels, including hours after the current Bangkok hour
    today_payload = probe.get(first, today, today)
    if today_payload is not None:
        future, future_nulls = future_counts(today_payload, now_hour)
        _print("c", {"rows_later_than_now_hour": future, "of_which_null": future_nulls})

    # (d) station id case: opposite-case id for the same 1-day window as b
    other = first.lower() if first != first.lower() else first.upper()
    flipped = probe.get(other, yesterday, yesterday)
    flipped_rows = summarize_response(flipped, other)["data_rows"] if flipped is not None else None
    one_day = ranges[1]
    original_rows = summarize_response(one_day, first)["data_rows"] if one_day is not None else None
    _print("d", {"original_case_rows": original_rows, "flipped_case_rows": flipped_rows})

    # (f) depth: one-day windows at fixed dates in the past
    for text in DEPTH_DATES:
        day = dt.date.fromisoformat(text)
        payload = probe.get(first, day, day)
        rows = summarize_response(payload, first)["data_rows"] if payload is not None else None
        _print("f", {f"{text}_rows": rows})

    _print("e", {"rate_headers": sorted(probe.rate_headers) or "none"})
    _print("run", {"requests_sent": probe.sent, "elapsed_s": round(probe.elapsed, 1)})
    if probe.errors:
        _print("run", {f"error_{k}": v for k, v in probe.errors.items()})


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    with connect_target(args.target) as conn:
        station_ids = [
            r[0]
            for r in conn.execute(
                "select station_id from ref.station "
                "where station_type is distinct from 'MOBILE' order by station_id"
            ).fetchall()
        ]
    if not station_ids:
        print("no stations in ref.station: run python -m src.ingest.live first")
        return 1
    bundle = None
    try:
        bundle = ca_bundle()
        run_probes(Probe(_http_fetch(bundle), args.max_requests, args.delay), station_ids)
    except Exception as exc:
        # exception text can contain the host or DSN, so only the type is printed
        print(f"failed: {type(exc).__name__}")
        return 1
    finally:
        if bundle:
            os.remove(bundle)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
