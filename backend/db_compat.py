"""SQLite/PostgreSQL compatibility layer for HYDROSENTRY.

SQLite remains the default for local development. Set DATABASE_URL to a PostgreSQL
connection string in hosted environments. SQL is adapted at the connection boundary
so the existing application queries can be migrated incrementally.
"""
from __future__ import annotations

import re
import sqlite3
from typing import Any

AUTO_ID_TABLES = {
    "reports", "report_ai_analyses", "admin_audit",
    "intelligence_alerts", "notification_outbox",
}

class PostgresCursor:
    def __init__(self, cursor, lastrowid=None):
        self._cursor = cursor
        self.lastrowid = lastrowid

    @property
    def rowcount(self):
        return self._cursor.rowcount

    def fetchone(self):
        return self._cursor.fetchone()

    def fetchall(self):
        return self._cursor.fetchall()

class PostgresConnection:
    def __init__(self, raw):
        self.raw = raw

    def execute(self, statement: str, parameters: Any = ()):
        sql = statement.strip()
        if re.fullmatch(r"PRAGMA\s+foreign_keys\s*=\s*ON", sql, re.I):
            return PostgresCursor(_EmptyCursor())

        pragma = re.fullmatch(r"PRAGMA\s+table_info\((\w+)\)", sql, re.I)
        if pragma:
            table = pragma.group(1).lower()
            cur = self.raw.execute(
                """SELECT column_name AS name
                   FROM information_schema.columns
                   WHERE table_schema = current_schema() AND table_name = %s
                   ORDER BY ordinal_position""",
                (table,),
            )
            return PostgresCursor(cur)

        if re.fullmatch(r"BEGIN\s+IMMEDIATE", sql, re.I):
            # SQLite BEGIN IMMEDIATE serializes the login-throttle write path.
            sql = "SELECT pg_advisory_xact_lock(817263541)"

        sql = re.sub(
            r"\bINTEGER\s+PRIMARY\s+KEY\s+AUTOINCREMENT\b",
            "BIGSERIAL PRIMARY KEY", sql, flags=re.I
        )
        ignore = bool(re.match(r"INSERT\s+OR\s+IGNORE\s+INTO\b", sql, re.I))
        if ignore:
            sql = re.sub(r"^INSERT\s+OR\s+IGNORE\s+INTO", "INSERT INTO", sql, flags=re.I)

        sql = sql.replace("?", "%s")
        if ignore:
            sql = sql.rstrip().rstrip(";") + " ON CONFLICT DO NOTHING"

        table_match = re.match(r"INSERT\s+INTO\s+([a-zA-Z_][\w]*)", sql, re.I)
        auto_id = bool(
            table_match
            and table_match.group(1).lower() in AUTO_ID_TABLES
            and not re.search(r"\bRETURNING\b", sql, re.I)
        )
        if auto_id:
            sql = sql.rstrip().rstrip(";") + " RETURNING id"

        try:
            cur = self.raw.execute(sql, parameters or ())
            lastrowid = None
            if auto_id:
                returned = cur.fetchone()
                if returned:
                    lastrowid = returned["id"]
            return PostgresCursor(cur, lastrowid)
        except Exception as exc:
            try:
                from psycopg import IntegrityError
                if isinstance(exc, IntegrityError):
                    raise sqlite3.IntegrityError(str(exc)) from exc
            except ImportError:
                pass
            raise

    def commit(self):
        self.raw.commit()

    def rollback(self):
        self.raw.rollback()

    def close(self):
        self.raw.close()

class _EmptyCursor:
    rowcount = 0
    def fetchone(self): return None
    def fetchall(self): return []

def connect_postgres(database_url: str) -> PostgresConnection:
    try:
        import psycopg
        from psycopg.rows import dict_row
    except ImportError as exc:
        raise RuntimeError(
            "PostgreSQL support requires psycopg[binary]. Install backend requirements."
        ) from exc
    url = database_url.strip()
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    raw = psycopg.connect(url, row_factory=dict_row, connect_timeout=15)
    return PostgresConnection(raw)
