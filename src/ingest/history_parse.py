from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

BANGKOK = ZoneInfo("Asia/Bangkok")
REJECT_REASONS = ("bad_timestamp", "station_mismatch", "future_hour", "duplicate_in_response")


class HistoryError(Exception):
    """A malformed history response: the request counts as failed."""


@dataclass(frozen=True)
class HistoryHour:
    station_id: str
    hour_utc: datetime
    payload: dict


@dataclass
class ParsedHistory:
    hours: list[HistoryHour]
    rejected: dict[str, int] = field(default_factory=lambda: dict.fromkeys(REJECT_REASONS, 0))


def label_to_utc(label: str) -> datetime:
    # the label is a Bangkok local hour, converted like the live date+time; strptime rejects 24:00
    local = datetime.strptime(label, "%Y-%m-%d %H:%M:%S")
    return local.replace(minute=0, second=0, tzinfo=BANGKOK).astimezone(timezone.utc)


def parse_history(payload: dict, station_id: str, now: datetime) -> ParsedHistory:
    stations = payload.get("stations") if isinstance(payload, dict) else None
    if not isinstance(stations, list):
        raise HistoryError("stations missing or not a list")
    want = station_id.strip().lower()
    parsed = ParsedHistory(hours=[])
    rows_by_station = []
    for station in stations:
        if not isinstance(station, dict):
            raise HistoryError("station entry is not an object")
        rows = station.get("data")
        rows_by_station.append((station.get("stationID"), rows if isinstance(rows, list) else []))

    # a response for another station rejects the whole response (its rows are counted, none stored)
    for sid, rows in rows_by_station:
        got = sid.strip().lower() if isinstance(sid, str) else ""
        if got != want:
            # an empty data list still counts once, so the mismatch leaves a trace
            parsed.rejected["station_mismatch"] = sum(len(r) for _, r in rows_by_station) or 1
            return parsed

    limit = now + timedelta(hours=1)
    hours: dict[datetime, HistoryHour] = {}
    for _, rows in rows_by_station:
        for row in rows:
            label = row.get("DATETIMEDATA") if isinstance(row, dict) else None
            try:
                hour = label_to_utc(label)
            except (TypeError, ValueError):
                parsed.rejected["bad_timestamp"] += 1
                continue
            if hour > limit:
                parsed.rejected["future_hour"] += 1
                continue
            if hour in hours:
                parsed.rejected["duplicate_in_response"] += 1
            # the value is kept exactly as received: null stays null
            hours[hour] = HistoryHour(want, hour, {"pm25": row.get("PM25")})
    parsed.hours = list(hours.values())
    return parsed
