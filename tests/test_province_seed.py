import csv
import json
from pathlib import Path

import pytest

from src.ingest.air4thai_parse import parse_payload

ROOT = Path(__file__).resolve().parents[1]
SEED = ROOT / "dbt" / "seeds" / "province_alias.csv"
SAMPLE = ROOT / "samples" / "air4thai_live.json"
FIXTURE = ROOT / "tests" / "fixtures" / "air4thai_sample.json"

# real feed labels that are deliberately not mapped to a province (none today)
EXPECTED_UNMAPPED: set[str] = set()


def _seed_rows():
    with SEED.open(encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def _label_key(label: str) -> str:
    return " ".join(label.split()).lower()


def _labels(path: Path) -> set[str]:
    parsed = parse_payload(json.loads(path.read_text(encoding="utf-8")))
    return {s.province_label for s in parsed.stations if s.province_label}


def test_seed_keys_are_lowercase_collapsed_and_unique():
    keys = [row["label_key"] for row in _seed_rows()]
    assert keys, "seed is empty"
    assert all(k == _label_key(k) for k in keys)
    assert len(keys) == len(set(keys))


def test_seed_provinces_are_nonempty_strings():
    for row in _seed_rows():
        province = row["province"]
        assert province and province == province.strip()


def test_synthetic_fixture_labels_are_unmapped():
    keys = {row["label_key"] for row in _seed_rows()}
    fixture_labels = _labels(FIXTURE)
    assert fixture_labels
    assert not {_label_key(label) for label in fixture_labels} & keys


@pytest.mark.skipif(not SAMPLE.exists(), reason="samples/air4thai_live.json is absent")
def test_every_real_label_maps():
    keys = {row["label_key"] for row in _seed_rows()}
    missing = {label for label in _labels(SAMPLE) if _label_key(label) not in keys}
    assert missing <= EXPECTED_UNMAPPED
