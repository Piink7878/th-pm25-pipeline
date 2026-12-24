import pytest
from psycopg.conninfo import conninfo_to_dict

from scripts import run_dbt
from src.db import DbError, connect_kwargs

LOCAL_DSN = "postgresql://pm25:pm25@localhost:5433/pm25"
REMOTE_DSN = "postgresql://postgres.abcref:s3cret@db.example.invalid:6543/postgres"


@pytest.fixture(autouse=True)
def clean_ssl_env(monkeypatch):
    monkeypatch.delenv("PM25_SSLMODE", raising=False)
    monkeypatch.delenv("PM25_SSLROOTCERT", raising=False)


def test_build_env_exact_dict_for_sample_dsn():
    assert run_dbt.build_env(LOCAL_DSN) == {
        "DBT_HOST": "localhost",
        "DBT_PORT": "5433",
        "DBT_USER": "pm25",
        "DBT_PASSWORD": "pm25",
        "DBT_DBNAME": "pm25",
        "DBT_SSLMODE": "prefer",
        "DBT_SSLROOTCERT": "",
        "DO_NOT_TRACK": "1",
    }


def test_build_env_sslmode_require_for_remote_host():
    env = run_dbt.build_env(REMOTE_DSN)
    assert env["DBT_SSLMODE"] == "require"
    assert env["DBT_PORT"] == "6543"


def test_build_env_local_keeps_prefer():
    assert run_dbt.build_env(LOCAL_DSN)["DBT_SSLMODE"] == "prefer"


def test_build_env_passes_sslrootcert(monkeypatch):
    monkeypatch.setenv("PM25_SSLROOTCERT", "ca.pem")
    env = run_dbt.build_env(REMOTE_DSN)
    assert env["DBT_SSLROOTCERT"] == "ca.pem"
    assert env["DBT_SSLMODE"] == "verify-full"


@pytest.mark.parametrize(
    "dsn_suffix, env_mode, rootcert",
    [
        ("", None, None),
        ("", "verify-ca", None),
        ("?sslmode=verify-full", None, "ca.pem"),
        ("?sslmode=disable", "require", None),
        ("?sslmode=require", "verify-full", "ca.pem"),
    ],
)
def test_ssl_precedence_is_the_same_in_psycopg_and_dbt(
    monkeypatch, dsn_suffix, env_mode, rootcert
):
    if env_mode:
        monkeypatch.setenv("PM25_SSLMODE", env_mode)
    if rootcert:
        monkeypatch.setenv("PM25_SSLROOTCERT", rootcert)
    dsn = "postgresql://u:p@db.example.com:6543/postgres" + dsn_suffix
    psycopg_mode = {**conninfo_to_dict(dsn), **connect_kwargs(dsn)}["sslmode"]
    assert run_dbt.build_env(dsn)["DBT_SSLMODE"] == psycopg_mode


def test_redact_removes_host_password_and_user():
    text = "could not connect to db.example.invalid as postgres.abcref with s3cret"
    out = run_dbt.redact(text, ["db.example.invalid", "s3cret", "postgres.abcref"])
    assert "db.example.invalid" not in out
    assert "s3cret" not in out
    assert "postgres.abcref" not in out
    assert out.count("***") == 3


def test_redact_removes_ipv4_addresses():
    out = run_dbt.redact("host 10.20.30.40 and 192.168.1.1 refused", [])
    assert "10.20.30.40" not in out
    assert "192.168.1.1" not in out


class FakeProc:
    def __init__(self, lines):
        self.stdout = iter(lines)

    def wait(self):
        return 0


def test_redact_local_keeps_pm25_text(monkeypatch, capsys):
    monkeypatch.setenv("DATABASE_URL", LOCAL_DSN)
    monkeypatch.setattr(
        run_dbt.subprocess, "Popen", lambda *a, **k: FakeProc(["pm25_mean model.pm25.x\n"])
    )
    assert run_dbt.main(["--", "seed"]) == 0
    assert "pm25_mean model.pm25.x" in capsys.readouterr().out.splitlines()


def test_main_local_requires_database_url(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(SystemExit, match="DATABASE_URL is empty"):
        run_dbt.main(["--", "seed"])


def test_main_supabase_requires_secret(monkeypatch):
    monkeypatch.delenv("SUPABASE_DB_URL", raising=False)
    with pytest.raises(SystemExit, match="SUPABASE_DB_URL is empty"):
        run_dbt.main(["--target", "supabase", "--", "seed"])


def test_main_failure_prints_type_only(monkeypatch, capsys):
    monkeypatch.setenv("DATABASE_URL", LOCAL_DSN)

    def boom(*args, **kwargs):
        raise OSError("zz-fake.invalid")

    monkeypatch.setattr(run_dbt.subprocess, "Popen", boom)
    assert run_dbt.main(["--", "seed"]) == 2
    out = capsys.readouterr().out
    assert "failed: OSError" in out
    assert "zz-fake.invalid" not in out


def test_main_supabase_output_masks_host_user_and_password(monkeypatch, capsys):
    dsn = "postgresql://postgres.zzref:zzpw@zz-fake.invalid:6543/postgres"
    monkeypatch.setenv("SUPABASE_DB_URL", dsn)
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    leak = "connection to zz-fake.invalid as postgres.zzref with zzpw failed"
    monkeypatch.setattr(run_dbt.subprocess, "Popen", lambda *a, **k: FakeProc([leak + "\n"]))
    assert run_dbt.main(["--target", "supabase", "--", "run"]) == 0
    lines = capsys.readouterr().out.splitlines()
    masks = [line for line in lines if line.startswith("::add-mask::")]
    # GitHub hides masked values, so the mask lines are the only place raw values may appear
    assert masks == [
        "::add-mask::zz-fake.invalid",
        "::add-mask::postgres.zzref",
        "::add-mask::zzpw",
    ]
    out = "\n".join(line for line in lines if not line.startswith("::add-mask::"))
    for secret in ("zz-fake.invalid", "postgres.zzref", "zzpw"):
        assert secret not in out
    assert "***" in out


def test_main_supabase_outside_actions_prints_no_mask_lines(monkeypatch, capsys):
    dsn = "postgresql://postgres.zzref:zzpw@zz-fake.invalid:6543/postgres"
    monkeypatch.setenv("SUPABASE_DB_URL", dsn)
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    leak = "connection to zz-fake.invalid as postgres.zzref with zzpw failed"
    monkeypatch.setattr(run_dbt.subprocess, "Popen", lambda *a, **k: FakeProc([leak + "\n"]))
    assert run_dbt.main(["--target", "supabase", "--", "run"]) == 0
    out = capsys.readouterr().out
    assert "::add-mask::" not in out
    for secret in ("zz-fake.invalid", "postgres.zzref", "zzpw"):
        assert secret not in out
    assert "***" in out


def test_child_env_forces_utf8_and_unicode_output_passes_through(monkeypatch, capsys):
    monkeypatch.setenv("DATABASE_URL", LOCAL_DSN)
    seen = {}

    def fake_popen(cmd, **kwargs):
        seen.update(kwargs["env"])
        return FakeProc(["\u0e2d\u0e48\u0e32\u0e19 \u2192 ok\n"])

    monkeypatch.setattr(run_dbt.subprocess, "Popen", fake_popen)
    assert run_dbt.main(["--", "seed"]) == 0
    assert seen["PYTHONIOENCODING"] == "utf-8"
    assert "\u0e2d\u0e48\u0e32\u0e19 \u2192 ok" in capsys.readouterr().out


@pytest.mark.parametrize("mode", ["disable", "allow", "prefer"])
def test_build_env_rejects_insecure_sslmode_for_remote_host(monkeypatch, mode):
    with pytest.raises(DbError):
        run_dbt.build_env(REMOTE_DSN + f"?sslmode={mode}")
    monkeypatch.setenv("PM25_SSLMODE", mode)
    with pytest.raises(DbError):
        run_dbt.build_env(REMOTE_DSN)


def test_build_env_insecure_sslmode_is_fine_for_local_host(monkeypatch):
    monkeypatch.setenv("PM25_SSLMODE", "disable")
    assert run_dbt.build_env(LOCAL_DSN)["DBT_SSLMODE"] == "prefer"
