from db_compat import PostgresConnection

class FakeCursor:
    rowcount = 1
    def __init__(self, row=None):
        self.row = row
    def fetchone(self):
        row, self.row = self.row, None
        return row
    def fetchall(self):
        return []

class FakeRaw:
    def __init__(self):
        self.sql = []
    def execute(self, statement, parameters=()):
        self.sql.append((statement, parameters))
        return FakeCursor({"id": 42} if "RETURNING id" in statement else None)

def test_postgres_adapter_converts_autoincrement_and_lastrowid():
    raw = FakeRaw()
    conn = PostgresConnection(raw)
    cursor = conn.execute(
        "INSERT INTO reports (reference) VALUES (?)", ("FL-TEST",)
    )
    assert "VALUES (%s) RETURNING id" in raw.sql[-1][0]
    assert raw.sql[-1][1] == ("FL-TEST",)
    assert cursor.lastrowid == 42

def test_postgres_adapter_converts_insert_or_ignore():
    raw = FakeRaw()
    conn = PostgresConnection(raw)
    cursor = conn.execute(
        "INSERT OR IGNORE INTO notification_deduplication (alert_id) VALUES (?)",
        (12,),
    )
    assert "INSERT INTO notification_deduplication" in raw.sql[-1][0]
    assert "ON CONFLICT DO NOTHING" in raw.sql[-1][0]
    assert cursor.rowcount == 1

def test_postgres_adapter_emulates_pragma_table_info():
    raw = FakeRaw()
    conn = PostgresConnection(raw)
    conn.execute("PRAGMA table_info(reports)")
    assert "information_schema.columns" in raw.sql[-1][0]
    assert raw.sql[-1][1] == ("reports",)
