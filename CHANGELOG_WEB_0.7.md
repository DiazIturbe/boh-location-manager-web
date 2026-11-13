# BOH Location Manager — Web 0.7

## Controlled scanning

- Restores Scan & Update as an operational PostgreSQL workflow.
- Requires a staff access code before any scan can change data.
- Accepts physical `LOC:` labels or direct location codes.
- Activates exact BOH compartments from the interactive grid.
- Activates Area D positions from the FOH map.
- Adds an explicit Area E clear-box destination selector.
- Preserves raw barcodes, 12/13-digit normalization, duplicate observations, distinct current assignments, session IDs, and audit history.
- Keeps public visitors in read-only reference mode.

## V6.17 report parity

- Restores printable fixture front views with collections and compact compartment contents.
- Retains Area D position cards with location barcodes and merchandise details.
- Retains Area E clear-box contents sheets.
- Adds designed staff picking, data-quality, and activity-history print layouts.
- Activity History now includes scans, removals, clears, and movements.
- Adds an optional in-app preview of the printable HTML.

## Required Streamlit secret

Add this next to `DATABASE_URL` in Streamlit Community Cloud Secrets:

```toml
STAFF_ACCESS_CODE = "choose-a-private-staff-code"
```

Do not put the real code in GitHub.

## Database

No schema migration is required. This update uses the existing migrated PostgreSQL tables.
