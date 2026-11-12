"""BOH Location Manager web staging entry point.

This first deployment deliberately performs read-only connectivity checks. The
operational screens are enabled only after the PostgreSQL migration is verified.
"""

from __future__ import annotations

import os
from contextlib import closing

import psycopg
import streamlit as st


APP_VERSION = "Web Staging 0.1"


def database_url() -> str:
    """Read the database URL from Streamlit Secrets or an environment variable."""
    try:
        return str(st.secrets["DATABASE_URL"])
    except (KeyError, FileNotFoundError):
        return os.environ.get("DATABASE_URL", "")


def database_status(url: str) -> tuple[bool, str, dict[str, int]]:
    """Verify PostgreSQL without changing data."""
    if not url:
        return False, "Database secret not configured", {}
    try:
        with closing(psycopg.connect(url, connect_timeout=8)) as connection:
            connection.read_only = True
            with connection.cursor() as cursor:
                cursor.execute("select current_database(), current_user")
                database, user = cursor.fetchone()
                cursor.execute(
                    """
                    select table_name
                    from information_schema.tables
                    where table_schema = 'public'
                    order by table_name
                    """
                )
                tables = [row[0] for row in cursor.fetchall()]
                counts: dict[str, int] = {}
                for table in ("observations", "current_assignments", "storage_containers"):
                    if table in tables:
                        cursor.execute(f'SELECT count(*) FROM "{table}"')
                        counts[table] = int(cursor.fetchone()[0])
        return True, f"Connected to {database} as {user}", counts
    except Exception as exc:  # shown as a controlled staging diagnostic
        return False, f"Connection failed: {exc}", {}


st.set_page_config(
    page_title="BOH Location Manager",
    page_icon="📦",
    layout="wide",
)

st.markdown(
    """
    <style>
      .stApp { background: #f7f8fa; color: #21364b; }
      .boh-header { padding: 1.1rem 1.35rem; background: white; border-radius: 14px;
                    border: 1px solid #e6e9ed; margin-bottom: 1rem; }
      .boh-kicker { color: #526a82; font-size: .78rem; letter-spacing: .08em; }
      .boh-title { color: #21364b; font-size: 1.75rem; font-weight: 750; margin: .15rem 0; }
      .boh-subtitle { color: #65788b; }
      .status-card { background: white; padding: 1rem 1.1rem; border-radius: 12px;
                     border: 1px solid #e6e9ed; min-height: 130px; }
    </style>
    """,
    unsafe_allow_html=True,
)

st.markdown(
    f"""
    <section class="boh-header">
      <div class="boh-kicker">ONLINE STAGING ENVIRONMENT</div>
      <div class="boh-title">BOH LOCATION MANAGER</div>
      <div class="boh-subtitle">Style-colour coverage and compartment management · {APP_VERSION}</div>
    </section>
    """,
    unsafe_allow_html=True,
)

st.warning(
    "This is the staging foundation. Operational scanning is intentionally disabled "
    "until the PostgreSQL migration and record reconciliation are complete."
)

ok, message, counts = database_status(database_url())
left, middle, right = st.columns(3)
with left:
    st.markdown('<div class="status-card"><b>Application</b><br><br>✅ Web runtime ready</div>', unsafe_allow_html=True)
with middle:
    icon = "✅" if ok else "⚠️"
    st.markdown(f'<div class="status-card"><b>Database</b><br><br>{icon} {message}</div>', unsafe_allow_html=True)
with right:
    detail = "<br>".join(f"{name}: {value:,}" for name, value in counts.items()) or "Awaiting schema migration"
    st.markdown(f'<div class="status-card"><b>Data validation</b><br><br>{detail}</div>', unsafe_allow_html=True)

st.subheader("Deployment sequence")
st.markdown(
    """
    1. Connect this staging app to the dedicated Supabase project.
    2. Apply the reviewed PostgreSQL schema migration.
    3. Import a copy of the SQLite production data.
    4. Reconcile every table and relationship.
    5. Enable Find Product and Locations in read-only mode.
    6. Enable scanning only after concurrent-user and audit tests pass.
    """
)

