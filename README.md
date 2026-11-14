# BOH Location Manager — Web Staging

This repository is the controlled web migration of BOH Location Manager V6.17.5.

## Current stage

Web 0.12 provides public read-only product, location, map and report access plus
staff-authorized operational scanning. Exact BOH compartments and Area E boxes
can be activated from the Scan & Update workspace. PostgreSQL remains the
authoritative online datastore and scan observations remain auditable.

Find Product automatically displays compact fixture front views. Every known
physical BOH compartment for the selected product is highlighted concurrently,
grouped by fixture and side. Products stored in Area E boxes use the box's
resolved physical host for this view.

The Scan & Update merchandise panel supports confirmed **Remove selected** and
**Clear compartment** actions. These actions deactivate current assignments and
write separate audit events; they never delete historical scan observations.
All printable Location & Contents report scopes use safely bound PostgreSQL
filters, including BOH, FOH, Area E and individual-location reports.

When an Area E box is the active scanning destination, staff can now select an
exact BOH compartment and **Place box here** or **Move box here**. The box's
merchandise remains assigned to the logical container while its physical host
is updated separately. **Mark box unplaced** removes only its current physical
placement. Every placement change is persistent and recorded in
`container_placement_events`.

Area D printouts now use the same contents-first approach as Area E sheets.
They begin with an FOH map and occupied-position directory, followed by one
mapped merchandise sheet per occupied FOH position. Barcode blocks have been
removed from the Area D report.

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

Staff may choose **Remember this trusted device for 8 hours**. The browser stores
only a signed, expiring authorization token; it never stores the staff access
code. **Lock staff session** removes that token immediately. Changing
`STAFF_ACCESS_CODE` invalidates every previously issued trusted-device token.
The unlock screen remains on its completed render long enough for the browser to
persist this token before subsequent navigation.

Routine compartment and clear-box changes use a localized Streamlit fragment,
so the operational workspace refreshes without rebuilding the complete page.

## Entrypoint

`streamlit_app.py`

## Database

The reviewed initial PostgreSQL schema is in `migrations/001_initial_schema.sql`.
Apply it only to the dedicated BOH Location Manager Supabase project.

The remaining operational tables are in `migrations/002_operational_tables.sql`.
The one-time migration utility is `tools/migrate_sqlite_to_postgres.py`. It opens
the SQLite source read-only, refuses a populated destination, and commits only
after every table count matches.

