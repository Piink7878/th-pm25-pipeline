import copy
import json
from datetime import datetime, timezone
from pathlib import Path

from src.ingest.air4thai_parse import parse_payload

FIXTURE = Path(__file__).parent / "fixtures" / "air4thai_sample.json"


def load_sample():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def station(station_id="TST09", date="2026-12-22", time="03:00", **overrides):
    row = {
        "stationID": station_id,
        "nameTH": "ทดสอบ",
        "nameEN": "Test Nine",
        "areaTH": "Test, Test Province",
        "areaEN": "Test, Test Province",
        "stationType": "GROUND",
        "lat": "13.5",
        "long": "100.5",
        "AQILast": {
            "date": date,
            "time": time,
            "PM25": {"color_id": "1", "aqi": "20", "value": "12.5"},
        },
    }
    row.update(overrides)
    return row


def only_hour(payload_station):
    parsed = parse_payload({"stations": [payload_station]})
    assert len(parsed.hours) == 1
    return parsed.hours[0]


def test_hour_utc_converts_bangkok_to_utc():
    hour = only_hour(station(date="2026-12-22", time="03:00"))
    assert hour.hour_utc == datetime(2026, 12, 21, 20, 0, tzinfo=timezone.utc)
    assert hour.hour_utc.tzinfo is not None


def test_bangkok_midnight_boundary():
    midnight = only_hour(station(date="2026-12-22", time="00:00"))
    assert midnight.hour_utc.isoformat() == "2026-12-21T17:00:00+00:00"
    late = only_hour(station(date="2026-12-21", time="23:00"))
    assert late.hour_utc.isoformat() == "2026-12-21T16:00:00+00:00"


def test_minutes_are_floored_to_the_hour():
    hour = only_hour(station(date="2026-12-22", time="03:40"))
    assert hour.hour_utc.isoformat() == "2026-12-21T20:00:00+00:00"


def test_missing_station_id_is_rejected_not_fatal():
    bad = station()
    del bad["stationID"]
    empty = station(station_id="   ")
    parsed = parse_payload({"stations": [bad, empty, station("TST08")]})
    assert parsed.rejected == {"no_station_id": 2, "bad_timestamp": 0}
    assert [h.station_id for h in parsed.hours] == ["tst08"]


def test_24_00_garbage_and_missing_date_are_bad_timestamp():
    no_date = station()
    del no_date["AQILast"]["date"]
    rows = [
        station("TST01", time="24:00"),
        station("TST02", date="", time="03:00"),
        station("TST03", date="abc", time="03:00"),
        no_date,
    ]
    parsed = parse_payload({"stations": rows})
    assert parsed.rejected == {"no_station_id": 0, "bad_timestamp": 4}
    assert parsed.hours == []


def test_null_pm25_block_keeps_row_with_none_values():
    row = station()
    row["AQILast"]["PM25"] = None
    hour = only_hour(row)
    assert hour.payload["pm25"] is None
    assert hour.payload["aqi"] is None
    assert hour.payload["color_id"] is None


def test_sentinel_pm25_string_is_kept_verbatim():
    row = station()
    row["AQILast"]["PM25"] = {"color_id": "0", "aqi": "-1", "value": "-1"}
    hour = only_hour(row)
    assert hour.payload["pm25"] == "-1"
    assert hour.payload["aqi"] == "-1"
    assert hour.payload["color_id"] == "0"


def test_station_id_is_normalised_in_row_and_payload():
    hour = only_hour(station(station_id="  TsT09 "))
    assert hour.station_id == "tst09"
    assert hour.payload["station_id"] == "tst09"


def test_duplicate_station_in_payload_last_wins_and_counted():
    first = station("TST07", time="01:00")
    last = station("tst07", time="02:00")
    parsed = parse_payload({"stations": [first, last]})
    assert parsed.duplicates_in_payload == 1
    assert parsed.rejected == {"no_station_id": 0, "bad_timestamp": 0}
    assert len(parsed.hours) == 1
    assert parsed.hours[0].payload["time"] == "02:00"


def test_payload_has_exactly_six_keys():
    hour = only_hour(station())
    assert set(hour.payload) == {"station_id", "date", "time", "pm25", "aqi", "color_id"}
    assert hour.payload["date"] == "2026-12-22"
    assert hour.payload["time"] == "03:00"


def test_province_label_is_last_area_en_segment_whitespace_collapsed():
    cases = {
        "Mueang,  Lamphun": "Lamphun",
        "Bangkok": "Bangkok",
        "Chon buri": "Chon buri",
    }
    for area, expected in cases.items():
        row = station(areaEN=area)
        ref = parse_payload({"stations": [row]}).stations[0]
        assert ref.province_label == expected


def test_station_ref_fields_come_from_feed():
    ref = parse_payload({"stations": [station()]}).stations[0]
    assert ref.station_id == "tst09"
    assert ref.name_th == "ทดสอบ"
    assert ref.name_en == "Test Nine"
    assert ref.area_en == "Test, Test Province"
    assert ref.station_type == "GROUND"
    assert ref.lat == 13.5
    assert ref.lon == 100.5


def test_feed_max_hour_utc_is_latest_row_hour():
    parsed = parse_payload(
        {"stations": [station("TST02", time="05:00"), station("TST01", time="03:00")]}
    )
    assert parsed.feed_max_hour_utc == datetime(2026, 12, 21, 22, 0, tzinfo=timezone.utc)


def test_feed_max_hour_utc_is_none_when_no_rows():
    assert parse_payload({"stations": []}).feed_max_hour_utc is None


def test_malformed_entries_never_crash_the_poll():
    valid = station("TST05", time="04:00")
    rows = [
        None,
        "TST77",
        42,
        {"stationID": "X", "AQILast": {"date": "2026-12-22", "time": "03:00", "PM25": "-"}},
        valid,
    ]
    parsed = parse_payload({"stations": rows})
    assert parsed.rejected == {"no_station_id": 3, "bad_timestamp": 0}
    by_id = {h.station_id: h for h in parsed.hours}
    assert set(by_id) == {"x", "tst05"}
    assert by_id["x"].payload["pm25"] is None
    assert by_id["x"].payload["aqi"] is None
    assert by_id["x"].payload["color_id"] is None


def test_non_dict_aqi_last_is_bad_timestamp_not_crash():
    row = station("TST04")
    row["AQILast"] = "2026-12-22 03:00"
    parsed = parse_payload({"stations": [row]})
    assert parsed.rejected == {"no_station_id": 0, "bad_timestamp": 1}
    assert parsed.hours == []


def test_non_str_area_en_gives_no_province():
    ref = parse_payload({"stations": [station(areaEN=5)]}).stations[0]
    assert ref.area_en is None
    assert ref.province_label is None


def test_whitespace_around_date_and_time_is_ignored():
    padded = only_hour(station(date="2026-12-22", time=" 03:00"))
    trailing = only_hour(station(date="2026-12-22", time="03:00 "))
    assert padded.hour_utc == trailing.hour_utc == datetime(
        2026, 12, 21, 20, 0, tzinfo=timezone.utc
    )
    assert padded.payload["time"] == "03:00"


def test_empty_and_garbage_time_are_bad_timestamp():
    parsed = parse_payload(
        {"stations": [station("TST01", time=""), station("TST02", time="abc")]}
    )
    assert parsed.rejected == {"no_station_id": 0, "bad_timestamp": 2}
    assert parsed.hours == []


def test_non_finite_lat_long_become_none():
    row = station(lat="nan", long="inf")
    ref = parse_payload({"stations": [row]}).stations[0]
    assert ref.lat is None
    assert ref.lon is None


def test_bad_last_occurrence_keeps_earlier_valid_row():
    good = station("TST06", time="02:00")
    bad = station("TST06", time="24:00")
    parsed = parse_payload({"stations": [good, bad]})
    assert parsed.rejected["bad_timestamp"] == 1
    assert parsed.duplicates_in_payload == 0
    assert len(parsed.hours) == 1
    assert parsed.hours[0].payload["time"] == "02:00"


def test_fixture_parses_three_stations_and_keeps_null_pm25():
    parsed = parse_payload(copy.deepcopy(load_sample()))
    assert len(parsed.stations) == 3
    assert len(parsed.hours) == 3
    assert parsed.rejected == {"no_station_id": 0, "bad_timestamp": 0}
    by_id = {h.station_id: h for h in parsed.hours}
    assert by_id["tst03"].payload["pm25"] is None
    assert by_id["tst01"].payload["pm25"] == "12.5"


def test_float_or_none_returns_none_on_overflow():
    from src.ingest.air4thai_parse import _float_or_none

    assert _float_or_none(10**400) is None


def test_dict_station_id_is_rejected_as_no_station_id():
    parsed = parse_payload({"stations": [station(station_id={"x": 1})]})
    assert parsed.rejected["no_station_id"] == 1
    assert parsed.hours == [] and parsed.stations == []


def test_non_string_name_and_type_fields_become_none():
    row = station()
    row["nameTH"] = ["not", "text"]
    row["nameEN"] = 42
    row["stationType"] = {"kind": "x"}
    ref = parse_payload({"stations": [row]}).stations[0]
    assert (ref.name_th, ref.name_en, ref.station_type) == (None, None, None)
