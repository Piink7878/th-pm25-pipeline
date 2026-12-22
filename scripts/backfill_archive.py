"""Backfill PCD daily archive years into raw.archive_station_day.

Downloads each year's CSV into samples/archive/ (gitignored, never executed), parses it and loads it.
Prints counts and layout aggregates only; never prints hosts, URLs, DSNs or raw data rows.

Run: python scripts/backfill_archive.py --years 2566 2567 [--target local|supabase]
"""

import argparse
import sys
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.ingest.archive_load import load_archive  # noqa: E402
from src.ingest.archive_parse import parse_archive_csv  # noqa: E402
from src.target import add_target_argument, connect_target  # noqa: E402

PACKAGE_URL = "https://data.go.th/api/3/action/package_show?id=78495048-ce78-4b53-b6b9-63610fc9e841"
ARCHIVE_DIR = ROOT / "samples" / "archive"


def pick_resource(package: dict, year_be: int) -> str:
    # PCD file names carry the CE year (pm2.52024.csv is BE 2567)
    tokens = (str(year_be - 543), str(year_be))
    matches = [
        r["url"]
        for r in package["resources"]
        if (str(r.get("format", "")).upper() == "CSV" or r["url"].lower().endswith(".csv"))
        and any(t in r["url"] or t in r.get("name", "") for t in tokens)
    ]
    if not matches:
        raise ValueError(f"NOT FOUND {year_be}")
    if len(matches) > 1:
        raise ValueError(f"ambiguous {year_be}")
    return matches[0]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python scripts/backfill_archive.py")
    parser.add_argument("--years", nargs="+", type=int, required=True)
    add_target_argument(parser)
    args = parser.parse_args(argv)
    try:
        with connect_target(args.target) as conn:
            package = requests.get(PACKAGE_URL, timeout=30).json()["result"]
            ARCHIVE_DIR.mkdir(parents=True, exist_ok=True)
            for year in args.years:
                try:
                    url = pick_resource(package, year)
                except ValueError as exc:
                    # the message is ours (NOT FOUND / ambiguous + year), never a host or DSN
                    print(f"failed: {exc}")
                    return 1
                resp = requests.get(url, timeout=120)
                resp.raise_for_status()
                path = ARCHIVE_DIR / f"{year}.csv"
                path.write_bytes(resp.content)
                parsed = parse_archive_csv(str(path), year)
                counts = load_archive(conn, parsed, path.name)
                stations = len({d.station_id for d in parsed.days})
                first = min((d.date_bkk for d in parsed.days), default=None)
                last = max((d.date_bkk for d in parsed.days), default=None)
                print(
                    f"{year}: encoding={parsed.encoding} date_order={parsed.date_order} "
                    f"rows_read={parsed.rows_read} blank_rows={parsed.blank_rows} "
                    f"duplicate_dates={parsed.duplicate_dates} "
                    f"code_merge_conflicts={parsed.code_merge_conflicts} "
                    f"non_numeric_cells={parsed.non_numeric_cells} "
                    f"out_of_range_cells={parsed.out_of_range_cells} "
                    f"days={len(parsed.days)} stations={stations} "
                    f"first={first} last={last} "
                    f"inserted={counts['inserted']} updated={counts['updated']} "
                    f"unchanged={counts['unchanged']}"
                )
    except Exception as exc:
        # exception text can contain the host or DSN, so only the type is printed
        print(f"failed: {type(exc).__name__}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
