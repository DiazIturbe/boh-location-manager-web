# Changelog

Notable changes to the Merchandise Location Manager web application, ordered from newest to oldest. Historical release notes are preserved below; newer changes are tracked in Git history.

## Web 0.16.8 — Current source version

- Mobile compact-header clearance (version label in `streamlit_app.py`).
- Product icon and creator signature added in subsequent source updates.
- See the [repository commit history](https://github.com/DiazIturbe/boh-location-manager-web/commits/main/) for the intervening changes after Web 0.14.7.

## Web 0.14.7

- Corrected mobile-fixture map interaction so Side 1 and Side 2 are independent click targets.
- Applied the two-sided interaction consistently to Find Product, Scan & Update and Locations.
- Increased the scan-map face controls' interaction priority to prevent one half from blocking the other.
- Forced the compartment grid to refresh its face context when the user changes sides without changing fixtures.
- Preserved the physical convention: Side 2 is shown on the left and Side 1 on the right.

No database schema, assignment, catalogue or scan-history changes are included.

---

## Web 0.14.5

- Split every mobile fixture (M01, M02 and M03) into two visible faces on the BOH overview.
- Preserve the established physical convention: Side 2 appears on the left and Side 1 on the right.
- Highlight the selected face with the area colour while keeping the opposite face visible but muted.
- Apply the same face treatment to Find Product, Scan & Update and Locations maps.
- Keep fixed fixtures as single-face map elements.

No database schema or production data changes are included.

---

## Web 0.14.3

### Interaction

- Restored direct selection on the BOH floor map inside Scan & Update.
- BOH fixture clicks now update only the scanning workspace instead of navigating or reloading the full application.
- Restored direct FOH position selection with the same partial-update behaviour.
- Fixture selection alone previews its grid; an exact compartment remains required before BOH scanning is activated.

### Layout

- Expanded all five desktop navigation controls to use equal, full-width columns.
- Increased desktop navigation height and spacing for clearer, easier targets.
- Preserved the two-column mobile navigation layout.

### Data

- No database schema or data migration changes.
- Existing PostgreSQL assignments, observations, box placements, and catalogue records are unchanged.

---

## Web 0.14.0

### Interface and naming

- Renamed the interface to **Merchandise Location Manager**.
- Added the operational line: **Know what is stored—and exactly where.**
- Unified **Find Product** navigation with the **Find a product** workspace.
- Enlarged and centred the empty product-search state.
- Corrected navigation-button sizing and alignment across desktop and mobile.
- Removed the overlapping password-field instruction text.

### Location context

- Added area-aware interface accents: A blue, B green, C magenta, D amber, and E purple.
- The selected fixture is now strongest, related fixtures retain a pale area tint, and unrelated areas recede to neutral grey.
- Area E keeps its purple container identity while showing the physical host with the host area's colour and exact code.
- Added a compact mobile fixture navigator and a horizontally scrollable full BOH plan.
- Preserved the compartment grid as a compact two-dimensional matrix on narrow screens.

### Compatibility

- No PostgreSQL schema changes.
- No migration required.
- Scanning, assignment history, box placement, reports, maps, and staff authorization retain their existing behaviour.

---

## Web 0.10

### Assignment management

- Restores **Remove selected** in Scan & Update.
- Adds **Clear compartment** for the active scanning location.
- Requires explicit confirmation for either operation.
- Preserves every historical observation.
- Records `REMOVE` and `CLEAR` actions in the existing assignment event log.
- Rescanning a removed UPC reactivates its assignment through the normal scan workflow.

### Trusted staff sessions

- Fixes the unlock flow so the browser can finish writing the signed eight-hour
  trusted-device cookie before the interface refreshes.
- The access code itself is never stored in the browser.
- **Lock staff session** continues to revoke the browser token immediately.

### Database

- No schema migration.
- No production records are included in this package.

---

## Web 0.7

### Controlled scanning

- Restores Scan & Update as an operational PostgreSQL workflow.
- Requires a staff access code before any scan can change data.
- Accepts physical `LOC:` labels or direct location codes.
- Activates exact BOH compartments from the interactive grid.
- Activates Area D positions from the FOH map.
- Adds an explicit Area E clear-box destination selector.
- Preserves raw barcodes, 12/13-digit normalization, duplicate observations, distinct current assignments, session IDs, and audit history.
- Keeps public visitors in read-only reference mode.

### V6.17 report parity

- Restores printable fixture front views with collections and compact compartment contents.
- Retains Area D position cards with location barcodes and merchandise details.
- Retains Area E clear-box contents sheets.
- Adds designed staff picking, data-quality, and activity-history print layouts.
- Activity History now includes scans, removals, clears, and movements.
- Adds an optional in-app preview of the printable HTML.

### Required Streamlit secret

Add this next to `DATABASE_URL` in Streamlit Community Cloud Secrets:

```toml
STAFF_ACCESS_CODE = "choose-a-private-staff-code"
```

Do not put the real code in GitHub.

### Database

No schema migration is required. This update uses the existing migrated PostgreSQL tables.

---

## Web 0.5

### Mobile interface correction

- Forces the application to use the established light visual theme, even when the phone or browser is in dark mode.
- Restores visible navy text for navigation, labels, inputs, dropdowns, metrics, and toolbar controls.
- Presents navigation as clear two-column choices on narrow screens.
- Reduces header size and spacing on phones while preserving desktop presentation.
- Keeps form controls large enough for touch use and maintains readable map panels.

### Scope

This release changes presentation only. The PostgreSQL data, maps, reports, and read-only operating rules are unchanged.

---

## Web 0.4

### Faster navigation

- Removed the redundant second refresh when changing main sections.
- Added a short read-only query cache to avoid reconnecting to PostgreSQL repeatedly during map and report navigation.
- Preserved URL-based map navigation and direct links.

### Reports

- Added a Reports section to the main navigation.
- Added Location & Contents Sheets with store, BOH, FOH, Area E, and one-location ranges.
- Added Product Location List with product and collection searching.
- Added Data Quality Check for unmapped UPCs and invalid locations.
- Added Activity History with location and UPC filtering.
- Report previews support interactive column sorting.
- Added printable HTML downloads generated from the same live PostgreSQL records.

### Maps

- Retains the interactive Areas A–C BOH overview.
- Retains the 63-position Area D FOH map.
- Retains fixture and exact-compartment navigation.
- Retains simultaneous highlighting of known picking locations.

### Safety

- The release remains read-only.
- No database migration is required.
- Existing Supabase data and the `DATABASE_URL` secret are unchanged.

---

## Web 0.3

### Interactive location maps

- Added the BOH overview from the production `boh_map.json` configuration.
- Added the Area D FOH store map with all 63 clickable storage positions.
- BOH fixtures are clickable and open their exact side, column, and level grid.
- Find Product highlights every known physical picking fixture at the same time.
- Products stored in Area E boxes highlight the box's resolved physical BOH host.
- Locations highlights the selected BOH fixture or FOH position using its area colour.
- Exact compartment selection remains in the current workspace instead of causing an unexplained tab transition.

### Safety

- This release remains read-only.
- No scanning, movement, removal, or database mutation was enabled.
- No database migration is required for this map update.

### Required deployment files

- `streamlit_app.py`
- `boh_map.json`
- `requirements.txt`

The existing Streamlit `DATABASE_URL` secret remains unchanged.
