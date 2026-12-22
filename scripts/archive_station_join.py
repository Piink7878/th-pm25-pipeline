"""Gate (c): join PCD archive station codes to live Air4Thai stations and count provinces.

Prints aggregates only (counts, percentages, station codes). No data rows are printed.
Run from any directory: python -I scripts/archive_station_join.py
"""

import io
import json
import re
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.probe.archive import _read_text  # noqa: E402

LIVE = ROOT / "samples" / "air4thai_live.json"
ARCHIVE_FILES = [
    ROOT / "samples" / "pcd_bma_pm25_daily_2564.csv",
    ROOT / "samples" / "pcd_bma_pm25_daily_2567.csv",
]
GATE_PCT = 90.0


def norm_code(raw: str) -> str:
    # 72T has two columns (old and new); both normalise to the same code
    return re.sub(r"\(.*\)$", "", raw).strip().upper()


def norm_province(area_en: str) -> str:
    return " ".join(area_en.split(",")[-1].split()).casefold()


def main() -> int:
    stations = json.loads(LIVE.read_text(encoding="utf-8"))["stations"]
    live = {}
    for s in stations:
        code = (s.get("stationID") or "").strip().upper()
        province = norm_province(s.get("areaEN") or "")
        if code and province:
            live[code] = province
    raw_provinces = {" ".join((s.get("areaEN") or "").split(",")[-1].split()) for s in stations} - {""}
    print(f"live stations: {len(stations)}; with station ID and province: {len(live)}")
    print(f"live province labels: raw distinct {len(raw_provinces)}, case-folded distinct {len(set(live.values()))}")

    unmatched_by_file = []
    for path in ARCHIVE_FILES:
        text, _, _ = _read_text(str(path))
        columns = [c for c in pd.read_csv(io.StringIO(text), dtype=str, nrows=0).columns if c != "Date"]
        codes = {norm_code(c) for c in columns}
        matched = {c for c in codes if c in live}
        unmatched = sorted(codes - set(matched))
        pct = 100.0 * len(matched) / len(codes)
        provinces = {live[c] for c in matched}
        verdict = "PASS" if pct >= GATE_PCT else "FAIL"
        print(f"{path.name}: columns {len(columns)}, distinct codes {len(codes)}, matched {len(matched)} ({pct:.2f}%), "
              f"matched provinces (case-folded) {len(provinces)}, gate >= {GATE_PCT:g}%: {verdict}")
        print(f"  unmatched codes: {', '.join(unmatched)}")
        unmatched_by_file.append(set(unmatched))

    common = set.intersection(*unmatched_by_file)
    print(f"codes unmatched in every file: {', '.join(sorted(common))} ({len(common)})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
