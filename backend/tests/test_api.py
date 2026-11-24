import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import main


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DATABASE", tmp_path / "hydrosentry-test.db")
    uploads = tmp_path / "uploads"
    uploads.mkdir()
    monkeypatch.setattr(main, "UPLOAD_DIR", uploads)
    monkeypatch.setenv("FLOODLENS_ADMIN_USERNAME", "test-admin")
    monkeypatch.setenv("FLOODLENS_ADMIN_PASSWORD", "test-password-strong")
    monkeypatch.setenv("FLOODLENS_SECRET_KEY", "test-only-secret-key-with-sufficient-length")
    main.initialize_database()
    with TestClient(main.app) as test_client:
        yield test_client


def report_payload(client_id="test-client-0001"):
    return {
        "reporter_type": "Guest",
        "reporter_name": "Test Reporter",
        "district": "Batticaloa",
        "location_name": "Test Location",
        "latitude": 7.73,
        "longitude": 81.69,
        "location_method": "map",
        "severity": "Moderate",
        "description": "Automated test report for API validation.",
        "client_id": client_id,
    }


def test_public_report_creation_and_idempotent_retry(client):
    first = client.post("/api/reports", json=report_payload())
    second = client.post("/api/reports", json=report_payload())

    assert first.status_code == 201
    assert second.status_code == 201
    assert first.json()["reference"] == second.json()["reference"]
    assert first.json()["verification_status"] == "UNVERIFIED"


def test_public_report_validation_rejects_invalid_coordinates(client):
    payload = report_payload("test-client-0002")
    payload["latitude"] = 120

    response = client.post("/api/reports", json=payload)
    assert response.status_code == 422


def test_admin_login_rate_limit_is_persistent_and_returns_retry_after(client, tmp_path):
    for _ in range(main.ADMIN_LOGIN_MAX_FAILURES - 1):
        response = client.post(
            "/api/admin/login",
            json={"username": "wrong", "password": "wrong"}
        )
        assert response.status_code == 401

    locked = client.post(
        "/api/admin/login",
        json={"username": "wrong", "password": "wrong"}
    )
    assert locked.status_code == 429
    assert int(locked.headers["Retry-After"]) > 0

    blocked = client.post(
        "/api/admin/login",
        json={"username": "test-admin", "password": "test-password-strong"}
    )
    assert blocked.status_code == 429

    with main.get_connection() as connection:
        row = connection.execute(
            "SELECT failures, locked_until FROM admin_login_attempts"
        ).fetchone()

    assert row["failures"] == main.ADMIN_LOGIN_MAX_FAILURES
    assert row["locked_until"] is not None


def test_successful_admin_login_returns_bearer_token(client):
    response = client.post(
        "/api/admin/login",
        json={"username": "test-admin", "password": "test-password-strong"}
    )
    assert response.status_code == 200
    token = response.json()["access_token"]

    protected = client.get(
        "/api/admin/reports",
        headers={"Authorization": f"Bearer {token}"}
    )
    assert protected.status_code == 200
    assert protected.json() == []


def test_admin_endpoints_reject_missing_token(client):
    response = client.get("/api/admin/reports")
    assert response.status_code == 401
