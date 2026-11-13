# BOH Location Manager — Web Staging 0.4

## Faster navigation

- Removed the redundant second refresh when changing main sections.
- Added a short read-only query cache to avoid reconnecting to PostgreSQL repeatedly during map and report navigation.
- Preserved URL-based map navigation and direct links.

## Reports

- Added a Reports section to the main navigation.
- Added Location & Contents Sheets with store, BOH, FOH, Area E, and one-location ranges.
- Added Product Location List with product and collection searching.
- Added Data Quality Check for unmapped UPCs and invalid locations.
- Added Activity History with location and UPC filtering.
- Report previews support interactive column sorting.
- Added printable HTML downloads generated from the same live PostgreSQL records.

## Maps

- Retains the interactive Areas A–C BOH overview.
- Retains the 63-position Area D FOH map.
- Retains fixture and exact-compartment navigation.
- Retains simultaneous highlighting of known picking locations.

## Safety

- The release remains read-only.
- No database migration is required.
- Existing Supabase data and the `DATABASE_URL` secret are unchanged.
