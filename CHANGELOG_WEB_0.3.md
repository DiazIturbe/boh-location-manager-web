# BOH Location Manager — Web Staging 0.3

## Interactive location maps

- Added the BOH overview from the production `boh_map.json` configuration.
- Added the Area D FOH store map with all 63 clickable storage positions.
- BOH fixtures are clickable and open their exact side, column, and level grid.
- Find Product highlights every known physical picking fixture at the same time.
- Products stored in Area E boxes highlight the box's resolved physical BOH host.
- Locations highlights the selected BOH fixture or FOH position using its area colour.
- Exact compartment selection remains in the current workspace instead of causing an unexplained tab transition.

## Safety

- This release remains read-only.
- No scanning, movement, removal, or database mutation was enabled.
- No database migration is required for this map update.

## Required deployment files

- `streamlit_app.py`
- `boh_map.json`
- `requirements.txt`

The existing Streamlit `DATABASE_URL` secret remains unchanged.
