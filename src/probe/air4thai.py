import json

import requests

AIR4THAI_URL = "https://air4thai.pcd.go.th/services/getNewAQI_JSON.php"


class ProbeError(Exception):
    pass


def fetch_live(url: str, timeout: int = 20, verify: str | bool = True) -> dict:
    try:
        resp = requests.get(url, timeout=timeout, verify=verify)
    except requests.RequestException as exc:
        # exception text can contain the host, so only the type is kept
        raise ProbeError(f"request failed: {type(exc).__name__}") from None
    if resp.status_code != 200:
        raise ProbeError(f"HTTP {resp.status_code}")
    try:
        payload = json.loads(resp.content)
    except ValueError as exc:
        raise ProbeError("body is not JSON") from exc
    if not isinstance(payload, dict) or not isinstance(payload.get("stations"), list):
        raise ProbeError("JSON lacks a stations list")
    return payload


def _pm25_value(station: dict):
    value = ((station.get("AQILast") or {}).get("PM25") or {}).get("value")
    if value in (None, "", "-1"):
        return None
    return value


def _province(station: dict):
    area = station.get("areaEN") or ""
    return area.split(",")[-1].strip() or None


def summarize(payload: dict) -> dict:
    stations = payload["stations"]
    provinces = [_province(s) for s in stations]
    mapped = [p for p in provinces if p]
    return {
        "stations": len(stations),
        "stations_with_pm25": sum(1 for s in stations if _pm25_value(s) is not None),
        "fields": sorted({key for s in stations for key in s}),
        "has_station_id": all(s.get("stationID") for s in stations),
        "has_timestamp": all(
            (s.get("AQILast") or {}).get("date") and (s.get("AQILast") or {}).get("time")
            for s in stations
        ),
        "province_mapped": len(mapped),
        "provinces": len(set(mapped)),
    }
