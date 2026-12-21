# Air4Thai feed probe (Task 1)

Date of probe: 2026-12-22

## Endpoint used

- URL: `https://air4thai.pcd.go.th/services/getNewAQI_JSON.php` (GET, no parameters)
- Returns `200`, `application/json; charset=UTF-8`, about 142 KB, one JSON object with a top-level `stations` list.
- Provenance: the URL was not confirmed in official documentation. Web search returned no Air4Thai documentation for it, and the site's JavaScript bundle paths returned 404, so the endpoint could not be traced from the site front end. It was tested directly and it returns the expected JSON.

## Terms of use

- Not located. The site home page (`https://air4thai.pcd.go.th/webV2/`) is a JavaScript single-page app with no terms text in its HTML. No terms or licence page was found in the search results. Before the project publishes data derived from this feed, the terms must be checked directly with the publisher (PCD).

## Structure (counts and field names only)

- Top level: `stations` (list). Nothing else.
- Stations: 182. Types: GROUND 104, BKK 68, MOBILE 10.
- Station fields: `stationID`, `nameTH`, `nameEN`, `areaTH`, `areaEN`, `stationType`, `lat`, `long`, `forecast`, `AQILast`.
- `AQILast` fields: `date`, `time`, `PM25`, `PM10`, `O3`, `CO`, `NO2`, `SO2`, `AQI`. Each pollutant is an object `{color_id, aqi, value}`, and all values are strings.
- Station IDs are present and unique (182 distinct).
- PM2.5: 179 stations have a usable value. 3 are `null` or `-1`.
- Province: derived as the last comma-separated part of `areaEN`, giving 76 distinct provinces across all 182 stations.
- Timestamp: `AQILast.date` and `AQILast.time` are present on every station. Date values range from 2026-11-11 to 2026-12-22. Most stations (158) report 2026-12-22, 18 report 2026-12-21, and 6 are older. Some stations therefore lag behind the others.

## History and past-hour parameters

- No working history or past-hour parameter was found.
- `?date=2026-12-21&time=01:00` returns the same 182-station current payload, so the parameters are ignored.
- `?stationID=<id>` returns a single-station object (top-level keys are the station fields, with no `stations` list). `fetch_live` correctly rejects this, so the endpoint cannot be used for per-station history.
- `?stationID=<id>&date=...` and `?stationID=<id>&hour=1` behave the same way as above.

## TLS

- Python `requests` (certifi bundle) fails with `CERTIFICATE_VERIFY_FAILED: unable to get local issuer certificate`. The server appears not to send its intermediate CA certificate.
- Windows `curl` (Schannel) succeeds. The live feed body was fetched with `curl` into `samples/air4thai_live.json` (gitignored), and `summarize` was run on that file.
- The GitHub runner (Ubuntu, OpenSSL) is expected to hit the same verification failure. This has not been tested yet and is the main open risk for gate (a).
- Verification was not disabled in the probe code.
