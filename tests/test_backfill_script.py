import pytest

from scripts.backfill_archive import pick_resource


def _package(*resources):
    return {"resources": [{"name": n, "url": u, "format": "CSV"} for n, u in resources]}


def test_pick_resource_matches_ce_year_in_url():
    package = _package(
        ("bkk 2564", "https://example.invalid/download/pm2.52021.csv"),
        ("bkk 2566", "https://example.invalid/download/pm2.52023.csv"),
    )
    assert pick_resource(package, 2566).endswith("pm2.52023.csv")


def test_pick_resource_not_found_raises():
    package = _package(("bkk 2564", "https://example.invalid/download/pm2.52021.csv"))
    with pytest.raises(ValueError, match="NOT FOUND 2566"):
        pick_resource(package, 2566)


def test_pick_resource_ambiguous_raises():
    package = _package(
        ("a", "https://example.invalid/download/pm2.52023.csv"),
        ("b", "https://example.invalid/download/pm2.52023-copy.csv"),
    )
    with pytest.raises(ValueError, match="ambiguous 2566"):
        pick_resource(package, 2566)
