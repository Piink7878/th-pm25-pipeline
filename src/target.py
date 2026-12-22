import argparse
import os

import psycopg

from src.db import connect

TARGETS = {"local": "DATABASE_URL", "supabase": "SUPABASE_DB_URL"}


def connect_target(target: str) -> psycopg.Connection:
    env_name = TARGETS[target]
    url = os.environ.get(env_name, "")
    if not url:
        # no fallback: an unset URL must never reach src.db.DEFAULT_URL
        raise SystemExit(f"{env_name} is empty")
    conn = connect(url)
    conn.autocommit = True
    return conn


def add_target_argument(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--target", choices=sorted(TARGETS), default="local")
