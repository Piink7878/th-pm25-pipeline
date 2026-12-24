# Public app findings

## Pins (Part 5, Task 3)

- `streamlit` 1.69.0 installs into the project venv alongside pandas 3.1.2 and psycopg 3.3.10. `pip check` reports no broken requirements, so no pandas downgrade was needed.
- `requirements.txt` (CI `test` job): `streamlit==1.69.0`, `pyyaml==6.0.5` added; existing pins unchanged.
- `app/requirements.txt` (Streamlit Community Cloud): `streamlit==1.69.0`, `pandas==3.1.2`, `psycopg[binary]==3.3.10`.

## TLS rule (Task 3)

- One function, `tls_kwargs` in `src/db.py`, is used by `connect_kwargs` (scripts and tests), `build_env` (`scripts/run_dbt.py`) and `connect_app` (`app/data.py`).
- For a remote host, `disable`, `allow` or `prefer` from the DSN or from `PM25_SSLMODE` raises `DbError`. `PM25_SSLMODE` overrides the DSN, so the mode that applies is the one checked.
- `connect_app` forces `verify-full` with `certs/supabase-prod-ca-2021.crt` for a remote host, ignoring any DSN or env `sslmode`. A local host gets no extra arguments.

## Notes

- The mart column `hours_behind` counts distinct valid hours in the Bangkok day, not hours behind. The app shows it as "N of 24 hours with valid readings".
- Attribution wording is a placeholder in `app/render.py` (`ATTRIBUTION`); Task 4 sets the verbatim text from `docs/findings/terms.md`.
