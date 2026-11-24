import sqlite3

import pytest
from fastapi.testclient import TestClient

import main


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DATABASE", tmp_path / "migration-test.db")
    uploads = tmp_path / "uploads"
    uploads.mkdir()
    monkeypatch.setattr(main, "UPLOAD_DIR", uploads)
    monkeypatch.setenv("FLOODLENS_ADMIN_USERNAME", "migration-admin")
    monkeypatch.setenv("FLOODLENS_ADMIN_PASSWORD", "migration-test-password")
    monkeypatch.setenv("FLOODLENS_SECRET_KEY", "migration-test-secret-key")
    main.initialize_database()
    with TestClient(main.app) as test_client:
        yield test_client


def test_initialize_database_is_idempotent_and_preserves_reports(client):
    payload = {
        "reporter_type": "Guest",
        "reporter_name": "Migration Test",
        "district": "Batticaloa",
        "location_name": "Legacy Test Location",
        "latitude": 7.73,
        "longitude": 81.69,
        "location_method": "map",
        "severity": "Moderate",
        "description": "Must remain after a second initialization.",
        "client_id": "migration-idempotency-test",
    }
    created = client.post("/api/reports", json=payload)
    assert created.status_code == 201
    reference = created.json()["reference"]

    main.initialize_database()
    main.initialize_database()

    with main.get_connection() as connection:
        row = connection.execute(
            "SELECT reference, reporter_name, description, verification_status "
            "FROM reports WHERE reference = ?",
            (reference,),
        ).fetchone()
        tables = {
            item["name"]
            for item in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }

    assert row is not None
    assert row["reporter_name"] == "Migration Test"
    assert row["description"] == "Must remain after a second initialization."
    assert row["verification_status"] == "UNVERIFIED"
    assert {
        "reports",
        "admin_audit",
        "admin_login_attempts",
        "intelligence_settings",
        "intelligence_alerts",
        "notification_outbox",
        "notification_deduplication",
        "notification_preferences",
        "daily_digest_log",
        "district_intelligence_state",
    }.issubset(tables)


def test_initialize_database_adds_missing_columns_without_losing_legacy_rows(
    tmp_path, monkeypatch
):
    legacy_database = tmp_path / "legacy.db"
    monkeypatch.setattr(main, "DATABASE", legacy_database)

    with sqlite3.connect(legacy_database) as connection:
        connection.execute("""
            CREATE TABLE reports (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                reference TEXT UNIQUE NOT NULL,
                reporter_type TEXT NOT NULL,
                reporter_name TEXT,
                phone TEXT,
                district TEXT NOT NULL,
                location_name TEXT,
                latitude REAL,
                longitude REAL,
                location_method TEXT NOT NULL,
                severity TEXT NOT NULL,
                description TEXT NOT NULL,
                verification_status TEXT NOT NULL DEFAULT 'UNVERIFIED',
                ai_classification TEXT NOT NULL DEFAULT 'PENDING',
                created_at TEXT NOT NULL
            )
        """)
        connection.execute("""
            INSERT INTO reports (
                reference, reporter_type, reporter_name, district,
                location_method, severity, description, created_at
            ) VALUES (
                'LEGACY-001', 'Guest', 'Old Reporter', 'Batticaloa',
                'manual', 'Moderate', 'Existing row must survive', '2026-01-01T00:00:00Z'
            )
        """)
        connection.execute("""
            CREATE TABLE notification_outbox (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                alert_id INTEGER,
                notification_type TEXT NOT NULL,
                recipient TEXT NOT NULL,
                subject TEXT NOT NULL,
                body TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'PENDING',
                attempts INTEGER NOT NULL DEFAULT 0,
                last_error TEXT,
                created_at TEXT NOT NULL,
                sent_at TEXT
            )
        """)
        connection.execute("""
            INSERT INTO notification_outbox (
                notification_type, recipient, subject, body, created_at
            ) VALUES ('EMAIL', 'test@example.invalid', 'Legacy', 'Keep me', '2026-01-01T00:00:00Z')
        """)

    main.initialize_database()

    with main.get_connection() as connection:
        report = connection.execute(
            "SELECT reporter_name, description, review_notes, client_id, photo_path "
            "FROM reports WHERE reference='LEGACY-001'"
        ).fetchone()
        notification = connection.execute(
            "SELECT subject, body, priority, next_attempt_at, provider_status "
            "FROM notification_outbox WHERE id=1"
        ).fetchone()

    assert report["reporter_name"] == "Old Reporter"
    assert report["description"] == "Existing row must survive"
    assert report["review_notes"] is None
    assert report["client_id"] is None
    assert report["photo_path"] is None
    assert notification["subject"] == "Legacy"
    assert notification["body"] == "Keep me"
    assert notification["priority"] == "NORMAL"
