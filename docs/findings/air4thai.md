# Air4Thai feed probe (Task 1)

Date of probe: 2026-12-22

## Endpoint used

- URL: `https://air4thai.pcd.go.th/services/getNewAQI_JSON.php` (GET, no parameters)
- Returns `200`, `application/json; charset=UTF-8`, about 142 KB, one JSON object with a top-level `stations` list.
- Provenance: not confirmed in official documentation. Web search returned no Air4Thai documentation for this path, and the site's JavaScript bundle paths returned 404, so the path could not be traced from the front end. It was tested directly and returns the expected JSON.

## Terms of use

- Not located. The home page (`https://air4thai.pcd.go.th/webV2/`) is a JavaScript single-page app with no terms text in its HTML, and no terms or licence page turned up in search. Check the terms directly with PCD before publishing data derived from this feed.

## Commands and results

Default request (HTTP status, content type, bytes):

```
$ curl -sS -A "Mozilla/5.0" "https://air4thai.pcd.go.th/services/getNewAQI_JSON.php" -o <out> -w '%{http_code} %{content_type} %{size_download}'
200 application/json; charset=UTF-8 141791
```

Live feed structure (from the same body, counts and field names only):

```
stations: 182
stationType: GROUND 104, BKK 68, MOBILE 10
station fields: AQILast, areaEN, areaTH, forecast, lat, long, nameEN, nameTH, stationID, stationType
AQILast fields: AQI, CO, NO2, O3, PM10, PM25, SO2, date, time
AQILast.date counts: 2026-12-22 158, 2026-12-21 18, 2026-12-20 1, 2026-12-19 1, 2026-12-18 1, 2026-12-16 1, 2026-11-18 1, 2026-11-11 1
```

`summarize()` on the live body (`fetch_live` + `summarize`, run with the pinned bundle):

```
{"stations": 182, "stations_with_pm25": 179, "fields": ["AQILast", "areaEN", "areaTH", "forecast", "lat", "long", "nameEN", "nameTH", "stationID", "stationType"], "has_station_id": true, "has_timestamp": true, "province_mapped": 182, "provinces": 76}
```

Workflow-style run (`latency_s` from `time.monotonic()` around `fetch_live`, with the pinned bundle):

```
latency_s 0.28 (first run 0.30), unique_station_ids 182
```

## History and past-hour checks

Date and time parameters are ignored:

```
$ curl ... "getNewAQI_JSON.php?date=2026-12-21&time=01:00" -o <out> -w '%{http_code} %{content_type} %{size_download}'
200 application/json; charset=UTF-8 141791
```

Fetched back to back with the default URL: the same 182 station IDs, and the same `date`/`time` for 182 of 182 stations. No station shows the requested 2026-12-21 01:00. There is no working history parameter.

Station parameter returns one station, not a list:

```
$ curl ... "getNewAQI_JSON.php?stationID=119t" -o <out> -w '%{http_code} %{content_type} %{size_download}'
200 application/json; charset=UTF-8 710
top-level keys: AQILast, areaEN, areaTH, forecast, lat, long, nameEN, nameTH, stationID, stationType (no stations list)
```

`?stationID=119t&date=2026-12-21` and `?stationID=119t&hour=1` return the same 710 byte single-station object. `fetch_live` rejects it with "JSON lacks a stations list". Per-station history is not available from this endpoint.

## Freshness

- Most stations report 2026-12-22 (158). Some report older dates (18 at 2026-12-21, and single stations from Nov to Dec 2026). Freshness varies per station.

## TLS

Default trust store (`openssl s_client`, verify code):

```
Verify return code: 21 (unable to verify the first certificate)
```

The server sends its leaf certificate (`CN=air4thai.net`, SAN includes `air4thai.pcd.go.th`, issued by Let's Encrypt `YR1`, expires 2026-12-29) but not the intermediate. Python `requests` (certifi) and the Ubuntu runner therefore fail. Windows curl passes because it fetches the missing intermediate.

With the pinned bundle `certs/le-intermediates.pem` added to certifi (`REQUESTS_CA_BUNDLE`):

```
Verify return code: 0 (ok)
```

Verification stays on everywhere. `verify=False` was not used. The bundle is a stopgap: the real fix is for the server to send its chain. Refresh the pinned certificates when Let's Encrypt rotates. The bundle also includes the cross-signed roots (Root YR, Root YE, ISRG Root X2) because they are needed to build the chain.

## GitHub runner results (gate a)

Runner: GitHub-hosted Ubuntu, Azure westus/westus3 (outside Thailand). Run 1 was triggered 2026-12-21 21:14 UTC (04:14 Asia/Bangkok) from commit ee35754. The workflow no longer has an input: the pinned bundle is always added.

| Run | Pinned bundle | Result | Evidence |
|---|---|---|---|
| [50900692236](https://github.com/Piink7878/th-pm25-pipeline/actions/runs/50900692236) | not used (before the input was removed) | FAIL, clean line `probe failed: request failed: SSLError` (no host, no traceback) | confirms the default trust store rejects the incomplete chain |
| [50900700752](https://github.com/Piink7878/th-pm25-pipeline/actions/runs/50900700752) | used | OK: 182 stations, 179 with PM2.5, `has_station_id` true, `has_timestamp` true, `province_mapped` 182 | feed reachable from a non-Thai runner with the pinned intermediates |
| [51117306983](https://github.com/Piink7878/th-pm25-pipeline/actions/runs/51117306983) | used | OK: 181 stations, latency 2.0 s | 00:02 Asia/Bangkok (night) |
| [51122010513](https://github.com/Piink7878/th-pm25-pipeline/actions/runs/51122010513) | used | OK: 181 stations, latency 1.67 s | 00:22 Asia/Bangkok (night), 20 min after run 2 |

Open for gate (a): a Bangkok-daytime run (runs 2 and 3 are both at night), and the terms of use (not located). The pinned bundle holds intermediates only (refresh due before 2027-03-12). Separately, the server's own leaf certificate expires 2026-12-29 07:32 UTC: if the server does not renew it, every verifying client fails.
