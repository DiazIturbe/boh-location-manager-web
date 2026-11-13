# BOH Location Manager Web 0.10

## Assignment management

- Restores **Remove selected** in Scan & Update.
- Adds **Clear compartment** for the active scanning location.
- Requires explicit confirmation for either operation.
- Preserves every historical observation.
- Records `REMOVE` and `CLEAR` actions in the existing assignment event log.
- Rescanning a removed UPC reactivates its assignment through the normal scan workflow.

## Trusted staff sessions

- Fixes the unlock flow so the browser can finish writing the signed eight-hour
  trusted-device cookie before the interface refreshes.
- The access code itself is never stored in the browser.
- **Lock staff session** continues to revoke the browser token immediately.

## Database

- No schema migration.
- No production records are included in this package.
