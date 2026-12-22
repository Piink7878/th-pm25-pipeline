import json
from pathlib import Path
from unittest import mock

import pytest
import requests

from src.probe.air4thai import ProbeError, fetch_live, summarize

FIXTURE = Path(__file__).parent / "fixtures" / "air4thai_sample.json"


def load_sample():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def mocked_response(body, content_type="application/json", status=200):
    if isinstance(body, str):
        body = body.encode("utf-8")
    resp = mock.Mock()
    resp.status_code = status
    resp.headers = {"Content-Type": content_type}
    resp.content = body
    return resp


def test_summarize_counts_usable_stations():
    result = summarize(load_sample())
    assert result["stations"] == 3
    assert result["stations_with_pm25"] == 2


def test_summarize_reports_missing_station_id():
    payload = load_sample()
    assert summarize(payload)["has_station_id"] is True
    del payload["stations"][1]["stationID"]
    assert summarize(payload)["has_station_id"] is False


def test_summarize_reports_timestamp_presence():
    payload = load_sample()
    assert summarize(payload)["has_timestamp"] is True
    del payload["stations"][0]["AQILast"]["time"]
    assert summarize(payload)["has_timestamp"] is False


def test_summarize_reports_province_mapping():
    result = summarize(load_sample())
    assert result["province_mapped"] == 3
    assert result["provinces"] == 3


def test_summarize_lists_station_fields():
    result = summarize(load_sample())
    assert "stationID" in result["fields"]
    assert "AQILast" in result["fields"]


def test_fetch_live_rejects_html_body_even_with_200():
    html = "<!DOCTYPE html><html><body>maintenance</body></html>"
    with mock.patch(
        "src.probe.air4thai.requests.get",
        return_value=mocked_response(html, content_type="application/json"),
    ):
        with pytest.raises(ProbeError):
            fetch_live("https://example.invalid/feed")


def test_fetch_live_accepts_json_labelled_text_html():
    body = json.dumps(load_sample())
    with mock.patch(
        "src.probe.air4thai.requests.get",
        return_value=mocked_response(body, content_type="text/html; charset=UTF-8"),
    ):
        payload = fetch_live("https://example.invalid/feed")
    assert payload["stations"][0]["stationID"] == "TST01"


def test_fetch_live_rejects_json_without_stations_list():
    with mock.patch(
        "src.probe.air4thai.requests.get",
        return_value=mocked_response('{"error": "no data"}'),
    ):
        with pytest.raises(ProbeError):
            fetch_live("https://example.invalid/feed")


def test_fetch_live_wraps_request_errors_without_host():
    err = requests.exceptions.SSLError(
        "HTTPSConnectionPool(host='air4thai.pcd.go.th', port=443): certificate verify failed"
    )
    with mock.patch("src.probe.air4thai.requests.get", side_effect=err):
        with pytest.raises(ProbeError) as excinfo:
            fetch_live("https://air4thai.pcd.go.th/services/getNewAQI_JSON.php")
    assert "air4thai.pcd.go.th" not in str(excinfo.value)
    assert "SSLError" in str(excinfo.value)


def test_summarize_treats_null_pm25_block_as_missing():
    payload = load_sample()
    payload["stations"][0]["AQILast"]["PM25"] = None
    result = summarize(payload)
    assert result["stations"] == 3
    assert result["stations_with_pm25"] == 1


def test_fetch_live_passes_verify_to_requests():
    with mock.patch(
        "src.probe.air4thai.requests.get",
        return_value=mocked_response(json.dumps(load_sample())),
    ) as get:
        fetch_live("https://example.invalid/feed", verify="/tmp/ca.pem")
    assert get.call_args.kwargs["verify"] == "/tmp/ca.pem"
