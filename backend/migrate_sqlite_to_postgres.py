"""One-time, repeatable SQLite -> PostgreSQL migration for HYDROSENTRY.

Usage:
  set DATABASE_URL=postgresql://...
  python migrate_sqlite_to_postgres.py --source floodlens.db

The source SQLite database is opened read-only and is never modified.
Existing PostgreSQL rows are preserved; conflicting primary/unique keys are skipped.
Run with the same app version that will be deployed.
"""
from __future__ import annotations

import argparse
import os
import re
import sqlite3
import sys

import psycopg
from psycopg import sql

import main


def migrate(source_path: str):
    database_url = os.environ.get("DATABASE_URL", "").strip()
    if not database_url:
        raise SystemExit("DATABASE_URL must point to the target PostgreSQL database.")
    if not os.path.isfile(source_path):
        raise SystemExit(f"SQLite source database not found: {source_path}")

    # Create any tables/migrations introduced by this application version first.
    main.initialize_database()
    main.initialize_newsfirst_database()

    source = sqlite3.connect(f"file:{os.path.abspath(source_path)}?mode=ro", uri=True)
    source.row_factory = sqlite3.Row
    tables = [
        row["name"] for row in source.execute(
            "SELECT name FROM sqlite_master WHERE type='table' "
            "AND name NOT LIKE 'sqlite_%' ORDER BY name"
        ).fetchall()
    ]

    target_url = database_url
    if target_url.startswith("postgres://"):
        target_url = "postgresql://" + target_url[len("postgres://"):]

    copied = {}
    with psycopg.connect(target_url) as target:
        with target.cursor() as cur:
            target_tables = {
                row[0] for row in cur.execute(
                    "SELECT table_name FROM information_schema.tables "
                    "WHERE table_schema=current_schema()"
                ).fetchall()
            }
            for table in tables:
                if table not in target_tables:
                    print(f"SKIP {table}: not part of current HYDROSENTRY schema")
                    continue
                if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", table):
                    raise ValueError(f"Unsafe SQLite table name: {table}")
                rows = source.execute(f'SELECT * FROM "{table}"').fetchall()
                if not rows:
                    copied[table] = 0
                    continue
                columns = list(rows[0].keys())
                if any(not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", c) for c in columns):
                    raise ValueError(f"Unsafe column name in {table}")
                statement = sql.SQL("INSERT INTO {} ({}) VALUES ({}) ON CONFLICT DO NOTHING").format(
                    sql.Identifier(table),
                    sql.SQL(", ").join(map(sql.Identifier, columns)),
                    sql.SQL(", ").join(sql.Placeholder() for _ in columns),
                )
                count = 0
                for row in rows:
                    cur.execute(statement, tuple(row[c] for c in columns))
                    count += max(cur.rowcount, 0)
                copied[table] = count

            # Explicitly imported IDs must not leave PostgreSQL sequences behind.
            for table in ("reports", "report_ai_analyses", "admin_audit",
                          "intelligence_alerts", "notification_outbox"):
                if table not in target_tables:
                    continue
                cur.execute(
                    sql.SQL(
                        "SELECT setval(pg_get_serial_sequence(%s, 'id'), "
                        "COALESCE(MAX(id), 1), MAX(id) IS NOT NULL) FROM {}"
                    ).format(sql.Identifier(table)),
                    (table,),
                )
        target.commit()
    source.close()

    print("Migration finished. Inserted rows (existing conflicting rows skipped):")
    for table, count in copied.items():
        print(f"  {table}: {count}")
    print("Source SQLite database was opened read-only and left unchanged.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", default=os.path.join(os.path.dirname(__file__), "floodlens.db"))
    args = parser.parse_args()
    migrate(args.source)
