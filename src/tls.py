import os
import tempfile
from pathlib import Path

import certifi

# The Air4Thai server omits its Let's Encrypt intermediate; these are added to certifi's bundle.
PINNED_CERTS = Path(__file__).resolve().parent.parent / "certs" / "le-intermediates.pem"


def ca_bundle() -> str:
    """Write certifi's CA bundle plus the pinned intermediates to a fresh temp file; return its path."""
    # read both inputs before creating the temp file, so a missing pem leaves nothing behind
    pem = Path(certifi.where()).read_bytes() + b"\n" + PINNED_CERTS.read_bytes()
    fd, path = tempfile.mkstemp(suffix=".pem")
    with os.fdopen(fd, "wb") as out:
        out.write(pem)
    return path
