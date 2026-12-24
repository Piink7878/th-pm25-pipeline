import os

import psycopg
from psycopg.conninfo import conninfo_to_dict

DEFAULT_URL = "postgresql://pm25:pm25@localhost:5432/pm25"
LOCAL_HOSTS = {"", "localhost", "127.0.0.1", "::1"}
INSECURE_SSLMODES = {"disable", "allow", "prefer"}
LOOPBACK_ADDRS = {"127.0.0.1", "::1"}


class DbError(Exception):
    pass


def _remote(params: dict) -> bool:
    """True when libpq would reach a non-loopback address (host, hostaddr or PGHOST/PGHOSTADDR)."""
    # a service file can supply host and sslmode that this check cannot read, so it counts as remote (fails closed)
    if params.get("service") or os.environ.get("PGSERVICE"):
        return True
    host = str(params.get("host") or os.environ.get("PGHOST", ""))  # PGHOST applies only with no host
    names = host.split(",") if host else [""]
    hostaddr = str(params.get("hostaddr") or os.environ.get("PGHOSTADDR", ""))
    addrs = hostaddr.split(",") if hostaddr else []
    return any(n.lower() not in LOCAL_HOSTS and not n.startswith("/") for n in names) or any(
        a not in LOOPBACK_ADDRS for a in addrs
    )


def tls_kwargs(dsn: str, rootcert: str = "", force_verify: bool = False) -> dict:
    """Extra connect() arguments for a remote host. The one TLS rule: connect_kwargs, build_env and connect_app.

    A remote host never gets disable/allow/prefer, from the DSN or from PM25_SSLMODE (DbError).
    force_verify (the app) ignores both and uses verify-full with rootcert. Local hosts get no extras.
    """
    params = conninfo_to_dict(dsn)
    if not _remote(params):
        return {}
    if force_verify:
        return {"sslmode": "verify-full", "sslrootcert": rootcert}
    env_mode = os.environ.get("PM25_SSLMODE", "")
    # the effective mode is checked: PM25_SSLMODE overrides a DSN sslmode, as in connect_kwargs
    if (env_mode or str(params.get("sslmode", ""))).lower() in INSECURE_SSLMODES:
        raise DbError("insecure sslmode refused for a remote host")
    kwargs = {}
    if rootcert:
        kwargs["sslrootcert"] = rootcert
    if env_mode:
        kwargs["sslmode"] = env_mode
    elif "sslmode" not in params:
        kwargs["sslmode"] = "verify-full" if rootcert else "require"
    return kwargs


def connect_kwargs(dsn: str) -> dict:
    """tls_kwargs with the root cert from PM25_SSLROOTCERT (verified TLS when it is set)."""
    return tls_kwargs(dsn, os.environ.get("PM25_SSLROOTCERT", ""))


def connect(url: str | None = None) -> psycopg.Connection:
    dsn = url or os.environ.get("DATABASE_URL") or DEFAULT_URL
    try:
        return psycopg.connect(dsn, **connect_kwargs(dsn))
    except psycopg.Error as exc:
        # driver messages can echo the DSN, so only the error type and SQLSTATE are kept
        detail = f" (sqlstate {exc.sqlstate})" if exc.sqlstate is not None else ""
        raise DbError(f"database connect failed: {type(exc).__name__}{detail}") from None
