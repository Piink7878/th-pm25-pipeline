# Archive profiling (Task 3, gate c input)

Date of probe: 2026-12-23

Scope: find the Pollution Control Department (PCD, กรมควบคุมมลพิษ) archive datasets on data.go.th, download one file per dataset into `samples/` (gitignored), profile them with `src/probe/archive.py`, and count how far the archive can be joined to the live Air4Thai feed. Only aggregates are recorded here: column names, counts, shapes, and totals. No data rows are copied.

## Summary

| Requested dataset | Status | What was found |
|---|---|---|
| Hourly station archive, 2554-2564 | NOT FOUND (as CSV) | No hourly PCD archive located. See "Search log" below. |
| Daily PM2.5, 2564-2566 | FOUND (Bangkok Metropolitan Region only) | PCD dataset `78495048-ce78-4b53-b6b9-63610fc9e841`, one CSV per year 2554-2567, wide format (one column per station). |
| Anything newer than 2566 | FOUND | Same PCD dataset has a 2567 CSV (2024 CE). PCD annual PM2.5 dataset (`12_15_pm2-5_as_1y`) lists years up to 2024 CE. |

## Dataset list and licence

| Dataset (data.go.th slug / id) | Publisher | Licence (as listed) | Resources used | Downloaded to |
|---|---|---|---|---|
| `air-quality-bangkok-metropolitan-region1` (`78495048-ce78-4b53-b6b9-63610fc9e841`), "ข้อมูลคุณภาพอากาศจากจุดตรวจวัดคุณภาพอากาศอัตโนมัติที่กรุงเทพมหานครและปริมณฑล" | PCD | Open Data Common | 2564 file (`pm2.52021.csv`), 2567 file (`pm2.52024.csv`) | `samples/pcd_bma_pm25_daily_2564.csv`, `samples/pcd_bma_pm25_daily_2567.csv` |
| `12_15_pm2-5_as_1y` (`fc3b51fd-91e3-4788-8241-32d418e636d4`), "ข้อมูลค่าเฉลี่ยความเข้มข้นของ PM2.5" (annual averages by station) | PCD | Open Data Common | `prov_2017_pm2.5.csv` (provincial, 2017 CE = BE 2560) | `samples/pcd_prov_pm25_annual_2560.csv` |

Terms: the licence label is "Open Data Common" in the CKAN metadata. The page links to a DGA open-government licence page (`/en/pages/dga-open-government-license`). I did not retrieve its full text, so the exact terms are unverified. Check them with PCD before publishing derived data.

## Search log (what was tried)

- CKAN `package_search` on data.go.th: PM2.5 queries, "กรมควบคุมมลพิษ", `fq=organization:pcd`, and "ปี 2554 - 2564". Used to find the datasets above.
- CKAN `package_show` for `airpollution` on gdcc.data.go.th: the only resource is a Power BI view (`app.powerbi.com`), not a file. The organisation is a provincial office (Lampang), not PCD. Rejected as the hourly archive.
- `package_show` for `12_15_pm2-5_as_1y` on data.go.th: 40 resources, 2015-2024 CE, all CSV. Only the first 33 were visible in the fetched content.
- Web search (Thai and English) for the PCD hourly archive 2554-2564: returned the gdcc `airpollution` record (which is a Power BI view), CO/NO2 datasets (2566-2567 only), and PM10 datasets. No hourly PM2.5 station CSV for 2554-2564 found.
- `fq=organization:pcd` returned 51 datasets (water quality, CO, SO2, PM10, PM2.5, and others). PM10 `pm10` has annual CSVs 2554-2567 with a station-list file per year. It is not PM2.5, and it was not sampled.

Hourly archive: NOT FOUND. The brief's "hourly station archive 2554-2564" does not exist as a CSV on data.go.th as far as I could tell. Not sampled.

## Profile results

Profiler: `src/probe/archive.py`, `profile_csv(path)`. Encoding and dates are as the function detects them. Command used:

```
python -I -c "import sys; sys.path.insert(0,'D:/Project-data'); from src.probe.archive import profile_csv; ..."
```

Run from a scratch directory, never from `samples/`.

### pcd_bma_pm25_daily_2564.csv (Bangkok Metropolitan Region, 2564 BE)

- encoding: cp874 (Thai)
- rows: 365, columns: 79 (`Date` plus 78 station columns; 77 distinct station codes once `(เก่า)`/`(ใหม่)` suffixes are removed)
- date_range (parsed as M/D/Y, the only format that parses every row): 2021-01-01 to 2021-12-31 (Gregorian year; 2021 CE = BE 2564). One date string appears twice, so one day is missing.
- Date format: mixed in appearance. 221 values are only valid as month-first, 144 parse as day-first, and 132 are ambiguous. All 365 parse as M/D/Y.
- sentinels (across all cells): `-1` 0, `999` 0, `-` 0, `0` 0, empty string 1,409. No sentinel tokens found.
- Two station columns are about 53% empty (`72T(เก่า)` / `72T(ใหม่)`), consistent with a station code change.
- Units: not stated in the file. Assumed µg/m³ (the provincial file names its PM2.5 columns `microgramM3`); not verified.

### pcd_bma_pm25_daily_2567.csv (Bangkok Metropolitan Region, 2567 BE)

- encoding: utf-8-sig (with BOM)
- rows: 4,345 total, of which 366 are data rows. The other rows are blank, so the date column is 91.6% empty. Columns: 97 (`Date` plus 96 station codes, all distinct).
- date_range: 2024-01-01 to 2024-12-31 (366 days, 2024 CE = BE 2567). Parsed as D/M/Y.
- sentinels: `-1` 0, `999` 0, `-` 0, `0` 0, empty string 386,679 cells (almost all from the blank rows). No sentinel tokens found.

### pcd_prov_pm25_annual_2560.csv (provincial annual, 2017 CE = BE 2560)

- encoding: utf-8-sig
- rows: 41, columns: 9: `Data Date`, `owner`, `Zone`, `Province`, `Station`, `PM2.5_Avg_24hr_microgramM3_Max`, `PM2.5_Avg_24hr_microgramM3_Min`, `PM2.5_Avg_24hr_microgramM3__Exceed_Count`, `PM2.5_Avg_24hr1y_microgramM3`
- `Data Date` is a Thai date string (not parsed by the profiler, so `date_range` is None).
- null share: the four PM2.5 columns are 61% empty (25 of 41 rows).
- sentinels: `-1` 0, `999` 0, `-` 0, `0` 0, empty string 100 cells.
- Units: named in the column names (`microgram/m3`).
- This file has an explicit station->province field (`Station`, `Province`).

## Station -> province (gate c)

Live feed (`samples/air4thai_live.json`, Task 1 run): 182 stations, 76 distinct provinces via the English `areaEN` last segment, 96 distinct provinces via the Thai `areaTH` last segment (the English and Thai labels do not give the same count).

Archive join method: station codes from the archive column headers are normalised (upper-case, `(เก่า)`/`(ใหม่)` suffix removed) and matched exactly against live `stationID`. The province then comes from the live feed record. Counts below.

| Archive | Station join field | Matched to live | Province field in archive? | Province mapping |
|---|---|---|---|---|
| BMR daily 2564 | column code | 71 of 77 distinct codes | no | via live feed (71 stations) |
| BMR daily 2567 | column code | 90 of 96 distinct codes | no | via live feed (90 stations) |
| Provincial annual 2017 | `Station` (name) | 0 of 41 by name vs live `nameTH`/`nameEN` | yes (`Province`) | 28 distinct provinces; all 28 match live `areaTH` last segment |

Gate (c) reading: archive-to-live station joins work through the station code for the Bangkok Metropolitan Region daily files (71 to 90 stations matched). They do not work by station name for the provincial file, and the provincial file covers only 41 stations, so it does not give a full national mapping. The national hourly archive that would be needed for a full national join was not located.

## Evidence (command outputs, counts only)

```
$ python -m pytest -q tests/test_probe_archive.py
....                                                                     [100%]
4 passed
```

```
$ profile (date_range, rows)
pcd_bma_pm25_daily_2564.csv ('2021-01-01', '2021-12-31') 365
pcd_bma_pm25_daily_2567.csv ('2024-01-01', '2024-12-31') 4345
pcd_prov_pm25_annual_2560.csv None 41
```

```
$ gate c join counts
live stations 182 summarize: stations 182, stations_with_pm25 179, has_station_id true, has_timestamp true, province_mapped 182, provinces 76
BMR 2564 station columns 78, distinct codes after dropping (เก่า)/(ใหม่) 77, matching live stationID 71
BMR 2567 columns 96, distinct codes 96, matching live stationID 90
provincial 2017 rows 41, distinct Station 41, distinct Province 28
provincial file provinces matching live areaTH 28, matching live areaEN 0
provincial file station names matching live nameTH or nameEN 0 of 41
```

Download: `curl.exe -sS -f -L` with TLS verification on (default trust store), all three files returned HTTP 200 with the expected sizes (81,308, 554,670 and 14,636 bytes). Files were not executed; they were only read by `profile_csv` with `python -I`.

## Open items

- Hourly station archive 2554-2564 (CSV): not found. Needs direct contact with PCD (the gdcc record names a contact but the file itself was not located).
- Nationwide daily PM2.5 2564-2566: only the Bangkok Metropolitan Region dataset was located. Not found nationally.
- Licence full text: not retrieved. Check the DGA licence page before publishing derived data.
- Station identity: 6 BMR 2564 codes and 6 BMR 2567 codes do not match a live `stationID`. Not investigated.
