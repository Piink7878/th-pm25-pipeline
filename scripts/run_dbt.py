"""Run dbt against the local or Supabase target without printing hosts, URLs or passwords.

Usage: python scripts/run_dbt.py [--target local|supabase] -- <dbt subcommand and args>
Example: python scripts/run_dbt.py -- build --select clean
"""

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from psycopg.conninfo import conninfo_to_dict  # noqa: E402

from src.db import connect_kwargs  # noqa: E402
from src.target import TARGETS, add_target_argument  # noqa: E402

DBT_DIR = ROOT / "dbt"
IPV4 = re.compile(r"\b\d{1,3}(\.\d{1,3}){3}\b")


def build_env(dsn: str) -> dict[str, str]:
    params = conninfo_to_dict(dsn)
    tls = connect_kwargs(dsn)
    sslmode = tls.get("sslmode") or params.get("sslmode") or "prefer"
    return {
        "DBT_HOST": str(params.get("host") or "localhost"),
        "DBT_PORT": str(params.get("port") or "5432"),
        "DBT_USER": str(params.get("user") or ""),
        "DBT_PASSWORD": str(params.get("password") or ""),
        "DBT_DBNAME": str(params.get("dbname") or ""),
        "DBT_SSLMODE": sslmode,
        "DBT_SSLROOTCERT": tls.get("sslrootcert", ""),
        "DO_NOT_TRACK": "1",
    }


def redact(text: str, secrets: list[str]) -> str:
    # longest first, so a secret that contains another one is removed whole
    for secret in sorted((s for s in secrets if s), key=len, reverse=True):
        text = text.replace(secret, "***")
    return IPV4.sub("***", text)


def main(argv: list[str] | None = None) -> int:
    # dbt prints Unicode (arrows, Thai names); a cp874 console would crash on it
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    argv = list(sys.argv[1:] if argv is None else argv)
    dbt_args = []
    if "--" in argv:
        cut = argv.index("--")
        argv, dbt_args = argv[:cut], argv[cut + 1 :]
    parser = argparse.ArgumentParser(prog="python scripts/run_dbt.py")
    add_target_argument(parser)
    target = parser.parse_args(argv).target

    env_name = TARGETS[target]
    dsn = os.environ.get(env_name, "")
    if not dsn:
        # no fallback: an unset URL must never reach src.db.DEFAULT_URL
        raise SystemExit(f"{env_name} is empty")

    try:
        env = build_env(dsn)
        secrets: list[str] = []
        if target == "supabase":
            secrets = [env["DBT_HOST"], env["DBT_USER"], env["DBT_PASSWORD"]]
            if os.environ.get("GITHUB_ACTIONS") == "true":
                for value in secrets:
                    if value:
                        print(f"::add-mask::{value}", flush=True)
        exe = Path(sys.executable).parent / ("dbt.exe" if os.name == "nt" else "dbt")
        cmd = [
            str(exe),
            *dbt_args,
            "--project-dir", str(DBT_DIR),
            "--profiles-dir", str(DBT_DIR),
            "--target", target,
        ]
        proc = subprocess.Popen(
            cmd,
            env={**os.environ, **env, "PYTHONIOENCODING": "utf-8"},
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        assert proc.stdout is not None
        for line in proc.stdout:
            print(redact(line.rstrip("\n"), secrets), flush=True)
        return proc.wait()
    except Exception as exc:
        # driver and OS messages can echo a host, so only the exception type is printed
        print(f"failed: {type(exc).__name__}")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
