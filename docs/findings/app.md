# Public app findings

## Pins (Part 5, Task 3)

- `streamlit` 1.69.0 installs into the project venv alongside pandas 3.1.2 and psycopg 3.3.10. `pip check` reports no broken requirements, so no pandas downgrade was needed.
- `requirements.txt` (CI `test` job): `streamlit==1.69.0`, `pyyaml==6.0.5` added; existing pins unchanged.
- `app/requirements.txt` (Streamlit Community Cloud): `streamlit==1.69.0`, `pandas==3.1.2`, `psycopg[binary]==3.3.10`.

## TLS rule (Task 3)

- One function, `tls_kwargs` in `src/db.py`, is used by `connect_kwargs` (scripts and tests), `build_env` (`scripts/run_dbt.py`) and `connect_app` (`app/data.py`).
- For a remote host, `disable`, `allow` or `prefer` (case-insensitive) raises `DbError`. The guard checks the effective mode: `PM25_SSLMODE` overrides a DSN `sslmode`, so a DSN `disable` with `PM25_SSLMODE=require` passes. This is the accepted wording (existing case in `tests/test_run_dbt.py`).
- A host is remote when any `host` name, any `hostaddr` (or `PGHOSTADDR`) other than `127.0.0.1` or `::1`, or a `PGHOST` used with an empty host is not local.
- `connect_app` forces `verify-full` with `certs/supabase-prod-ca-2021.crt` for a remote host, ignoring any DSN or env `sslmode`. A local host gets no extra arguments.

## Notes

- The mart column `hours_behind` counts distinct valid hours in the Bangkok day, not hours behind. Task 4's legend and trust text must say "N of 24 hours with valid readings".
- Status wording: `missing` is "too few valid hours or no station"; `complete` 22+ valid hours, `partial` 12-21 (from the mart thresholds).
- Attribution wording is a placeholder in `app/render.py` (`ATTRIBUTION`); Task 4 sets the verbatim text from `docs/findings/terms.md`.
