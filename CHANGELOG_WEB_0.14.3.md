# Merchandise Location Manager Web 0.14.3

## Interaction

- Restored direct selection on the BOH floor map inside Scan & Update.
- BOH fixture clicks now update only the scanning workspace instead of navigating or reloading the full application.
- Restored direct FOH position selection with the same partial-update behaviour.
- Fixture selection alone previews its grid; an exact compartment remains required before BOH scanning is activated.

## Layout

- Expanded all five desktop navigation controls to use equal, full-width columns.
- Increased desktop navigation height and spacing for clearer, easier targets.
- Preserved the two-column mobile navigation layout.

## Data

- No database schema or data migration changes.
- Existing PostgreSQL assignments, observations, box placements, and catalogue records are unchanged.
