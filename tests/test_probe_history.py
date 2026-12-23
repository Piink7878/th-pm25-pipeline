import datetime as dt

import pytest

from scripts.probe_history import Probe, _sum_summaries, main, parse_args, summarize_response

GOOD_LABEL = "2026-12-01 05:00:00"
BAD_LABEL = "2026-12-01 05:30:00"


def _payload():
    return {
        "result": "success",
        "error": None,
        "stations": [
            {
                "stationID": "XX1t",
                "data": [
                    {"DATETIMEDATA": "2026-12-01 05:00:00", "PM25": 17.3},
                    {"DATETIMEDATA": "2026-12-01 06:00:00", "PM25": "23.9"},
                    {"DATETIMEDATA": "2026-12-01 07:00:00", "PM25": None},
                ],
            }
        ],
    }


def test_summarize_counts_value_types_and_nulls():
    result = summarize_response(_payload(), station_id="XX1t")
    assert result["top_level_keys"] == ["error", "result", "stations"]
    assert result["stations"] == 1
    assert result["data_rows"] == 3
    assert result["pm25_types"] == {"float": 1, "str": 1, "NoneType": 1}
    assert result["null_or_empty"] == 1
    assert result["stationid_matches_request"] is True


def test_summarize_flags_bad_label_format():
    payload = _payload()
    payload["stations"][0]["data"].append({"DATETIMEDATA": BAD_LABEL, "PM25": 5.0})
    result = summarize_response(payload, station_id="XX1t")
    assert result["labels_ok"] == 3
    assert result["labels_bad"] == 1


def test_summarize_never_contains_values():
    result = summarize_response(_payload(), station_id="XX1t")
    text = repr(result)
    for secret in ("17.3", "23.9", "2026-12-01", "05:00:00", "XX1t"):
        assert secret not in text


def test_main_requires_database_url(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(SystemExit, match="DATABASE_URL is empty"):
        main(["--target", "local"])


def test_request_ceiling_is_enforced():
    assert parse_args(["--max-requests", "500"]).max_requests == 80
    assert parse_args([]).max_requests == 60


class FakeResponse:
    def __init__(self, body=b"", status=200, headers=None):
        self.content = body
        self.status_code = status
        self.headers = headers or {}


def _fake_fetch(response, sent):
    def fetch(params):
        sent.append(params)
        return response

    return fetch


def _probe(fetch, max_requests=60):
    return Probe(fetch, max_requests=max_requests, delay=0, sleep=lambda _s: None)


def test_history_params_use_the_known_endpoint_keys():
    sent = []
    probe = _probe(_fake_fetch(FakeResponse(b'{"stations": []}'), sent))
    day = dt.date(2026, 12, 22)
    probe.get("XX1t", day, day)
    assert set(sent[0]) == {"stationID", "param", "type", "sdate", "edate", "stime", "etime"}
    assert sent[0] == {
        "stationID": "XX1t", "param": "PM25", "type": "hr",
        "sdate": "2026-12-22", "edate": "2026-12-22", "stime": "00", "etime": "23",
    }


def test_probe_counts_non_json_by_content_type_and_size():
    sent = []
    html = FakeResponse(b"<html>" + b"x" * 2000, headers={"Content-Type": "text/html; charset=utf-8"})
    probe = _probe(_fake_fetch(html, sent))
    day = dt.date(2026, 12, 22)
    assert probe.get("XX1t", day, day) is None
    assert probe.errors == {"not json: type=text/html size=1-10k": 1}


def test_probe_stops_at_the_request_budget():
    sent = []
    probe = _probe(_fake_fetch(FakeResponse(b"[]"), sent), max_requests=2)
    day = dt.date(2026, 12, 22)
    probe.get("XX1t", day, day)
    probe.get("XX1t", day, day)
    with pytest.raises(RuntimeError, match="budget"):
        probe.get("XX1t", day, day)


def test_empty_aggregate_does_not_claim_station_match():
    assert _sum_summaries([])["stationid_matches_request"] is None


def test_station_summary_object_is_not_a_data_row():
    payload = {
        "stations": [
            {
                "stationID": "XX1t",
                "data": [{"DATETIMEDATA": "2026-12-01 05:00:00", "PM25": 1.0}],
                "summary": {"PM25": {"avg": 2.0, "max": 3.0}},
            }
        ]
    }
    result = summarize_response(payload, station_id="XX1t")
    assert result["data_rows"] == 1
    assert result["labels_bad"] == 0
