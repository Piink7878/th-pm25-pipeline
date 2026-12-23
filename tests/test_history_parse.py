from datetime import datetime, timedelta, timezone

import pytest

from src.ingest.history_parse import HistoryError, label_to_utc, parse_history

NOW = datetime(2026, 12, 23, 10, 0, tzinfo=timezone.utc)


def _payload(rows, station_id="XX1t"):
    # the real station object also carries a "summary" sibling whose PM25 is a dict, not a reading
    return {"result": "success", "error": None,
            "stations": [{"stationID": station_id, "data": rows,
                          "summary": {"PM25": {"min": 1.0, "max": 2.0, "avg": 1.5}}}]}


def _row(label, value=17.3):
    return {"DATETIMEDATA": label, "PM25": value}


def test_label_is_bangkok_hour_converted_to_utc():
    assert label_to_utc("2026-12-22 00:00:00") == datetime(2026, 12, 21, 17, tzinfo=timezone.utc)
    assert label_to_utc("2026-12-22 23:00:00") == datetime(2026, 12, 22, 16, tzinfo=timezone.utc)


def test_hour_24_label_is_rejected():
    with pytest.raises(ValueError):
        label_to_utc("2026-12-22 24:00:00")
    parsed = parse_history(_payload([_row("2026-12-22 24:00:00")]), "XX1t", NOW)
    assert parsed.hours == []
    assert parsed.rejected["bad_timestamp"] == 1


def test_empty_data_array_is_not_a_failure():
    parsed = parse_history(_payload([]), "XX1t", NOW)
    assert parsed.hours == []
    assert sum(parsed.rejected.values()) == 0


def test_missing_stations_list_raises_history_error():
    with pytest.raises(HistoryError):
        parse_history({"result": "success", "error": None}, "XX1t", NOW)
    with pytest.raises(HistoryError):
        parse_history({"stations": "nope"}, "XX1t", NOW)


def test_station_mismatch_is_rejected():
    parsed = parse_history(_payload([_row("2026-12-22 10:00:00")], station_id="OTHER"), "XX1t", NOW)
    assert parsed.hours == []
    assert parsed.rejected["station_mismatch"] == 1


def test_station_id_match_is_case_insensitive():
    parsed = parse_history(_payload([_row("2026-12-22 10:00:00")], station_id="xx1T"), "XX1t", NOW)
    assert len(parsed.hours) == 1
    assert parsed.hours[0].station_id == "xx1t"


def test_future_hour_is_rejected_and_counted():
    # 18:00 BKK = 11:00Z is now + 1 h (allowed); 19:00 BKK = 12:00Z is beyond it
    rows = [_row("2026-12-23 18:00:00"), _row("2026-12-23 19:00:00")]
    parsed = parse_history(_payload(rows), "XX1t", NOW)
    assert [h.hour_utc for h in parsed.hours] == [datetime(2026, 12, 23, 11, tzinfo=timezone.utc)]
    assert parsed.rejected["future_hour"] == 1


def test_duplicate_label_last_wins_and_counted():
    rows = [_row("2026-12-22 10:00:00", 1.0), _row("2026-12-22 10:00:00", 2.0)]
    parsed = parse_history(_payload(rows), "XX1t", NOW)
    assert len(parsed.hours) == 1
    assert parsed.hours[0].payload == {"pm25": 2.0}
    assert parsed.rejected["duplicate_in_response"] == 1


def test_null_value_is_kept_not_rejected():
    parsed = parse_history(_payload([_row("2026-12-22 10:00:00", None)]), "XX1t", NOW)
    assert len(parsed.hours) == 1
    assert parsed.hours[0].payload == {"pm25": None}
    assert sum(parsed.rejected.values()) == 0


def test_payload_keeps_value_as_received():
    rows = [_row("2026-12-22 10:00:00", "23.9"), _row("2026-12-22 11:00:00", 17)]
    parsed = parse_history(_payload(rows), "XX1t", NOW)
    values = {h.hour_utc: h.payload["pm25"] for h in parsed.hours}
    assert values[datetime(2026, 12, 22, 3, tzinfo=timezone.utc)] == "23.9"
    assert values[datetime(2026, 12, 22, 4, tzinfo=timezone.utc)] == 17
    assert all(set(h.payload) == {"pm25"} for h in parsed.hours)


def test_summary_object_is_never_parsed_as_a_row():
    parsed = parse_history(_payload([]), "XX1t", NOW)
    assert parsed.hours == []
    assert sum(parsed.rejected.values()) == 0


def test_station_mismatch_with_empty_data_counts_one_rejection():
    parsed = parse_history(_payload([], station_id="OTHER"), "XX1t", NOW)
    assert parsed.hours == []
    assert parsed.rejected["station_mismatch"] == 1
