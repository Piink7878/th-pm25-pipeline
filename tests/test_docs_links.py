"""README links resolve, and README and docs/ carry no real leak (email, DB URL with a password, project-ref host)."""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
README = ROOT / "README.md"
DOCS = ROOT / "docs"
# paths the README points at before the controller adds them (Task 5 screenshot); nothing else may be missing
ALLOWED_MISSING = {"docs/img/app.png"}

PATH = re.compile(r"(?:docs|sql)/[\w./-]+")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
DB_URL_WITH_PASSWORD = re.compile(r"postgres(?:ql)?://[^\s/:@]+:[^\s@/]+@([^\s/:?]+)")
PROJECT_REF_HOST = re.compile(
    r"[a-z0-9]{15,}\.(?:pooler\.)?supabase\.(?:co|com)\b|\bpostgres\.[a-z0-9]{15,}\b"
)


def leaks(text: str) -> list[str]:
    found = []
    for mail in EMAIL.findall(text):
        if not mail.startswith("noreply@"):
            found.append(f"email:{mail}")
    for host in DB_URL_WITH_PASSWORD.findall(text):
        if host.split(":")[0] != "localhost":
            found.append(f"db-url-host:{host}")
    found += [f"project-ref:{m}" for m in PROJECT_REF_HOST.findall(text)]
    return found


def _doc_files() -> list[Path]:
    return [p for p in [README, *DOCS.rglob("*")] if p.is_file() and p.suffix in {".md", ".csv", ".txt", ".sql", ".toml", ".yml", ".yaml", ".json"}]


def test_readme_paths_exist():
    missing = []
    for raw in set(PATH.findall(README.read_text(encoding="utf-8"))):
        rel = raw.rstrip(".")
        if rel in ALLOWED_MISSING:
            continue
        if not (ROOT / rel).exists():
            missing.append(rel)
    assert not missing, f"README links to missing paths: {sorted(missing)}"


def test_allowed_missing_is_only_the_screenshot():
    assert ALLOWED_MISSING == {"docs/img/app.png"}


def test_docs_and_readme_have_no_leaks():
    found = {}
    for path in _doc_files():
        hits = leaks(path.read_text(encoding="utf-8", errors="replace"))
        if hits:
            found[str(path.relative_to(ROOT))] = hits
    assert not found, found


@pytest.mark.parametrize(
    "sample",
    [
        "mail someone@example.com",
        "postgresql://user:secret@db.example.org:5432/x",
        "postgres://u:p@abcdefghijklmnopqrst.pooler.supabase.com:6543/postgres",
        "postgres.abcdefghijklmnopqrst@host",
    ],
)
def test_leak_scanner_catches_real_shapes(sample):
    assert leaks(sample), sample


@pytest.mark.parametrize(
    "sample",
    [
        "Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>",
        "postgresql://pm25:pm25@localhost:5433/pm25",
        "use the pooler.supabase.com host name in prose",
    ],
)
def test_leak_scanner_allows_documented_forms(sample):
    assert not leaks(sample), sample


def _mermaid(path: Path) -> str:
    return re.search(r"```mermaid\n(.*?)\n```", path.read_text(encoding="utf-8"), re.S).group(1)


def test_readme_embeds_current_diagrams():
    text = README.read_text(encoding="utf-8")
    for name in ("architecture.md", "lineage.md"):
        assert _mermaid(DOCS / "img" / name) in text, f"README copy of {name} is stale"
