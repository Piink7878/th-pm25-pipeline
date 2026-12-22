# Archive profiling (Task 3, gate c input)

Date of probe: 2026-12-23. Fix round 1 applied 2026-12-23.

Scope: find the Pollution Control Department (PCD, กรมควบคุมมลพิษ) archive datasets on data.go.th, download one file per dataset into `samples/` (gitignored), profile them with `src/probe/archive.py`, and measure how far the archive joins to the live Air4Thai feed (`scripts/archive_station_join.py`). Only aggregates are recorded: column names, counts, shapes, totals and percentages. No data rows are copied.

## Summary

| Requested | Status | Finding |
|---|---|---|
| Hourly station archive, 2554-2564 | NOT FOUND (as CSV) | No hourly PM2.5 archive from PCD for 2554-2564 located. See the search evidence below. |
| Daily PM2.5, 2564-2566 | FOUND, NATIONWIDE | PCD dataset `78495048-ce78-4b53-b6b9-63610fc9e841`. Its title says "Bangkok Metropolitan Region", but its station codes map to provinces across the country (43 provinces in 2564, 62 in 2567). One CSV per year. |
| Newer than 2566 | FOUND | The same dataset has a 2567 CSV (2024 CE). Annual PM2.5 dataset `12_15_pm2-5_as_1y` lists data up to 2024 CE. |

Years of the daily PM2.5 dataset (CKAN, 14 CSV resources): 2554, 2555, ..., 2567 (2011-2024 CE). Downloaded and profiled: 2564 and 2567. Listed but not downloaded: 2554-2563, 2565, 2566.

## Datasets and licence

| Dataset (data.go.th slug / id) | Publisher | Licence (CKAN `license_title`) | Resources used | Saved to |
|---|---|---|---|---|
| `air-quality-bangkok-metropolitan-region1` (`78495048-ce78-4b53-b6b9-63610fc9e841`), daily PM2.5 per station, 2554-2567 | PCD | Open Data Common | 2564 (`pm2.52021.csv`), 2567 (`pm2.52024.csv`) | `samples/pcd_bma_pm25_daily_2564.csv`, `samples/pcd_bma_pm25_daily_2567.csv` |
| `12_15_pm2-5_as_1y` (`fc3b51fd-91e3-4788-8241-32d418e636d4`), annual PM2.5 averages by station and province, 2015-2024 CE | PCD | Open Data Common | `prov_2017_pm2.5.csv` (2017 CE = BE 2560) | `samples/pcd_prov_pm25_annual_2560.csv` |

The licence label is "Open Data Common" from CKAN. The page links to a DGA open-government licence page (`/en/pages/dga-open-government-license`). The full text was not retrieved, so the exact terms are unverified. Check them with PCD before publishing derived data.

## Search evidence (what was tried)

CKAN API calls were run with `urllib` (TLS verification on). Output, counts and metadata only:

```
$ python -I ckan_evidence.py
Q1 package_search fq=organization:pcd -> count 51
Q2 package_show 12_15_pm2-5_as_1y -> license_title Open Data Common | num_resources 40 | org pcd
Q3 package_search q='คุณภาพอากาศ' -> count 154
Q3 package_search q='ชั่วโมง' -> count 315
Q3 package_search q='air quality hourly' -> count 0
```

Titles containing hourly markers (`ชั่วโมง` or `hourly`) from the top 200 hits for `ชั่วโมง` and `คุณภาพอากาศ ชั่วโมง`. Most are labour-hours or rainfall datasets. The relevant ones:

- NARIT (not PCD): "ข้อมูลค่าเฉลี่ยรายชั่วโมงคุณภาพอากาศ PM2.5 ประจำเดือน ..." monthly hourly PM2.5 datasets for 2567 and 2568. Newer than 2566 but not the requested 2554-2564.
- Disaster (DPM): "ข้อมูลคุณภาพอากาศรายชั่วโมง" (`gdpublish-dpm-gd024`). Years not checked. A possible lead for hourly data, not downloaded.

Conclusion: no PCD hourly station archive for 2554-2564 was found, so it is NOT FOUND. Leads not downloaded: the disaster hourly dataset and NARIT's hourly 2567-2568 datasets.

Other searches: web search (Thai and English) for PCD hourly 2554-2564 returned the gdcc `airpollution` record. Its only resource is a Power BI view (`app.powerbi.com`), and its publisher is a provincial office. Rejected.

## Profile results

Exact profile command (run from a scratch directory, never from `samples/`; the file path is the only variable):

```
$ python -I -c "import sys; sys.path.insert(0,'D:/Project-data'); from src.probe.archive import profile_csv; p=profile_csv('D:/Project-data/samples/pcd_bma_pm25_daily_2564.csv'); print('encoding', p['encoding'], 'has_bom', p['has_bom'], 'rows', p['rows'], 'columns', len(p['columns']), 'date_range', p['date_range']); t={s: sum(v[s] for v in p['sentinel_candidates'].values()) for s in ['-1','999','-','','0']}; print('sentinel totals', t)"
encoding cp874 has_bom False rows 365 columns 79 date_range ('2021-01-01', '2021-12-31')
sentinel totals {'-1': 0, '999': 0, '-': 0, '': 1409, '0': 0}
```

The same command for the other two files gives:

```
encoding utf-8 has_bom False rows 4345 columns 97 date_range ('2024-01-01', '2024-12-31')
sentinel totals {'-1': 0, '999': 0, '-': 0, '': 386679, '0': 0}
encoding utf-8-sig has_bom True rows 41 columns 9 date_range None
sentinel totals {'-1': 0, '999': 0, '-': 0, '': 100, '0': 0}
```

### pcd_bma_pm25_daily_2564.csv (daily PM2.5 per station, 2564 BE)

- encoding: cp874 (Thai). **No BOM.**
- rows: 365. columns: 79 (`Date` plus 78 station columns; 77 distinct codes once the `(เก่า)`/`(ใหม่)` suffix is removed).
- years: 2021 CE (= BE 2564) only. date_range 2021-01-01 to 2021-12-31 (parsed as M/D/Y).
- Date format: mixed. 221 values are valid only as month-first, 144 parse as day-first, and 132 are ambiguous. All 365 parse as M/D/Y, so the file is read month-first.
- one date string appears twice, so one day is missing.
- sentinels: `-1`, `999`, `-`, `0` (as text or numeric, e.g. `-1.0`): none. Empty cells: 1,409.
- two station columns (`72T(เก่า)`, `72T(ใหม่)`) are about 53% empty, consistent with a station code change.
- units: not stated in the file. Assumed µg/m³ (the provincial file names its PM2.5 columns `microgramM3`). Not verified.

### pcd_bma_pm25_daily_2567.csv (daily PM2.5 per station, 2567 BE)

- encoding: utf-8. **No BOM.** (An earlier version of this doc wrongly said this file had a BOM.)
- rows: 4,345 physical rows, of which 366 hold data. The other rows are blank, so the date column is 91.6% empty. columns: 97 (`Date` plus 96 distinct station codes).
- years: 2024 CE (= BE 2567) only. date_range 2024-01-01 to 2024-12-31 (366 days).
- sentinels: none. Empty cells: 386,679, almost all from the blank rows.
- units: not stated, as for 2564 (assumed µg/m³, unverified).

### pcd_prov_pm25_annual_2560.csv (provincial annual, 2017 CE = BE 2560)

- encoding: utf-8-sig. **Has a BOM** (this is the only one of the three that does).
- rows: 41. columns: 9 (`Data Date`, `owner`, `Zone`, `Province`, `Station`, and four `PM2.5_Avg_24hr_...` columns named with `microgramM3`, so the unit is in the name).
- `Data Date` is a Thai date string and is not parsed (date_range None).
- the four PM2.5 columns are 61% empty (25 of 41 rows).
- sentinels: none. Empty cells: 100.
- This file has an explicit station->province field (`Province`, with `Station`).

## Gate (c): station -> province

Command (aggregates only; reads `samples/` and the live sample; no data rows printed):

```
$ python -I scripts/archive_station_join.py
live stations: 182; with station ID and province: 182
live province labels: raw distinct 76, case-folded distinct 75
pcd_bma_pm25_daily_2564.csv: columns 78, distinct codes 77, matched 71 (92.21%), matched provinces (case-folded) 43, gate >= 90%: PASS
  unmatched codes: 10T, 11T, 32T, 47T, 79T, 81T
pcd_bma_pm25_daily_2567.csv: columns 96, distinct codes 96, matched 90 (93.75%), matched provinces (case-folded) 62, gate >= 90%: PASS
  unmatched codes: 10T, 11T, 32T, 47T, 79T, 81T
codes unmatched in every file: 10T, 11T, 32T, 47T, 79T, 81T (6)
```

Method:

- Archive station codes are taken from the column headers (excluding `Date`), upper-cased, and the `(เก่า)`/`(ใหม่)` suffix is removed. Those two suffixes both normalise to `72T`.
- A code counts as matched if it equals a live `stationID` (upper-cased). The province then comes from the live record's `areaEN`, last comma-separated segment, with whitespace collapsed and case folded. Thai `areaTH` was not used. It has 96 distinct last segments, which is not a province count, because labels carry prefixes and spellings differ.
- Live labels: 76 raw distinct English province labels, 75 after case folding. The duplicate is `Chon buri` / `Chon Buri`.

Results:

| Archive file | Distinct codes | Matched | Share | Matched provinces (case-folded) | Gate >= 90% |
|---|---|---|---|---|---|
| Daily PM2.5 2564 | 77 | 71 | 92.21% | 43 | PASS |
| Daily PM2.5 2567 | 96 | 90 | 93.75% | 62 | PASS |
| Provincial annual 2560 (2017 CE) | 41 stations | 0 by station name vs live `nameTH`/`nameEN`; 28 provinces match live `areaTH` by name | n/a | 28 | not computed (see caveat) |

Overall gate (c) for the daily PM2.5 dataset: **PASS** (both years above 90%).

Caveats:

1. The province comes from the live feed. The mapping is proven only for stations that are still live. Archive stations that are not live today have no province from this method.
2. The same 6 codes (`10T`, `11T`, `32T`, `47T`, `79T`, `81T`) are unmatched in both years. They are probably retired or renamed stations, so their history has no province.
3. A code match does not prove the same physical location. `72T` is a code whose old and new columns both normalise to it. Its location may have moved.
4. The provincial 2017 file's `Station` names do not join to live names (0 of 41). Only its province names join (28 of 28 distinct).

Proposed pipeline handling (not implemented yet in this repo): archive stations with no live match are excluded from the province mart. Their count is reported as a reliability metric per year (e.g. 6 of 77 in 2564, 6 of 96 in 2567).

## Open items

- Hourly station archive, PCD, 2554-2564: NOT FOUND. Ask PCD directly. Leads not downloaded: the disaster hourly dataset (`gdpublish-dpm-gd024`) and NARIT hourly PM2.5 (2567-2568).
- Daily PM2.5 2554-2567: the nationwide per-station set exists as CSVs for each year. Only 2564 and 2567 were downloaded and profiled. Years 2554-2563, 2565 and 2566 are listed and not downloaded.
- Units for the daily files: not stated in the file. Confirm with PCD.
- Licence full text: not retrieved. Check the DGA page before publishing derived data.
