import argparse
from pathlib import Path

import psycopg

from src.target import add_target_argument, connect_target

LOCK_KEY = 4242
DEFAULT_DIR = Path(__file__).resolve().parent.parent / "sql"


def apply_migrations(conn: psycopg.Connection, directory: str | None = None) -> list[str]:
    folder = Path(directory) if directory else DEFAULT_DIR
    # session-level lock: under autocommit a transaction-level lock would be released at once
    conn.execute(f"select pg_advisory_lock({LOCK_KEY})")
    try:
        with conn.transaction():
            conn.execute("create schema if not exists ops")
            conn.execute(
                "create table if not exists ops.schema_version ("
                "filename text primary key, applied_at timestamptz not null default now())"
            )
        done = {r[0] for r in conn.execute("select filename from ops.schema_version").fetchall()}
        applied = []
        for path in sorted(folder.glob("[0-9][0-9][0-9]_*.sql")):
            if path.name in done:
                continue
            with conn.transaction():
                conn.execute(path.read_text(encoding="utf-8"))
                conn.execute("insert into ops.schema_version (filename) values (%s)", (path.name,))
            applied.append(path.name)
        return applied
    finally:
        conn.execute(f"select pg_advisory_unlock({LOCK_KEY})")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m src.migrate")
    add_target_argument(parser)
    args = parser.parse_args(argv)
    try:
        with connect_target(args.target) as conn:
            for name in apply_migrations(conn):
                print(name)
    except Exception as exc:
        # driver messages can echo the DSN or host, so only the exception type is printed
        print(f"failed: {type(exc).__name__}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
