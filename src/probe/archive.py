import io
import re
from pathlib import Path

import pandas as pd

SENTINELS = ("-1", "999", "-", "", "0")
DATE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{4})$")


def _read_text(path: str) -> tuple[str, str]:
    raw = Path(path).read_bytes()
    try:
        return raw.decode("utf-8-sig"), "utf-8-sig"
    except UnicodeDecodeError:
        return raw.decode("cp874"), "cp874"


DATE_FORMATS = ("%Y-%m-%d", "%d/%m/%Y", "%m/%d/%Y")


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


def profile_csv(path: str) -> dict:
    text, encoding = _read_text(path)
    df = pd.read_csv(io.StringIO(text), dtype=str, keep_default_na=False)
    stripped = df.apply(lambda s: s.str.strip())
    rows = len(df)
    return {
        "encoding": encoding,
        "columns": list(df.columns),
        "rows": rows,
        "date_range": _date_range(df),
        "sentinel_candidates": {
            c: {s: int((stripped[c] == s).sum()) for s in SENTINELS} for c in df.columns
        },
        "null_share": {
            c: (float((stripped[c] == "").mean()) if rows else 0.0) for c in df.columns
        },
    }
