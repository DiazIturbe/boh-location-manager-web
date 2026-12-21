# Merchandise Location Manager

### BOH–FOH Spatial Inventory Control & Operational Decision Support

<p align="center">
  <img src="https://github.com/DiazIturbe/DiazIturbe/blob/main/location-manager-cover.png?raw=true" alt="Stockroom shelving with a highlighted merchandise compartment and barcode scanner" width="620">
</p>

![Python](https://img.shields.io/badge/Python-3.x-3776AB?logo=python&logoColor=white)
![Streamlit](https://img.shields.io/badge/Streamlit-Web-FF4B4B?logo=streamlit&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-Data-4169E1?logo=postgresql&logoColor=white)
![Version](https://img.shields.io/badge/Version-0.16.8-176d52)

**[Video Walkthrough](https://youtu.be/XNG24f9ghz8)** · [Operational Application](https://boh-location-manager.streamlit.app/) · [Application Source](streamlit_app.py) · [Database Schema](migrations/001_initial_schema.sql)

> Know what is stored — and exactly where.

Developed from my experience in retail operations, the **Merchandise Location Manager** connects product catalogue information to precise physical storage positions. It gives store teams a shared reference for locating merchandise, replenishing displays, organizing collections and maintaining an auditable record of location changes.

Rather than relying on memory, handwritten lists or general stockroom areas, the system links each known product to specific compartments, sales-floor storage positions or movable containers.

## Project Snapshot

- **Status:** Deployed web application (Web 0.16.8)
- **Origins:** Evolved from the local BOH Location Manager V6.17.5 into a cloud-backed web application
- **Design scope:** 663 active storage destinations — 500 back-of-house compartments, 63 front-of-house storage positions and 100 movable clear-box containers (December 2026 snapshot)
- **Inputs:** Product catalogue, location identifiers and barcode scan observations
- **Outputs:** Searchable location assignments, spatial maps, printable reports and collection movement CSVs
- **Data platform:** PostgreSQL on Supabase; Streamlit web interface

---

## The Business Challenge

Even when merchandise is available in a store, finding the right item can be difficult if its exact storage location is not known. Staff must navigate multiple fixtures, shelves and containers, often relying on individual experience or repeatedly checking several locations.

This can delay replenishment, disrupt customer service and make it difficult to manage collections consistently across the stockroom and sales floor. The challenge is not just documenting inventory: it is **creating a reliable relationship between merchandise and physical space**.

## From Barcode to Location Intelligence

1. **Define the physical location** — model the stockroom as areas, fixtures, sides, columns and levels, alongside sales-floor storage positions and movable boxes.
2. **Capture the association** — authorized staff select or scan an exact destination before scanning merchandise barcodes. The application normalizes UPCs, looks up catalogue information and records the observation.
3. **Maintain current assignments** — store active merchandise-to-location relationships independently of historical observations, allowing selected assignments to be removed or cleared without erasing scan history.
4. **Locate and visualize** — search the catalogue by UPC or product attributes; show all known locations and their physical context on interactive maps and fixture front views.
5. **Plan and communicate** — use collection concentration analysis and printable storage sheets to support replenishment, stockroom organization and coordinated merchandise movements.

The system tracks **known product-location associations**, not physical unit quantities. A scan is an observation, and an active assignment is a location reference; neither is an authoritative stock-on-hand count.

## Application Walkthrough

The [operational application](https://boh-location-manager.streamlit.app/) includes a **How it works** guide. Its reference views use the connected operational datastore; they are not a separate synthetic demonstration. Access and use are subject to the organization's data-handling requirements.

### Find Product

Search by UPC, style-colour, description, department, collection or colour. View the product's known locations, including multiple positions simultaneously, highlighted on the relevant store map and fixture face.

### Scan & Update

Authorized staff select a precise storage destination and record merchandise scans using the scanner workflow. Duplicate observations are retained for auditability while current associations remain unique for each normalized UPC and location. Confirmed removal and clear actions deactivate current assignments and create separate audit events.

### BOH, FOH & Mobile Containers

The location model supports two distinct layers:

| Storage type | Spatial model |
|---|---|
| BOH — Areas A–C | Fixed and mobile fixtures, sides, columns and levels |
| FOH — Area D | Exact sales-floor storage positions |
| Clear boxes — Area E | Logical movable containers with a separately recorded physical host |

When a box is moved to another compartment, its recorded contents remain associated with the logical container. The system resolves the physical host and records the placement change separately, avoiding a need to rescan every item solely because the box moved.

### Collection Planning

The read-only collection workspace measures the distribution of catalogue styles and active UPCs across storage groups and areas. It highlights concentrations and isolated groups, supports fixture-level review and exports a movement-plan CSV so merchandising teams can assess consolidation opportunities before making changes.

### Operational Reports

The reporting workspace generates printable HTML reports for:

- Location and contents sheets, with maps and selected storage scopes
- Product location lists
- Data-quality exceptions and missing catalogue mappings
- Activity history

Area D and Area E location reports use a contents-first layout. BOH reports incorporate the spatial fixture structure. Reports are built from the same PostgreSQL data source as search and scanning.

---

## Technical Architecture

The web application separates the physical layout definition, current location relationships and historical records. Streamlit handles the interface, while PostgreSQL serves as the authoritative online datastore.

| Layer | Implementation |
|---|---|
| Web interface | Streamlit, responsive controls, SVG floor and fixture views |
| Spatial model | [boh_map.json](boh_map.json), hierarchical location identifiers |
| Product and assignment records | PostgreSQL catalogue, current assignments and location metadata |
| Operational history | Scan observations, assignment events and container-placement events |
| Reporting | Printable HTML, collection movement CSV, parameterized database queries |
| Cloud platform | Supabase PostgreSQL and Streamlit Community Cloud |

The application records scans and related updates in database transactions. Reconciliation checks identify unmapped products, invalid assignment locations and invalid container placements. Map and compartment interactions in the Scan & Update workspace use a localized Streamlit fragment to avoid unnecessarily refreshing the entire page.

## Repository Structure

```text
📁 assets/                    Branding and interface artwork
📁 migrations/
├── 📄 001_initial_schema.sql        Initial PostgreSQL schema
└── 📄 002_operational_tables.sql     Operational tables
📁 tools/
├── 📄 migrate_sqlite_to_postgres.py  Controlled migration utility
└── 📄 migrate_sqlite_to_postgres 2.py Alternate migration file
📁 .devcontainer/              Development configuration
📄 streamlit_app.py             Web application and reporting logic
📄 boh_map.json                 Spatial layout configuration
📄 requirements.txt             Python dependencies
📄 CHANGELOG.md                  Consolidated web release history
📄 .gitignore
📄 README.md
```

See the [changelog](CHANGELOG.md) for the consolidated web release history, including [Web 0.14.7](CHANGELOG.md#web-0147), which corrected independent interaction with both sides of mobile fixtures. The current source identifies itself as Web 0.16.8.

## Development & Deployment

This repository contains the **operational application source**, not a self-contained sample-data package. Do not connect a local development instance to production merely to explore the interface.

Install dependencies locally using an isolated environment (macOS/Linux):

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
streamlit run streamlit_app.py
```

Before running the app, configure a dedicated, authorized development database. Set `DATABASE_URL` to the development connection string and `STAFF_ACCESS_CODE` to a private development-only code if testing authorized scanning. For deployment, configure these keys through Streamlit Community Cloud Secrets. Keep real values, local secrets files and production credentials outside version control.

### Database migration safeguards

- The initial schema is in [001_initial_schema.sql](migrations/001_initial_schema.sql); remaining operational tables are in [002_operational_tables.sql](migrations/002_operational_tables.sql).
- The one-time [SQLite-to-PostgreSQL migration utility](tools/migrate_sqlite_to_postgres.py) was designed to open the source read-only, refuse a populated destination, and commit only after table counts match.
- Apply schemas and migration scripts only to the intended dedicated environment, after reviewing backups and the destination state. Do not run the migration automatically as part of application startup.

### Access and Data Protection

- The current deployment supports read-only reference views and staff-authorized scanning. Read-only access does not necessarily mean that operational data is appropriate for public disclosure.
- Staff scanning uses a private configured access code. Optional trusted-device sessions use signed, expiring tokens (eight hours), with a lock action and invalidation when the code changes.
- Never commit database files, connection strings, secrets, real staff access codes, production exports or backups. The repository's ignore rules exclude local configuration and common database/backup formats.
- Preserve observation and assignment history during operational updates. Review the permitted audience for production data and use synthetic data in any public portfolio demonstration.

## Future Enhancements

- A self-contained synthetic-data demonstration for portfolio and training use
- Improved catalogue quality and automated integrity checks
- More detailed collection concentration and space-utilization analysis
- Configurable location templates for additional store layouts
- Enhanced reporting, role-based access and multi-store management

---

## Author

**Diego Díaz Iturbe**

Business Transformation · Data & Analytics · Digital Innovation

[Portfolio](https://impactomex.wixsite.com/eportfolio) · [LinkedIn](https://www.linkedin.com/in/diaziturbe/)
