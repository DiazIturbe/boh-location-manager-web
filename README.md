# BOH Location Manager — Web Staging

This repository is the controlled web migration of BOH Location Manager V6.17.5.

## Current stage

The first release is intentionally read-only. It verifies that Streamlit can
connect securely to the dedicated Supabase PostgreSQL project before operational
data is migrated or scanning is enabled.

## Security

Never commit:

- `boh_scans.sqlite3` or any database file
- `.streamlit/secrets.toml`
- Supabase passwords or connection strings
- production exports or backups

Configure `DATABASE_URL` only through Streamlit Community Cloud Secrets.

For operational scanning, also configure a private staff code through Streamlit Community Cloud Secrets:

```toml
STAFF_ACCESS_CODE = "choose-a-private-staff-code"
```

Visitors who do not unlock the Scan & Update page remain read-only. Never commit the real code or database URL to GitHub.

## Entrypoint

`streamlit_app.py`

## Database

The reviewed initial PostgreSQL schema is in `migrations/001_initial_schema.sql`.
Apply it only to the dedicated BOH Location Manager Supabase project.

The remaining operational tables are in `migrations/002_operational_tables.sql`.
The one-time migration utility is `tools/migrate_sqlite_to_postgres.py`. It opens
the SQLite source read-only, refuses a populated destination, and commits only
after every table count matches.

