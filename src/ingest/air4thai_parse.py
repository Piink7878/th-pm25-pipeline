import math
from dataclasses import dataclass
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

BANGKOK = ZoneInfo("Asia/Bangkok")


@dataclass(frozen=True)
class StationHour:
    station_id: str
    hour_utc: datetime
    payload: dict


@dataclass(frozen=True)
class StationRef:
    station_id: str
    name_th: str | None
    name_en: str | None
    area_en: str | None
    province_label: str | None
    lat: float | None
    lon: float | None
    station_type: str | None


@dataclass
class ParsedPoll:
    hours: list[StationHour]
    stations: list[StationRef]
    rejected: dict[str, int]
    duplicates_in_payload: int
    feed_max_hour_utc: datetime | None


def _float_or_none(value):
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def _hour_utc(date_value, time_value):
    # strptime rejects 24:00 and garbage; minutes are floored to the hour
    if not isinstance(date_value, str) or not isinstance(time_value, str):
        raise ValueError("missing timestamp")
    local = datetime.strptime(
        f"{date_value.strip()} {time_value.strip()}", "%Y-%m-%d %H:%M"
    )
    return local.replace(minute=0, tzinfo=BANGKOK).astimezone(timezone.utc)


def _text_or_none(value):
    return value if isinstance(value, str) else None


def _province_label(area_en):
    if not isinstance(area_en, str) or not area_en:
        return None
    return " ".join(area_en.split(",")[-1].split()) or None


def _block(parent, key):
    # a malformed (non-dict) block behaves like a missing one
    value = parent.get(key)
    return value if isinstance(value, dict) else {}


def parse_payload(payload: dict) -> ParsedPoll:
    rejected = {"no_station_id": 0, "bad_timestamp": 0}
    duplicates = 0
    hours: dict[str, StationHour] = {}
    stations: dict[str, StationRef] = {}

    for raw in payload["stations"]:
        if not isinstance(raw, dict):
            rejected["no_station_id"] += 1
            continue
        raw_id = raw.get("stationID")
        station_id = raw_id.strip().lower() if isinstance(raw_id, str) else ""
        if not station_id:
            rejected["no_station_id"] += 1
            continue

        aqi_last = _block(raw, "AQILast")
        try:
            hour = _hour_utc(aqi_last.get("date"), aqi_last.get("time"))
        except (TypeError, ValueError):
            rejected["bad_timestamp"] += 1
            continue

        if station_id in hours:
            duplicates += 1
        pm25 = _block(aqi_last, "PM25")
        hours[station_id] = StationHour(
            station_id=station_id,
            hour_utc=hour,
            payload={
                "station_id": station_id,
                "date": aqi_last["date"].strip(),
                "time": aqi_last["time"].strip(),
                "pm25": pm25.get("value"),
                "aqi": pm25.get("aqi"),
                "color_id": pm25.get("color_id"),
            },
        )
        area_en = raw.get("areaEN") if isinstance(raw.get("areaEN"), str) else None
        stations[station_id] = StationRef(
            station_id=station_id,
            name_th=_text_or_none(raw.get("nameTH")),
            name_en=_text_or_none(raw.get("nameEN")),
            area_en=area_en,
            province_label=_province_label(area_en),
            lat=_float_or_none(raw.get("lat")),
            lon=_float_or_none(raw.get("long")),
            station_type=_text_or_none(raw.get("stationType")),
        )

    hour_values = list(hours.values())
    return ParsedPoll(
        hours=hour_values,
        stations=list(stations.values()),
        rejected=rejected,
        duplicates_in_payload=duplicates,
        feed_max_hour_utc=max((h.hour_utc for h in hour_values), default=None),
    )
