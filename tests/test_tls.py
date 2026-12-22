import os
from pathlib import Path

import certifi

from src.tls import PINNED_CERTS, ca_bundle


def _certs(path) -> int:
    return Path(path).read_text(encoding="utf-8").count("BEGIN CERTIFICATE")


def test_ca_bundle_contains_certifi_and_pinned_certs():
    expected = _certs(certifi.where()) + _certs(PINNED_CERTS)
    assert _certs(ca_bundle()) == expected


def test_ca_bundle_returns_fresh_file_each_call():
    first, second = ca_bundle(), ca_bundle()
    try:
        assert first != second
    finally:
        os.remove(first)
        os.remove(second)
