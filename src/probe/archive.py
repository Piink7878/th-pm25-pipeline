import io
import re
from pathlib import Path

import pandas as pd

SENTINELS = ("-1", "999", "-", "", "0")
NUMERIC_SENTINELS = {-1.0: "-1", 999.0: "999", 0.0: "0"}
DATE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{4})$")
DATE_FORMATS = ("%Y-%m-%d", "%d/%m/%Y", "%m/%d/%Y")
BOM = b"\xef\xbb\xbf"


def _read_text(path: str) -> tuple[str, str, bool]:
    raw = Path(path).read_bytes()
    has_bom = raw.startswith(BOM)
    try:
        text = raw.decode("utf-8-sig")
        return text, ("utf-8-sig" if has_bom else "utf-8"), has_bom
    except UnicodeDecodeError:
        return raw.decode("cp874"), "cp874", False


def _date_range(df: pd.DataFrame):
    # shortcut: first column where every non-blank value parses in one format (d/m tried before m/d, so an ambiguous file reads as d/m); Thai Buddhist years are not converted
    for col in df.columns:
        vals = df[col].str.strip()
        vals = vals[vals != ""]
        if not len(vals) or not vals.str.match(DATE_RE).all():
            continue
        for fmt in DATE_FORMATS:
            parsed = pd.to_datetime(vals, errors="coerce", format=fmt)
            if parsed.notna().all():
                return parsed.min().date().isoformat(), parsed.max().date().isoformat()
    return None


def _sentinel_token(value: str):
    if value in ("-", ""):
        return value
    try:
        return NUMERIC_SENTINELS.get(float(value))
    except ValueError:
        return None


def profile_csv(path: str) -> dict:
    text, encoding, has_bom = _read_text(path)
    df = pd.read_csv(io.StringIO(text), dtype=str, keep_default_na=False)
    stripped = df.apply(lambda s: s.str.strip())
    rows = len(df)
    sentinel = {}
    for c in df.columns:
        counts = {s: 0 for s in SENTINELS}
        for value in stripped[c]:
            token = _sentinel_token(value)
            if token is not None:
                counts[token] += 1
        sentinel[c] = counts
    return {
        "encoding": encoding,
        "has_bom": has_bom,
        "columns": list(df.columns),
        "rows": rows,
        "date_range": _date_range(df),
        "sentinel_candidates": sentinel,
        "null_share": {
            c: (float((stripped[c] == "").mean()) if rows else 0.0) for c in df.columns
        },
    }
