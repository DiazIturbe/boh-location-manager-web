# Merchandise Location Manager Web 0.14.0

## Interface and naming

- Renamed the interface to **Merchandise Location Manager**.
- Added the operational line: **Know what is stored—and exactly where.**
- Unified **Find Product** navigation with the **Find a product** workspace.
- Enlarged and centred the empty product-search state.
- Corrected navigation-button sizing and alignment across desktop and mobile.
- Removed the overlapping password-field instruction text.

## Location context

- Added area-aware interface accents: A blue, B green, C magenta, D amber, and E purple.
- The selected fixture is now strongest, related fixtures retain a pale area tint, and unrelated areas recede to neutral grey.
- Area E keeps its purple container identity while showing the physical host with the host area's colour and exact code.
- Added a compact mobile fixture navigator and a horizontally scrollable full BOH plan.
- Preserved the compartment grid as a compact two-dimensional matrix on narrow screens.

## Compatibility

- No PostgreSQL schema changes.
- No migration required.
- Scanning, assignment history, box placement, reports, maps, and staff authorization retain their existing behaviour.
