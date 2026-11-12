"""One-time, count-verified SQLite to PostgreSQL staging migration.

The source database is opened read-only. The destination must be empty. The
database URL is read from DATABASE_URL and is never written to disk.
"""

from __future__ import annotations

import argparse
import os
import sqlite3
from pathlib import Path

import psycopg
from psycopg import sql


TABLES = [
    "app_metadata",
    "location_metadata",
    "storage_containers",
    "observations",
    "current_assignments",
    "assignment_events",
    "movement_events",
    "verification_sessions",
    "verification_expected",
    "verification_scans",
    "verification_results",
    "invalid_scans",
    "merchandise_eligibility",
    "inventory_snapshots",
    "inventory_movements",
    "current_container_placements",
    "container_placement_events",
]

BOOLEAN_COLUMNS = {
    "location_metadata": {"active"},
    "storage_containers": {"active"},
    "current_assignments": {"active"},
}


def sqlite_connection(path: Path) -> sqlite3.Connection:
    # Read-only still honours an existing WAL file; immutable mode would ignore
    # it and could omit the most recently committed production scans.
    uri = f"file:{path.resolve()}?mode=ro"
    connection = sqlite3.connect(uri, uri=True)
    connection.row_factory = sqlite3.Row
    return connection


def table_columns(connection: sqlite3.Connection, table: str) -> list[str]:
    return [row[1] for row in connection.execute(f'pragma table_info("{table}")')]


def convert_row(table: str, columns: list[str], row: sqlite3.Row) -> tuple:
    values = []
    for column in columns:
        value = row[column]
        if column in BOOLEAN_COLUMNS.get(table, set()) and value is not None:
            value = bool(value)
        values.append(value)
    return tuple(values)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--sqlite", required=True, type=Path)
    args = parser.parse_args()
    database_url = os.environ.get("DATABASE_URL", "").strip()
    if not database_url:
        raise SystemExit("DATABASE_URL is not set.")
    if not args.sqlite.is_file():
        raise SystemExit(f"SQLite file not found: {args.sqlite}")

    with sqlite_connection(args.sqlite) as source, psycopg.connect(database_url) as target:
        source_tables = {
            row[0] for row in source.execute("select name from sqlite_master where type='table'")
        }
        with target.cursor() as cursor:
            destination_counts = {}
            for table in TABLES:
                cursor.execute(sql.SQL("select count(*) from {}").format(sql.Identifier(table)))
                destination_counts[table] = cursor.fetchone()[0]
            metadata_keys = set()
            if destination_counts.get("app_metadata"):
                cursor.execute("select key from app_metadata")
                metadata_keys = {row[0] for row in cursor.fetchall()}
            allowed_metadata = {"web_schema_version"}
            populated = {
                name: count
                for name, count in destination_counts.items()
                if count and not (name == "app_metadata" and metadata_keys <= allowed_metadata)
            }
            if populated:
                raise SystemExit(f"Destination is not empty; migration cancelled: {populated}")

            expected = {}
            for table in TABLES:
                if table not in source_tables:
                    expected[table] = 0
                    continue
                columns = table_columns(source, table)
                rows = source.execute(f'select * from "{table}"').fetchall()
                expected[table] = len(rows) + (
                    destination_counts[table] if table == "app_metadata" else 0
                )
                if not rows:
                    continue
                statement = sql.SQL("insert into {} ({}) values ({})").format(
                    sql.Identifier(table),
                    sql.SQL(", ").join(map(sql.Identifier, columns)),
                    sql.SQL(", ").join(sql.Placeholder() for _ in columns),
                )
                cursor.executemany(
                    statement,
                    [convert_row(table, columns, row) for row in rows],
                )

            for table, expected_count in expected.items():
                cursor.execute(sql.SQL("select count(*) from {}").format(sql.Identifier(table)))
                actual_count = cursor.fetchone()[0]
                if actual_count != expected_count:
                    raise RuntimeError(
                        f"Count mismatch for {table}: source={expected_count}, destination={actual_count}"
                    )

            for table in TABLES:
                columns = table_columns(source, table) if table in source_tables else []
                if "id" in columns:
                    cursor.execute(
                        sql.SQL(
                            "select setval(pg_get_serial_sequence(%s, 'id'), "
                            "coalesce((select max(id) from {}), 1), true)"
                        ).format(sql.Identifier(table)),
                        (table,),
                    )
        target.commit()

    print("Migration committed and all table counts reconciled.")
    for table, count in expected.items():
        print(f"{table}: {count}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

