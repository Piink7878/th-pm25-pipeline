import io
import math
import re
from dataclasses import dataclass
from datetime import date, datetime

import pandas as pd

from src.probe.archive import read_text

DATE_FORMATS = {"MDY": "%m/%d/%Y", "DMY": "%d/%m/%Y"}
OLD_NEW_SUFFIX = re.compile(r"\((เก่า|ใหม่)\)$")
# Newer column wins over the old one, the plain code sits in between
SUFFIX_PRIORITY = {"ใหม่": 2, "เก่า": 0}
OUT_OF_RANGE = (0.0, 1000.0)
UNEXPECTED_HEADERS = {"average", "mean", "total", "avg"}


@dataclass(frozen=True)
class StationDay:
    station_id: str
    date_bkk: date
    pm25: float


@dataclass
class ParsedArchive:
    days: list[StationDay]
    encoding: str
    date_order: str
    rows_read: int
    blank_rows: int
    duplicate_dates: int
    code_merge_conflicts: int
    non_numeric_cells: int
    out_of_range_cells: int


def _station_id(column: str) -> str:
    return OLD_NEW_SUFFIX.sub("", column).strip().lower()


def _priority(column: str) -> int:
    match = OLD_NEW_SUFFIX.search(column)
    return SUFFIX_PRIORITY[match.group(1)] if match else 1


def _parse_date(value: str, fmt: str) -> date | None:
    try:
        return datetime.strptime(value, fmt).date()
    except ValueError:
        return None


def _detect_date_order(values: list[str], year_ce: int) -> str:
    # shortcut: a single file-wide order; a mixed-order file raises instead of guessing per row
    ok = [
        order
        for order, fmt in DATE_FORMATS.items()
        if all((d := _parse_date(v, fmt)) is not None and d.year == year_ce for v in values)
    ]
    if len(ok) != 1:
        raise ValueError("ambiguous or wrong-year dates")
    return ok[0]


def _number(cell: str) -> float | None:
    try:
        value = float(cell)
    except ValueError:
        return None
    return value if math.isfinite(value) else None


def _station_groups(columns: list[str], all_columns: list[str]) -> dict[str, list[str]]:
    # Refuse headers that are not station codes rather than emit them as stations
    names = set(all_columns)
    ids = {_station_id(c) for c in columns}
    groups: dict[str, list[str]] = {}
    for column in columns:
        station = _station_id(column)
        # pandas renames a repeated header to "<name>.N"; the base name is checked on the raw column
        raw_base = re.sub(r"\.\d+$", "", column)
        id_base = re.sub(r"\.\d+$", "", station)
        if (
            column.startswith("Unnamed:")
            or station in UNEXPECTED_HEADERS
            or (raw_base != column and raw_base in names)
            or (id_base != station and id_base in ids)
        ):
            raise ValueError("unexpected station header")
        groups.setdefault(station, []).append(column)
    for group in groups.values():
        # two columns of one station at the same priority (e.g. 10T and 10t) cannot be merged
        if len({_priority(c) for c in group}) != len(group):
            raise ValueError("unexpected station header")
        group.sort(key=_priority, reverse=True)
    return groups


def parse_archive_csv(path: str, year_be: int) -> ParsedArchive:
    text, encoding, _ = read_text(path)
    df = pd.read_csv(io.StringIO(text), dtype=str, keep_default_na=False)
    df.columns = [c.strip() for c in df.columns]
    if len(set(df.columns)) != len(df.columns):
        raise ValueError("unexpected station header")
    dates = df["Date"].str.strip()
    filled = [v for v in dates if v]
    order = _detect_date_order(filled, year_be - 543)
    fmt = DATE_FORMATS[order]

    value_columns = [c for c in df.columns if c != "Date"]
    groups = _station_groups(value_columns, list(df.columns))

    days: list[StationDay] = []
    seen: set[date] = set()
    blank_rows = duplicate_dates = conflicts = non_numeric = out_of_range = 0
    for raw_date, (_, row) in zip(dates, df.iterrows()):
        if not raw_date:
            if any(row[c].strip() for c in value_columns):
                raise ValueError("values without a date")
            blank_rows += 1
            continue
        day = _parse_date(raw_date, fmt)
        if day in seen:
            duplicate_dates += 1
            continue
        seen.add(day)
        for station, columns in groups.items():
            values: list[float] = []
            for column in columns:
                cell = row[column].strip()
                if not cell:
                    continue
                number = _number(cell)
                if number is None:
                    non_numeric += 1
                else:
                    values.append(number)
            if not values:
                continue
            if len(set(values)) > 1:
                conflicts += 1
            pm25 = values[0]
            if not OUT_OF_RANGE[0] <= pm25 <= OUT_OF_RANGE[1]:
                out_of_range += 1
            days.append(StationDay(station, day, pm25))

    return ParsedArchive(
        days=days,
        encoding=encoding,
        date_order=order,
        rows_read=len(filled),
        blank_rows=blank_rows,
        duplicate_dates=duplicate_dates,
        code_merge_conflicts=conflicts,
        non_numeric_cells=non_numeric,
        out_of_range_cells=out_of_range,
    )
