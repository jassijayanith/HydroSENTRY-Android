from contextlib import asynccontextmanager, contextmanager
from datetime import datetime, timezone, timedelta
from zoneinfo import ZoneInfo
from pathlib import Path
from typing import Optional
import asyncio
import base64
import hashlib
import hmac
import json
import re
import os
import smtplib
import ssl
from email.message import EmailMessage
import secrets
import sqlite3
import time
import uuid
import urllib.parse
import urllib.request
import urllib.error

from fastapi import (
    FastAPI, HTTPException, Query, Depends, UploadFile, File, Form, Request
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, model_validator


BASE_DIR = Path(__file__).resolve().parent
DATABASE = BASE_DIR / "floodlens.db"
UPLOAD_DIR = BASE_DIR / "uploads"
MAX_PHOTO_SIZE = 5 * 1024 * 1024
TOKEN_LIFETIME = 8 * 60 * 60
ADMIN_LOGIN_MAX_FAILURES = 5
ADMIN_LOGIN_WINDOW_SECONDS = 15 * 60
bearer_scheme = HTTPBearer(auto_error=False)

UPLOAD_DIR.mkdir(parents=True, exist_ok=True)


# --------------------------------------------------
# DATABASE
# --------------------------------------------------

@contextmanager
def get_connection():
    connection = sqlite3.connect(DATABASE, timeout=20)
    connection.row_factory = sqlite3.Row
    try:
        connection.execute("PRAGMA foreign_keys = ON")
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def initialize_database():
    with get_connection() as connection:
        connection.execute("""
            CREATE TABLE IF NOT EXISTS reports (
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

        existing_columns = {
            row["name"]
            for row in connection.execute(
                "PRAGMA table_info(reports)"
            ).fetchall()
        }

        migrations = {
            "review_notes": "TEXT",
            "reviewed_by": "TEXT",
            "reviewed_at": "TEXT",
            "client_id": "TEXT",
            "photo_path": "TEXT",
            "ai_status": "TEXT NOT NULL DEFAULT 'PENDING'",
            "ai_confidence": "REAL",
            "ai_analyzed_at": "TEXT",
            "ai_result_json": "TEXT",
        }

        for column, data_type in migrations.items():
            if column not in existing_columns:
                connection.execute(
                    f"ALTER TABLE reports ADD COLUMN {column} {data_type}"
                )

        # A phone-generated client ID can only identify one report.
        # Existing reports have NULL client_id and remain unchanged.
        connection.execute("""
            CREATE UNIQUE INDEX IF NOT EXISTS idx_reports_client_id
            ON reports(client_id)
            WHERE client_id IS NOT NULL
        """)

        connection.execute("""
            CREATE TABLE IF NOT EXISTS admin_login_attempts (
                bucket_key TEXT PRIMARY KEY,
                failures INTEGER NOT NULL DEFAULT 0,
                window_started_at REAL NOT NULL,
                locked_until REAL
            )
        """)
        connection.execute("""
            CREATE INDEX IF NOT EXISTS idx_admin_login_locked_until
            ON admin_login_attempts(locked_until)
        """)

        connection.execute("""
            CREATE TABLE IF NOT EXISTS admin_audit (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                reference TEXT NOT NULL,
                admin_username TEXT NOT NULL,
                action TEXT NOT NULL,
                previous_status TEXT NOT NULL,
                new_status TEXT NOT NULL,
                notes TEXT,
                created_at TEXT NOT NULL
            )
        """)


        connection.execute("""
            CREATE TABLE IF NOT EXISTS intelligence_settings (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                window_hours INTEGER NOT NULL DEFAULT 24,
                severe_threshold INTEGER NOT NULL DEFAULT 3,
                total_threshold INTEGER NOT NULL DEFAULT 8,
                cooldown_minutes INTEGER NOT NULL DEFAULT 180,
                updated_at TEXT NOT NULL,
                updated_by TEXT NOT NULL
            )
        """)
        connection.execute("""
            INSERT OR IGNORE INTO intelligence_settings (
                id, window_hours, severe_threshold, total_threshold,
                cooldown_minutes, updated_at, updated_by
            ) VALUES (1, 24, 3, 8, 180, ?, 'system')
        """, (datetime.now(timezone.utc).isoformat(),))

        connection.execute("""
            CREATE TABLE IF NOT EXISTS intelligence_alerts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                district TEXT NOT NULL,
                alert_type TEXT NOT NULL,
                level TEXT NOT NULL,
                title TEXT NOT NULL,
                message TEXT NOT NULL,
                report_count INTEGER NOT NULL,
                severe_count INTEGER NOT NULL,
                window_hours INTEGER NOT NULL,
                created_at TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'OPEN',
                acknowledged_by TEXT,
                acknowledged_at TEXT
            )
        """)
        connection.execute("""
            CREATE INDEX IF NOT EXISTS idx_intelligence_alerts_created
            ON intelligence_alerts(created_at DESC)
        """)

        connection.execute("""
            CREATE TABLE IF NOT EXISTS notification_outbox (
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
        notification_columns = {
            row["name"] for row in connection.execute(
                "PRAGMA table_info(notification_outbox)"
            ).fetchall()
        }
        notification_migrations = {
            "priority": "TEXT NOT NULL DEFAULT 'NORMAL'",
            "next_attempt_at": "TEXT",
            "last_attempt_at": "TEXT",
            "provider_message_id": "TEXT",
            "provider_status": "TEXT",
        }
        for column, data_type in notification_migrations.items():
            if column not in notification_columns:
                connection.execute(
                    f"ALTER TABLE notification_outbox ADD COLUMN {column} {data_type}"
                )

        connection.execute("""
            CREATE INDEX IF NOT EXISTS idx_notification_outbox_status
            ON notification_outbox(status, next_attempt_at, id)
        """)
        # A separate idempotency ledger protects alert emails without deleting
        # or rewriting any existing notification history.
        connection.execute("""
            CREATE TABLE IF NOT EXISTS notification_deduplication (
                alert_id INTEGER NOT NULL,
                notification_type TEXT NOT NULL,
                created_at TEXT NOT NULL,
                PRIMARY KEY (alert_id, notification_type)
            )
        """)
        connection.execute("""
            INSERT OR IGNORE INTO notification_deduplication (
                alert_id, notification_type, created_at
            )
            SELECT alert_id, notification_type, MIN(created_at)
            FROM notification_outbox
            WHERE alert_id IS NOT NULL AND notification_type='EMAIL'
            GROUP BY alert_id, notification_type
        """)
        connection.execute("""
            CREATE TABLE IF NOT EXISTS notification_preferences (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                daily_digest_enabled INTEGER NOT NULL DEFAULT 0,
                daily_digest_hour INTEGER NOT NULL DEFAULT 18,
                updated_at TEXT NOT NULL,
                updated_by TEXT NOT NULL DEFAULT 'system'
            )
        """)
        connection.execute("""
            INSERT OR IGNORE INTO notification_preferences (id, daily_digest_enabled, daily_digest_hour, updated_at, updated_by)
            VALUES (1, 0, 18, ?, 'system')
        """, (datetime.now(timezone.utc).isoformat(),))
        connection.execute("""
            CREATE TABLE IF NOT EXISTS daily_digest_log (
                local_date TEXT PRIMARY KEY, created_at TEXT NOT NULL, notification_id INTEGER
            )
        """)
        connection.execute("""
            CREATE TABLE IF NOT EXISTS district_intelligence_state (
                district TEXT PRIMARY KEY, level TEXT NOT NULL, report_count INTEGER NOT NULL,
                severe_count INTEGER NOT NULL, updated_at TEXT NOT NULL
            )
        """)
        connection.execute("""
            UPDATE notification_outbox SET status='PENDING'
            WHERE status='SENDING'
        """)


# --------------------------------------------------
# REPORT MODELS
# --------------------------------------------------

class ReportCreate(BaseModel):
    reporter_type: str = Field(pattern="^(Guest|Registered)$")
    reporter_name: str | None = Field(default=None, max_length=100)
    phone: str | None = Field(default=None, max_length=30)

    district: str = Field(min_length=2, max_length=100)
    location_name: str | None = Field(default=None, max_length=200)

    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)

    location_method: str = Field(pattern="^(gps|map|manual)$")
    severity: str = Field(pattern="^(Low|Moderate|Severe)$")
    description: str = Field(min_length=5, max_length=3000)

    # Generated once on the phone and reused for every retry.
    client_id: str | None = Field(default=None, min_length=8, max_length=64)

    @model_validator(mode="after")
    def validate_report(self):
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError(
                "Latitude and longitude must be supplied together."
            )

        if self.reporter_type == "Registered" and not self.phone:
            raise ValueError(
                "Registered reporters must provide a phone number."
            )

        return self


class PublicReport(BaseModel):
    reference: str
    district: str
    location_name: str | None
    latitude: float | None
    longitude: float | None
    location_method: str
    severity: str
    description: str
    verification_status: str
    ai_classification: str
    created_at: str
    photo_url: str | None = None
    ai_status: str = "PENDING"
    ai_confidence: float | None = None
    ai_analyzed_at: str | None = None


class AdminReport(PublicReport):
    reporter_type: str
    reporter_name: str | None
    phone: str | None
    review_notes: str | None
    reviewed_by: str | None
    reviewed_at: str | None
    ai_analysis: dict | list | None = None
    ai_analysis_created_at: str | None = None


class AdminLogin(BaseModel):
    username: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=1, max_length=200)


class VerificationUpdate(BaseModel):
    status: str = Field(pattern="^(VERIFIED|REJECTED|UNVERIFIED)$")
    notes: str | None = Field(default=None, max_length=1000)


class NotificationPreferencesUpdate(BaseModel):
    daily_digest_enabled: bool
    daily_digest_hour: int = Field(ge=0, le=23)


class IntelligenceSettingsUpdate(BaseModel):
    window_hours: int = Field(ge=1, le=168)
    severe_threshold: int = Field(ge=1, le=100)
    total_threshold: int = Field(ge=2, le=500)
    cooldown_minutes: int = Field(ge=5, le=1440)


# --------------------------------------------------
# ADMIN TOKEN AUTHENTICATION
# --------------------------------------------------

def encode_token_part(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).decode().rstrip("=")


def decode_token_part(value: str) -> bytes:
    padding = "=" * (-len(value) % 4)
    return base64.urlsafe_b64decode(value + padding)


def create_admin_token(username: str) -> str:
    secret_key = os.environ.get("FLOODLENS_SECRET_KEY")

    if not secret_key:
        raise HTTPException(
            status_code=503,
            detail="Admin authentication is not configured."
        )

    payload = {
        "username": username,
        "expires": int(time.time()) + TOKEN_LIFETIME
    }

    encoded = encode_token_part(
        json.dumps(payload, separators=(",", ":")).encode()
    )

    signature = hmac.new(
        secret_key.encode(),
        encoded.encode(),
        hashlib.sha256
    ).digest()

    return encoded + "." + encode_token_part(signature)


def require_admin(
    credentials: HTTPAuthorizationCredentials | None = Depends(
        bearer_scheme
    )
):
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=401,
            detail="Administrator login required."
        )

    secret_key = os.environ.get("FLOODLENS_SECRET_KEY")

    if not secret_key:
        raise HTTPException(
            status_code=503,
            detail="Admin authentication is not configured."
        )

    try:
        encoded, supplied_signature = credentials.credentials.split(".", 1)

        expected_signature = hmac.new(
            secret_key.encode(),
            encoded.encode(),
            hashlib.sha256
        ).digest()

        actual_signature = decode_token_part(supplied_signature)

        if not hmac.compare_digest(expected_signature, actual_signature):
            raise ValueError("Invalid signature")

        payload = json.loads(decode_token_part(encoded))

        if int(payload["expires"]) < int(time.time()):
            raise ValueError("Token expired")

        username = payload["username"]

        if not isinstance(username, str) or not username:
            raise ValueError("Invalid username")

        configured_username = os.environ.get("FLOODLENS_ADMIN_USERNAME")

        if not configured_username or not hmac.compare_digest(username, configured_username):
            raise ValueError("Invalid administrator")

        return username

    except Exception:
        raise HTTPException(
            status_code=401,
            detail="Invalid or expired administrator token."
        )


# --------------------------------------------------
# REPORT STORAGE HELPERS
# --------------------------------------------------

def get_report_by_reference(reference: str):
    with get_connection() as connection:
        result = connection.execute("""
            SELECT reference, district, location_name,
                   latitude, longitude, location_method,
                   severity, description, verification_status,
                   ai_classification, ai_status, ai_confidence, ai_analyzed_at, created_at,
                   CASE WHEN photo_path IS NOT NULL
                        THEN '/uploads/' || photo_path
                        ELSE NULL END AS photo_url
            FROM reports
            WHERE reference = ?
        """, (reference,)).fetchone()

    if result is None:
        raise HTTPException(status_code=404, detail="Report not found")

    return dict(result)


def get_report_by_client_id(client_id: str):
    with get_connection() as connection:
        result = connection.execute(
            "SELECT reference FROM reports WHERE client_id = ?",
            (client_id,)
        ).fetchone()

    if result is None:
        return None

    return get_report_by_reference(result["reference"])


def save_report_record(
    report: ReportCreate,
    client_id: str | None,
    photo_filename: str | None = None
):
    # Idempotency check: retries return the original report.
    if client_id:
        existing = get_report_by_client_id(client_id)
        if existing is not None:
            return existing, False

    reference = "FL-" + uuid.uuid4().hex[:8].upper()
    created_at = datetime.now(timezone.utc).isoformat()

    try:
        with get_connection() as connection:
            connection.execute("""
                INSERT INTO reports (
                    reference, reporter_type, reporter_name, phone,
                    district, location_name, latitude, longitude,
                    location_method, severity, description,
                    verification_status, ai_classification, created_at,
                    client_id, photo_path
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                reference,
                report.reporter_type,
                report.reporter_name,
                report.phone,
                report.district,
                report.location_name,
                report.latitude,
                report.longitude,
                report.location_method,
                report.severity,
                report.description,
                "UNVERIFIED",
                "PENDING",
                created_at,
                client_id,
                photo_filename
            ))

    except sqlite3.IntegrityError:
        # A concurrent retry may have inserted the same client_id.
        if client_id:
            existing = get_report_by_client_id(client_id)
            if existing is not None:
                return existing, False
        raise

    return get_report_by_reference(reference), True


def validate_image(data: bytes, content_type: str | None):
    if not data:
        raise HTTPException(status_code=400, detail="The photo is empty.")

    if len(data) > MAX_PHOTO_SIZE:
        raise HTTPException(
            status_code=413,
            detail="Photo is too large. Maximum size is 5 MB."
        )

    # Validate file signature rather than trusting the supplied MIME type.
    if data.startswith(b"\xff\xd8\xff"):
        extension = ".jpg"
        detected_type = "image/jpeg"
    elif data.startswith(b"\x89PNG\r\n\x1a\n"):
        extension = ".png"
        detected_type = "image/png"
    elif (
        len(data) >= 12
        and data[:4] == b"RIFF"
        and data[8:12] == b"WEBP"
    ):
        extension = ".webp"
        detected_type = "image/webp"
    else:
        raise HTTPException(
            status_code=415,
            detail="Unsupported image. Upload a JPEG, PNG, or WebP photo."
        )

    if content_type and content_type not in (
        detected_type, "application/octet-stream"
    ):
        raise HTTPException(
            status_code=415,
            detail="The photo content type does not match the image."
        )

    return extension


# --------------------------------------------------
# ROBOFLOW HOSTED IMAGE REVIEW
# --------------------------------------------------

def analyse_photo_with_roboflow(image_bytes: bytes) -> dict:
    """Run the saved HYDROSENTRY Roboflow Workflow using hosted inference."""
    api_key = os.environ.get("ROBOFLOW_API_KEY", "").strip()
    api_url = os.environ.get("ROBOFLOW_API_URL", "https://serverless.roboflow.com").strip().rstrip("/")
    workspace = os.environ.get("ROBOFLOW_WORKSPACE", "").strip()
    workflow_id = os.environ.get("ROBOFLOW_WORKFLOW_ID", "").strip()
    if not all((api_key, workspace, workflow_id)):
        raise RuntimeError("Roboflow is not fully configured. Check the API key, workspace and workflow ID environment variables.")

    endpoint = f"{api_url}/{urllib.parse.quote(workspace, safe='')}/workflows/{urllib.parse.quote(workflow_id, safe='')}"
    payload = {
        "api_key": api_key,
        "inputs": {
            "image": {
                "type": "base64",
                "value": base64.b64encode(image_bytes).decode("ascii")
            }
        }
    }
    request = urllib.request.Request(
        endpoint,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        method="POST"
    )
    try:
        with urllib.request.urlopen(request, timeout=35) as response:
            result = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read(1000).decode("utf-8", errors="replace")
        raise RuntimeError(f"Roboflow returned HTTP {exc.code}: {detail}") from exc
    except Exception as exc:
        raise RuntimeError(f"Roboflow request failed: {str(exc)[:300]}") from exc

    candidates = []
    def collect(value):
        if isinstance(value, dict):
            cls = value.get("class") or value.get("label") or value.get("class_name")
            score = value.get("confidence", value.get("probability", value.get("score")))
            if isinstance(cls, str) and isinstance(score, (int, float)):
                candidates.append((cls, float(score)))
            for child in value.values():
                collect(child)
        elif isinstance(value, list):
            for child in value:
                collect(child)
    collect(result)
    if not candidates:
        return {"status": "COMPLETED", "classification": "REVIEW_REQUIRED", "confidence": None, "result": result}
    label, score = max(candidates, key=lambda item: item[1])
    return {
        "status": "COMPLETED",
        "classification": label,
        "confidence": round(max(0.0, min(1.0, score)) * 100, 2),
        "result": result
    }


def save_ai_analysis(reference: str, image_bytes: bytes) -> dict:
    analysed_at = datetime.now(timezone.utc).isoformat()
    try:
        analysis = analyse_photo_with_roboflow(image_bytes)
        with get_connection() as connection:
            connection.execute("""
                UPDATE reports SET ai_classification=?, ai_status=?, ai_confidence=?,
                    ai_analyzed_at=?, ai_result_json=? WHERE reference=?
            """, (
                analysis["classification"], analysis["status"], analysis["confidence"],
                analysed_at, json.dumps(analysis["result"], ensure_ascii=False)[:200000], reference
            ))
        return {"status": analysis["status"], "classification": analysis["classification"], "confidence": analysis["confidence"]}
    except Exception as exc:
        with get_connection() as connection:
            connection.execute("""
                UPDATE reports SET ai_classification='REVIEW_REQUIRED', ai_status='FAILED',
                    ai_confidence=NULL, ai_analyzed_at=?, ai_result_json=? WHERE reference=?
            """, (analysed_at, json.dumps({"error": str(exc)[:500]}), reference))
        print(f"[HYDROSENTRY Roboflow] Analysis failed for {reference}: {str(exc)[:300]}")
        return {"status": "FAILED", "classification": "REVIEW_REQUIRED", "confidence": None}


# --------------------------------------------------
# APPLICATION
# --------------------------------------------------

async def intelligence_monitor_loop():
    while True:
        try:
            now = datetime.now(timezone.utc)
            with get_connection() as connection:
                settings = get_intelligence_settings(connection)
                _evaluate_intelligence(connection, settings, now)
                process_daily_digest(connection, now)
            await asyncio.to_thread(deliver_pending_notifications)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            print(f"[FloodLens notification monitor] {exc}")
        await asyncio.sleep(60)


@asynccontextmanager
async def lifespan(app: FastAPI):
    initialize_database()
    monitor_task = asyncio.create_task(intelligence_monitor_loop())
    try:
        yield
    finally:
        monitor_task.cancel()
        try:
            await monitor_task
        except asyncio.CancelledError:
            pass


app = FastAPI(
    title="FloodLens AI API",
    description="Community flood reporting and intelligence platform.",
    version="0.8.0",
    lifespan=lifespan
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:8081",
        "http://127.0.0.1:8081",
        "https://hydrosentry-web-git-fix-main-admin-roboflow-assessment-jassi15.vercel.app",
    ],
    allow_credentials=False,
    allow_methods=["GET", "POST", "PATCH", "PUT"],
    allow_headers=["Content-Type", "Authorization"],
)

# Uploaded images are served from the backend's uploads directory.
app.mount("/uploads", StaticFiles(directory=UPLOAD_DIR), name="uploads")


# --------------------------------------------------
# PUBLIC API
# --------------------------------------------------

@app.get("/")
def home():
    return {
        "project": "FloodLens AI",
        "message": "Community Flood Intelligence API",
        "status": "ONLINE",
        "version": "1.1.0"
    }


@app.get("/api/health")
def health():
    with get_connection() as connection:
        connection.execute("SELECT 1").fetchone()

    return {
        "status": "healthy",
        "database": "connected"
    }


@app.post(
    "/api/reports",
    response_model=PublicReport,
    status_code=201
)
def create_report(report: ReportCreate):
    result, _created = save_report_record(
        report,
        report.client_id
    )
    return result


@app.post(
    "/api/reports/with-photo",
    response_model=PublicReport,
    status_code=201
)
async def create_report_with_photo(
    report_data: str = Form(...),
    photo: UploadFile = File(...)
):
    try:
        report = ReportCreate.model_validate_json(report_data)
    except Exception as exc:
        raise HTTPException(
            status_code=422,
            detail="Invalid report_data JSON."
        ) from exc

    if not report.client_id:
        raise HTTPException(
            status_code=422,
            detail="client_id is required for photo submissions."
        )

    # Do not store another image if this report was already received.
    existing = get_report_by_client_id(report.client_id)
    if existing is not None:
        return existing

    data = await photo.read(MAX_PHOTO_SIZE + 1)
    extension = validate_image(data, photo.content_type)

    filename = uuid.uuid4().hex + extension
    destination = UPLOAD_DIR / filename

    try:
        destination.write_bytes(data)
        result, created = save_report_record(
            report,
            report.client_id,
            filename
        )
        if not created:
            destination.unlink(missing_ok=True)
        else:
            # Hosted inference runs after the report is safely saved. If Roboflow
            # is unavailable, report submission still succeeds for human review.
            await asyncio.to_thread(save_ai_analysis, result["reference"], data)
            result = get_report_by_reference(result["reference"])
        return result
    except Exception:
        destination.unlink(missing_ok=True)
        raise
    finally:
        await photo.close()


@app.get("/api/reports", response_model=list[PublicReport])
def list_reports(
    limit: int = Query(default=50, ge=1, le=100)
):
    with get_connection() as connection:
        results = connection.execute("""
            SELECT reference, district, location_name,
                   latitude, longitude, location_method,
                   severity, description, verification_status,
                   ai_classification, ai_status, ai_confidence, ai_analyzed_at, created_at,
                   CASE WHEN photo_path IS NOT NULL
                        THEN '/uploads/' || photo_path
                        ELSE NULL END AS photo_url
            FROM reports
            ORDER BY id DESC
            LIMIT ?
        """, (limit,)).fetchall()

    reports = []
    for row in results:
        report = dict(row)
        raw_analysis = report.pop("ai_result_json", None)
        try:
            report["ai_analysis"] = json.loads(raw_analysis) if raw_analysis else None
        except (TypeError, ValueError):
            report["ai_analysis"] = None
        report["ai_analysis_created_at"] = report.get("ai_analyzed_at")
        reports.append(report)

    return reports


@app.get(
    "/api/reports/{reference}",
    response_model=PublicReport
)
def get_report(reference: str):
    return get_report_by_reference(reference)


# --------------------------------------------------
# ADMINISTRATOR API
# --------------------------------------------------

def admin_login_bucket_key(client_ip: str) -> str:
    secret_key = os.environ["FLOODLENS_SECRET_KEY"]
    digest = hmac.new(
        secret_key.encode(),
        ("hydrosentry-admin-login:" + client_ip).encode(),
        hashlib.sha256
    ).hexdigest()
    return digest


def get_admin_login_lockout(bucket_key: str, now: float | None = None) -> int:
    current = time.time() if now is None else now
    with get_connection() as connection:
        row = connection.execute(
            "SELECT locked_until FROM admin_login_attempts WHERE bucket_key = ?",
            (bucket_key,)
        ).fetchone()
    if row is None or row["locked_until"] is None:
        return 0
    return max(0, int(row["locked_until"] - current + 0.999))


def record_admin_login_failure(bucket_key: str, now: float | None = None) -> int:
    current = time.time() if now is None else now
    with get_connection() as connection:
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute(
            "SELECT failures, window_started_at, locked_until "
            "FROM admin_login_attempts WHERE bucket_key = ?",
            (bucket_key,)
        ).fetchone()

        if row is None or current - row["window_started_at"] >= ADMIN_LOGIN_WINDOW_SECONDS:
            failures = 1
            window_started = current
            locked_until = None
        else:
            failures = row["failures"] + 1
            window_started = row["window_started_at"]
            locked_until = row["locked_until"]

        if failures >= ADMIN_LOGIN_MAX_FAILURES:
            locked_until = current + ADMIN_LOGIN_WINDOW_SECONDS

        connection.execute("""
            INSERT INTO admin_login_attempts (
                bucket_key, failures, window_started_at, locked_until
            ) VALUES (?, ?, ?, ?)
            ON CONFLICT(bucket_key) DO UPDATE SET
                failures=excluded.failures,
                window_started_at=excluded.window_started_at,
                locked_until=excluded.locked_until
        """, (bucket_key, failures, window_started, locked_until))

    return max(0, int(locked_until - current + 0.999)) if locked_until else 0


def clear_admin_login_failures(bucket_key: str) -> None:
    with get_connection() as connection:
        connection.execute(
            "DELETE FROM admin_login_attempts WHERE bucket_key = ?",
            (bucket_key,)
        )


@app.post("/api/admin/login")
def admin_login(credentials: AdminLogin, request: Request):
    configured_username = os.environ.get("FLOODLENS_ADMIN_USERNAME")
    configured_password = os.environ.get("FLOODLENS_ADMIN_PASSWORD")
    secret_key = os.environ.get("FLOODLENS_SECRET_KEY")

    if not configured_username or not configured_password or not secret_key:
        raise HTTPException(
            status_code=503,
            detail="Admin authentication is not configured."
        )

    client_ip = request.client.host if request.client else "unknown"
    bucket_key = admin_login_bucket_key(client_ip)
    retry_after = get_admin_login_lockout(bucket_key)
    if retry_after:
        raise HTTPException(
            status_code=429,
            detail="Too many failed administrator login attempts. Try again later.",
            headers={"Retry-After": str(retry_after)}
        )

    username_ok = hmac.compare_digest(credentials.username, configured_username)
    password_ok = hmac.compare_digest(credentials.password, configured_password)

    if not username_ok or not password_ok:
        retry_after = record_admin_login_failure(bucket_key)
        if retry_after:
            raise HTTPException(
                status_code=429,
                detail="Too many failed administrator login attempts. Try again later.",
                headers={"Retry-After": str(retry_after)}
            )
        raise HTTPException(
            status_code=401,
            detail="Incorrect administrator username or password."
        )

    clear_admin_login_failures(bucket_key)
    return {
        "access_token": create_admin_token(configured_username),
        "token_type": "bearer",
        "expires_in": TOKEN_LIFETIME
    }


@app.get(
    "/api/admin/reports",
    response_model=list[AdminReport]
)
def admin_list_reports(
    admin: str = Depends(require_admin),
    status: str | None = Query(
        default=None,
        pattern="^(UNVERIFIED|VERIFIED|REJECTED)$"
    ),
    limit: int = Query(default=100, ge=1, le=500)
):
    with get_connection() as connection:
        base_query = """
            SELECT reference, reporter_type, reporter_name, phone,
                   district, location_name, latitude, longitude,
                   location_method, severity, description,
                   verification_status, ai_classification, ai_status, ai_confidence, ai_analyzed_at,
                   created_at, review_notes, reviewed_by, reviewed_at, ai_result_json,
                   CASE WHEN photo_path IS NOT NULL
                        THEN '/uploads/' || photo_path
                        ELSE NULL END AS photo_url
            FROM reports
        """

        if status:
            results = connection.execute(
                base_query + """
                    WHERE verification_status = ?
                    ORDER BY id DESC
                    LIMIT ?
                """,
                (status, limit)
            ).fetchall()
        else:
            results = connection.execute(
                base_query + """
                    ORDER BY id DESC
                    LIMIT ?
                """,
                (limit,)
            ).fetchall()

    return [dict(row) for row in results]


@app.patch("/api/admin/reports/{reference}/verification")
def update_verification(
    reference: str,
    update: VerificationUpdate,
    admin: str = Depends(require_admin)
):
    reviewed_at = datetime.now(timezone.utc).isoformat()

    with get_connection() as connection:
        report = connection.execute("""
            SELECT verification_status
            FROM reports
            WHERE reference = ?
        """, (reference,)).fetchone()

        if report is None:
            raise HTTPException(
                status_code=404,
                detail="Report not found"
            )

        previous_status = report["verification_status"]

        connection.execute("""
            UPDATE reports
            SET verification_status = ?,
                review_notes = ?,
                reviewed_by = ?,
                reviewed_at = ?
            WHERE reference = ?
        """, (
            update.status,
            update.notes,
            admin,
            reviewed_at,
            reference
        ))

        connection.execute("""
            INSERT INTO admin_audit (
                reference, admin_username, action,
                previous_status, new_status, notes, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (
            reference,
            admin,
            "VERIFICATION_UPDATE",
            previous_status,
            update.status,
            update.notes,
            reviewed_at
        ))

    return {
        "message": "Report review status updated.",
        "reference": reference,
        "previous_status": previous_status,
        "verification_status": update.status,
        "reviewed_by": admin,
        "reviewed_at": reviewed_at
    }


@app.get("/api/admin/audit")
def admin_audit_log(
    admin: str = Depends(require_admin),
    limit: int = Query(default=100, ge=1, le=500)
):
    with get_connection() as connection:
        results = connection.execute("""
            SELECT reference, admin_username, action,
                   previous_status, new_status, notes, created_at
            FROM admin_audit
            ORDER BY id DESC
            LIMIT ?
        """, (limit,)).fetchall()

    reports = []
    for row in results:
        report = dict(row)
        raw_analysis = report.pop("ai_result_json", None)
        try:
            report["ai_analysis"] = json.loads(raw_analysis) if raw_analysis else None
        except (TypeError, ValueError):
            report["ai_analysis"] = None
        report["ai_analysis_created_at"] = report.get("ai_analyzed_at")
        reports.append(report)

    return reports

# --------------------------------------------------
# FLOOD INTELLIGENCE / REPORT-BASED ALERTS
# --------------------------------------------------

def get_intelligence_settings(connection):
    row = connection.execute("""
        SELECT window_hours, severe_threshold, total_threshold,
               cooldown_minutes, updated_at, updated_by
        FROM intelligence_settings WHERE id = 1
    """).fetchone()
    return dict(row) if row else {
        "window_hours": 24,
        "severe_threshold": 3,
        "total_threshold": 8,
        "cooldown_minutes": 180,
        "updated_at": None,
        "updated_by": "system",
    }


def _parse_report_time(value):
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)
    except (ValueError, AttributeError):
        return None



def email_configuration():
    host = os.environ.get("FLOODLENS_SMTP_HOST", "").strip()
    port = int(os.environ.get("FLOODLENS_SMTP_PORT", "587"))
    username = os.environ.get("FLOODLENS_SMTP_USERNAME", "").strip()
    password = os.environ.get("FLOODLENS_SMTP_PASSWORD", "")
    sender = os.environ.get("FLOODLENS_EMAIL_FROM", "").strip()
    recipient = os.environ.get("FLOODLENS_ALERT_EMAIL_TO", "").strip()
    security = os.environ.get("FLOODLENS_SMTP_SECURITY", "starttls").strip().lower()
    configured = bool(
        host and sender and recipient
        and security in ("starttls", "ssl", "none")
        and (not username or bool(password))
    )
    if security == "ssl" and port != 465:
        configured = False
    if security == "starttls" and port == 465:
        configured = False
    return {
        "host": host, "port": port, "username": username,
        "password": password, "sender": sender, "recipient": recipient,
        "security": security, "configured": configured,
    }


def send_email_message(subject: str, body: str, recipient: str | None = None,
                       priority: str = "NORMAL"):
    config = email_configuration()
    if not config["configured"]:
        raise RuntimeError(
            "Email is not configured. Set SMTP host, sender, recipient and security mode."
        )
    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = config["sender"]
    message["To"] = recipient or config["recipient"]
    if priority == "HIGH":
        message["Importance"] = "high"
        message["X-Priority"] = "1"
    message.set_content(body)
    context = ssl.create_default_context()
    if config["security"] == "ssl":
        with smtplib.SMTP_SSL(config["host"], config["port"], timeout=20, context=context) as smtp:
            if config["username"]:
                smtp.login(config["username"], config["password"])
            smtp.send_message(message)
    else:
        with smtplib.SMTP(config["host"], config["port"], timeout=20) as smtp:
            smtp.ehlo()
            if config["security"] == "starttls":
                smtp.starttls(context=context)
                smtp.ehlo()
            if config["username"]:
                smtp.login(config["username"], config["password"])
            smtp.send_message(message)


def _retry_delay_minutes(attempt_number: int) -> int:
    """Bounded retry schedule after failed delivery attempts."""
    return {1: 1, 2: 5, 3: 15, 4: 60}.get(attempt_number, 0)


def deliver_pending_notifications(limit: int = 20, force: bool = False):
    email_config = email_configuration()
    now = datetime.now(timezone.utc)
    now_text = now.isoformat()
    with get_connection() as connection:
        if force:
            pending = connection.execute("""
                SELECT id, notification_type, recipient, subject, body,
                       attempts, priority
                FROM notification_outbox
                WHERE status IN ('PENDING', 'FAILED') AND attempts < 5
                  AND notification_type IN ('EMAIL', 'TEST', 'DIGEST', 'ESCALATION', 'RESOLUTION')
                ORDER BY CASE priority WHEN 'HIGH' THEN 0 ELSE 1 END, id
                LIMIT ?
            """, (limit,)).fetchall()
        else:
            pending = connection.execute("""
                SELECT id, notification_type, recipient, subject, body,
                       attempts, priority
                FROM notification_outbox
                WHERE status IN ('PENDING', 'FAILED') AND attempts < 5
                  AND notification_type IN ('EMAIL', 'TEST', 'DIGEST', 'ESCALATION', 'RESOLUTION')
                  AND (next_attempt_at IS NULL OR next_attempt_at <= ?)
                ORDER BY CASE priority WHEN 'HIGH' THEN 0 ELSE 1 END, id
                LIMIT ?
            """, (now_text, limit)).fetchall()

    sent = failed = processed = skipped = 0
    for item in pending:
        kind = item["notification_type"]
        # Email-only release: legacy SMS rows remain in history but are never dispatched.
        if kind not in ("EMAIL", "TEST", "DIGEST", "ESCALATION", "RESOLUTION"):
            skipped += 1
            continue
        if not email_config["configured"]:
            skipped += 1
            continue
        with get_connection() as connection:
            claimed = connection.execute("""
                UPDATE notification_outbox
                SET status='SENDING', last_attempt_at=?
                WHERE id=? AND status IN ('PENDING','FAILED')
            """, (now_text, item["id"])).rowcount
        if not claimed:
            continue
        processed += 1
        try:
            send_email_message(
                item["subject"], item["body"], item["recipient"], item["priority"]
            )
            with get_connection() as connection:
                connection.execute("""
                    UPDATE notification_outbox
                    SET status='SENT', attempts=attempts+1, last_error=NULL,
                        next_attempt_at=NULL, sent_at=?,
                        provider_message_id=NULL, provider_status=NULL
                    WHERE id=? AND status='SENDING'
                """, (datetime.now(timezone.utc).isoformat(), item["id"]))
            sent += 1
        except Exception as exc:
            next_attempt = item["attempts"] + 1
            delay = _retry_delay_minutes(next_attempt)
            next_attempt_at = (
                (datetime.now(timezone.utc) + timedelta(minutes=delay)).isoformat()
                if delay and next_attempt < 5 else None
            )
            with get_connection() as connection:
                connection.execute("""
                    UPDATE notification_outbox
                    SET status='FAILED', attempts=attempts+1, last_error=?,
                        next_attempt_at=?
                    WHERE id=? AND status='SENDING'
                """, (str(exc)[:500], next_attempt_at, item["id"]))
            failed += 1
    return {
        "processed": processed, "sent": sent, "failed": failed,
        "skipped": skipped,
    }


def queue_alert_email(connection, alert_id: int, district: str, level: str,
                      title: str, message: str, report_count: int,
                      severe_count: int, window_hours: int, created_at: str):
    config = email_configuration()
    if not config["recipient"]:
        return False

    # Claim this alert/type pair first. The primary key makes repeated calls
    # idempotent, including concurrent monitor/API evaluations.
    claimed = connection.execute("""
        INSERT OR IGNORE INTO notification_deduplication (
            alert_id, notification_type, created_at
        ) VALUES (?, 'EMAIL', ?)
    """, (alert_id, created_at)).rowcount
    if not claimed:
        return False

    high_priority = level == "CRITICAL"
    subject = f"FloodLens AI {level}: {district} report activity"
    body = (
        "FLOODLENS AI — COMMUNITY REPORT NOTIFICATION\n"
        "=============================================\n\n"
        f"Alert: {title}\n"
        f"District: {district}\n"
        f"Level: {level}\n"
        f"Reports in monitoring window: {report_count}\n"
        f"Severe reports: {severe_count}\n"
        f"Monitoring window: {window_hours} hours\n"
        f"Detected at (UTC): {created_at}\n\n"
        f"{message}\n\n"
        "IMPORTANT SCOPE NOTICE\n"
        "This is an automated indicator based on community-submitted reports. "
        "It is not an official government warning, measured water level, "
        "hydrological forecast, or confirmation of flooding. Review the "
        "FloodLens AI administrator dashboard and follow official local guidance."
    )
    connection.execute("""
        INSERT INTO notification_outbox (
            alert_id, notification_type, recipient, subject, body,
            status, created_at, priority
        ) VALUES (?, 'EMAIL', ?, ?, ?, 'PENDING', ?, ?)
    """, (
        alert_id, config["recipient"], subject, body, created_at,
        "HIGH" if high_priority else "NORMAL"
    ))
    return True


def _queue_event_email(connection, notification_type: str, district: str, level: str,
                        report_count: int, severe_count: int, window_hours: int,
                        created_at: str, previous_level: str | None = None):
    config = email_configuration()
    if not config["recipient"]:
        return False
    cursor = connection.execute("""
        INSERT INTO intelligence_alerts (
            district, alert_type, level, title, message, report_count,
            severe_count, window_hours, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        district, notification_type, level,
        f"{district} district {notification_type.lower()}",
        f"{district} district report-based level changed from {previous_level or 'UNKNOWN'} to {level}.",
        report_count, severe_count, window_hours, created_at
    ))
    alert_id = cursor.lastrowid
    claimed = connection.execute("""
        INSERT OR IGNORE INTO notification_deduplication (alert_id, notification_type, created_at)
        VALUES (?, ?, ?)
    """, (alert_id, notification_type, created_at)).rowcount
    if not claimed:
        return False
    if notification_type == "ESCALATION":
        subject = f"FloodLens AI ESCALATION: {district} is now CRITICAL"
        priority = "HIGH"
    else:
        subject = f"FloodLens AI RESOLVED: {district} returned to NORMAL"
        priority = "NORMAL"
    body = (
        "FLOODLENS AI — DISTRICT STATUS CHANGE\n"
        "=====================================\n\n"
        f"District: {district}\nPrevious report-based level: {previous_level}\nCurrent report-based level: {level}\n"
        f"Reports in monitoring window: {report_count}\nSevere reports: {severe_count}\n"
        f"Monitoring window: {window_hours} hours\nDetected at (UTC): {created_at}\n\n"
        "This message reports a change in community-submitted report activity. It is not an official government warning, measured water level, hydrological forecast, or confirmation of flooding. Review the administrator dashboard and follow official local guidance."
    )
    connection.execute("""
        INSERT INTO notification_outbox (
            alert_id, notification_type, recipient, subject, body,
            status, created_at, priority
        ) VALUES (?, ?, ?, ?, ?, 'PENDING', ?, ?)
    """, (alert_id, notification_type, config["recipient"], subject, body, created_at, priority))
    return True


def process_daily_digest(connection, now):
    prefs = connection.execute("""
        SELECT daily_digest_enabled, daily_digest_hour FROM notification_preferences WHERE id=1
    """).fetchone()
    if not prefs or not prefs["daily_digest_enabled"]:
        return False
    local_now = now.astimezone(ZoneInfo("Asia/Colombo"))
    if local_now.hour < prefs["daily_digest_hour"]:
        return False
    local_date = local_now.date().isoformat()
    already_sent = connection.execute(
        "SELECT 1 FROM daily_digest_log WHERE local_date=?", (local_date,)
    ).fetchone()
    if already_sent:
        return False
    config = email_configuration()
    if not config["recipient"]:
        return False
    since = (now - timedelta(hours=24)).isoformat()
    rows = connection.execute("""
        SELECT district, COUNT(*) AS total,
               SUM(CASE WHEN lower(severity)='severe' THEN 1 ELSE 0 END) AS severe,
               SUM(CASE WHEN lower(severity)='moderate' THEN 1 ELSE 0 END) AS moderate,
               SUM(CASE WHEN lower(severity)='low' THEN 1 ELSE 0 END) AS low
        FROM reports WHERE verification_status!='REJECTED' AND created_at>=?
        GROUP BY district ORDER BY total DESC, district ASC
    """, (since,)).fetchall()
    total = sum(int(row["total"] or 0) for row in rows)
    severe = sum(int(row["severe"] or 0) for row in rows)
    lines = [
        "FLOODLENS AI — DAILY COMMUNITY INCIDENT DIGEST",
        "===============================================", "",
        f"Date (Sri Lanka): {local_date}", "Reporting window: previous 24 hours",
        f"Total non-rejected reports: {total}", f"Severe: {severe}", "",
        "DISTRICT BREAKDOWN"
    ]
    if rows:
        for row in rows:
            lines.append(
                f"{row['district']}: {row['total']} total | {row['severe'] or 0} severe | "
                f"{row['moderate'] or 0} moderate | {row['low'] or 0} low"
            )
    else:
        lines.append("No non-rejected reports were recorded in the previous 24 hours.")
    lines += ["", "This digest summarizes community submissions; it is not an official warning or hydrological forecast."]
    created_at = now.isoformat()
    subject = f"FloodLens AI daily digest — {local_date}"
    cur = connection.execute("""
        INSERT INTO notification_outbox (
            alert_id, notification_type, recipient, subject, body,
            status, created_at, priority
        ) VALUES (NULL, 'DIGEST', ?, ?, ?, 'PENDING', ?, 'NORMAL')
    """, (config["recipient"], subject, "\n".join(lines), created_at))
    connection.execute("INSERT INTO daily_digest_log (local_date, created_at, notification_id) VALUES (?, ?, ?)",
                       (local_date, created_at, cur.lastrowid))
    return True


def _evaluate_intelligence(connection, settings, now):
    window = timedelta(hours=settings["window_hours"])
    current_start = now - window
    previous_start = now - (window * 2)
    rows = connection.execute("""
        SELECT district, severity, verification_status, created_at
        FROM reports
        WHERE verification_status != 'REJECTED'
        ORDER BY id DESC
    """).fetchall()

    current = {}
    previous = {}
    for row in rows:
        timestamp = _parse_report_time(row["created_at"])
        if timestamp is None or timestamp < previous_start or timestamp > now:
            continue
        district = (row["district"] or "Not specified").strip() or "Not specified"
        target = current if timestamp >= current_start else previous
        item = target.setdefault(district, {
            "total": 0, "severe": 0, "moderate": 0, "low": 0,
            "unverified": 0, "verified": 0,
        })
        item["total"] += 1
        severity = (row["severity"] or "").lower()
        if severity == "severe": item["severe"] += 1
        elif severity == "moderate": item["moderate"] += 1
        elif severity == "low": item["low"] += 1
        if row["verification_status"] == "UNVERIFIED": item["unverified"] += 1
        elif row["verification_status"] == "VERIFIED": item["verified"] += 1

    districts = []
    stored_states = {row["district"]: dict(row) for row in connection.execute(
        "SELECT district, level, report_count, severe_count FROM district_intelligence_state"
    ).fetchall()}
    for district in sorted(set(current) | set(previous) | set(stored_states)):
        now_counts = current.get(district, {"total": 0, "severe": 0, "moderate": 0, "low": 0, "unverified": 0, "verified": 0})
        prior = previous.get(district, {"total": 0, "severe": 0, "moderate": 0, "low": 0, "unverified": 0, "verified": 0})
        if now_counts["severe"] >= settings["severe_threshold"]:
            level = "CRITICAL"
        elif now_counts["total"] >= settings["total_threshold"]:
            level = "ELEVATED"
        elif now_counts["severe"] >= 1 or now_counts["total"] >= max(2, settings["total_threshold"] // 2):
            level = "WATCH"
        else:
            level = "NORMAL"
        previous_state = stored_states.get(district)
        previous_level = previous_state["level"] if previous_state else None
        if previous_state and previous_level != level:
            if previous_level == "ELEVATED" and level == "CRITICAL":
                _queue_event_email(connection, "ESCALATION", district, level,
                                   now_counts["total"], now_counts["severe"],
                                   settings["window_hours"], now.isoformat(), previous_level)
            elif previous_level in ("CRITICAL", "ELEVATED", "WATCH") and level == "NORMAL":
                _queue_event_email(connection, "RESOLUTION", district, level,
                                   now_counts["total"], now_counts["severe"],
                                   settings["window_hours"], now.isoformat(), previous_level)
        connection.execute("""
            INSERT INTO district_intelligence_state (district, level, report_count, severe_count, updated_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(district) DO UPDATE SET level=excluded.level,
                report_count=excluded.report_count, severe_count=excluded.severe_count,
                updated_at=excluded.updated_at
        """, (district, level, now_counts["total"], now_counts["severe"], now.isoformat()))
        change = now_counts["total"] - prior["total"]
        districts.append({
            "district": district,
            **now_counts,
            "previous_total": prior["total"],
            "change": change,
            "level": level,
        })

        triggers = []
        if now_counts["severe"] >= settings["severe_threshold"]:
            # CRITICAL supersedes ELEVATED for the same district evaluation.
            # This avoids sending two emails for one high-severity surge.
            triggers.append((
                "SEVERE_REPORT_SURGE", "CRITICAL",
                "Severe report concentration detected",
                f"{district} has {now_counts['severe']} severe community reports in the last {settings['window_hours']} hours (threshold: {settings['severe_threshold']})."
            ))
        elif now_counts["total"] >= settings["total_threshold"]:
            triggers.append((
                "REPORT_ACTIVITY_SURGE", "ELEVATED",
                "High report activity detected",
                f"{district} has {now_counts['total']} non-rejected community reports in the last {settings['window_hours']} hours (threshold: {settings['total_threshold']})."
            ))

        for alert_type, alert_level, title, message in triggers:
            recent = connection.execute("""
                SELECT id FROM intelligence_alerts
                WHERE district = ? AND alert_type = ? AND created_at >= ?
                ORDER BY id DESC LIMIT 1
            """, (district, alert_type, (now - timedelta(minutes=settings["cooldown_minutes"])).isoformat())).fetchone()
            if recent is None:
                cursor = connection.execute("""
                    INSERT INTO intelligence_alerts (
                        district, alert_type, level, title, message,
                        report_count, severe_count, window_hours, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    district, alert_type, alert_level, title, message,
                    now_counts["total"], now_counts["severe"],
                    settings["window_hours"], now.isoformat()
                ))
                # When this is an ELEVATED -> CRITICAL transition, the dedicated
                # escalation email below replaces the generic threshold email.
                is_escalation_transition = (
                    alert_level == "CRITICAL" and previous_level == "ELEVATED"
                )
                if not is_escalation_transition:
                    queue_alert_email(
                        connection, cursor.lastrowid, district, alert_level,
                        title, message, now_counts["total"], now_counts["severe"],
                        settings["window_hours"], now.isoformat()
                    )

    districts.sort(key=lambda item: ({"CRITICAL": 0, "ELEVATED": 1, "WATCH": 2, "NORMAL": 3}[item["level"]], -item["total"]))
    totals = {
        "districts_monitored": len(districts),
        "reports_in_window": sum(item["total"] for item in districts),
        "severe_reports": sum(item["severe"] for item in districts),
        "elevated_districts": sum(item["level"] in ("CRITICAL", "ELEVATED") for item in districts),
        "watch_districts": sum(item["level"] == "WATCH" for item in districts),
    }
    return totals, districts


@app.get("/api/admin/intelligence")
def admin_get_intelligence(
    admin: str = Depends(require_admin),
    window_hours: int | None = Query(default=None, ge=1, le=168),
):
    now = datetime.now(timezone.utc)
    with get_connection() as connection:
        settings = get_intelligence_settings(connection)
        if window_hours is not None:
            settings["window_hours"] = window_hours
        totals, districts = _evaluate_intelligence(connection, settings, now)
        alerts = connection.execute("""
            SELECT id, district, alert_type, level, title, message,
                   report_count, severe_count, window_hours, created_at,
                   status, acknowledged_by, acknowledged_at
            FROM intelligence_alerts
            ORDER BY id DESC LIMIT 100
        """).fetchall()
        open_count = connection.execute("""
            SELECT COUNT(*) FROM intelligence_alerts WHERE status = 'OPEN'
        """).fetchone()[0]
    deliver_pending_notifications()
    return {
        "generated_at": now.isoformat(),
        "window_hours": settings["window_hours"],
        "settings": settings,
        "totals": totals,
        "districts": districts,
        "alerts": [dict(row) for row in alerts],
        "open_alert_count": open_count,
        "data_note": "Indicators are calculated from non-rejected community submissions. They are not official warnings, measured water levels, hydrological forecasts, or proof of flooding.",
    }


@app.put("/api/admin/intelligence/settings")
def admin_update_intelligence_settings(
    update: IntelligenceSettingsUpdate,
    admin: str = Depends(require_admin),
):
    updated_at = datetime.now(timezone.utc).isoformat()
    with get_connection() as connection:
        previous = get_intelligence_settings(connection)
        connection.execute("""
            UPDATE intelligence_settings
            SET window_hours = ?, severe_threshold = ?, total_threshold = ?,
                cooldown_minutes = ?, updated_at = ?, updated_by = ?
            WHERE id = 1
        """, (
            update.window_hours, update.severe_threshold,
            update.total_threshold, update.cooldown_minutes,
            updated_at, admin
        ))
        connection.execute("""
            INSERT INTO admin_audit (
                reference, admin_username, action, previous_status,
                new_status, notes, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (
            "INTELLIGENCE_SETTINGS", admin, "INTELLIGENCE_THRESHOLDS_UPDATED",
            "PREVIOUS", "UPDATED",
            json.dumps({"previous": previous, "new": update.model_dump()}, sort_keys=True),
            updated_at
        ))
        settings = get_intelligence_settings(connection)
    return {"message": "Intelligence thresholds saved.", "settings": settings}



@app.get("/api/admin/notifications/preferences")
def admin_get_notification_preferences(admin: str = Depends(require_admin)):
    with get_connection() as connection:
        row = connection.execute("SELECT daily_digest_enabled, daily_digest_hour, updated_at, updated_by FROM notification_preferences WHERE id=1").fetchone()
    return dict(row) if row else {"daily_digest_enabled": False, "daily_digest_hour": 18, "updated_at": None, "updated_by": "system"}


@app.put("/api/admin/notifications/preferences")
def admin_update_notification_preferences(update: NotificationPreferencesUpdate, admin: str = Depends(require_admin)):
    updated_at = datetime.now(timezone.utc).isoformat()
    with get_connection() as connection:
        previous = dict(connection.execute("SELECT daily_digest_enabled, daily_digest_hour FROM notification_preferences WHERE id=1").fetchone())
        connection.execute("UPDATE notification_preferences SET daily_digest_enabled=?, daily_digest_hour=?, updated_at=?, updated_by=? WHERE id=1",
                           (1 if update.daily_digest_enabled else 0, update.daily_digest_hour, updated_at, admin))
        connection.execute("""INSERT INTO admin_audit (reference, admin_username, action, previous_status, new_status, notes, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)""",
            ("NOTIFICATION_PREFERENCES", admin, "DAILY_DIGEST_SETTINGS_UPDATED", "PREVIOUS", "UPDATED",
             json.dumps({"previous": previous, "new": update.model_dump()}, sort_keys=True), updated_at))
        row = connection.execute("SELECT daily_digest_enabled, daily_digest_hour, updated_at, updated_by FROM notification_preferences WHERE id=1").fetchone()
    return {"message": "Email digest preferences saved.", "preferences": dict(row)}


@app.get("/api/admin/notifications")
def admin_get_notifications(admin: str = Depends(require_admin)):
    email = email_configuration()
    with get_connection() as connection:
        rows = connection.execute("""
            SELECT id, alert_id, notification_type, recipient, subject,
                   status, attempts, last_error, created_at, sent_at,
                   priority, next_attempt_at, last_attempt_at,
                   provider_message_id, provider_status
            FROM notification_outbox WHERE notification_type IN ('EMAIL', 'TEST', 'DIGEST', 'ESCALATION', 'RESOLUTION') ORDER BY id DESC LIMIT 150
        """).fetchall()
        counts = {
            row["status"]: row["count"]
            for row in connection.execute("""
                SELECT status, COUNT(*) AS count
                FROM notification_outbox WHERE notification_type IN ('EMAIL', 'TEST', 'DIGEST', 'ESCALATION', 'RESOLUTION') GROUP BY status
            """).fetchall()
        }
    return {
        "configured": email["configured"],
        "recipient": email["recipient"] if email["configured"] else None,
        "smtp_host": email["host"] if email["configured"] else None,
        "security": email["security"] if email["configured"] else None,
        "counts": counts,
        "notifications": [dict(row) for row in rows],
    }


@app.post("/api/admin/notifications/test")
def admin_test_notification(admin: str = Depends(require_admin)):
    config = email_configuration()
    if not config["configured"]:
        raise HTTPException(
            status_code=503,
            detail="Email is not configured. Set SMTP environment variables and restart the backend."
        )
    created_at = datetime.now(timezone.utc).isoformat()
    subject = "FloodLens AI — email delivery test"
    body = (
        "This is a test message from FloodLens AI administrator notifications.\n\n"
        "Email delivery is configured. This test does not represent a flood alert."
    )
    with get_connection() as connection:
        cursor = connection.execute("""
            INSERT INTO notification_outbox (
                alert_id, notification_type, recipient, subject, body,
                status, attempts, created_at
            ) VALUES (NULL, 'TEST', ?, ?, ?, 'SENDING', 0, ?)
        """, (config["recipient"], subject, body, created_at))
        notification_id = cursor.lastrowid
    try:
        send_email_message(subject, body)
        with get_connection() as connection:
            connection.execute("""
                UPDATE notification_outbox
                SET status='SENT', attempts=1, sent_at=?
                WHERE id=?
            """, (datetime.now(timezone.utc).isoformat(), notification_id))
    except Exception as exc:
        with get_connection() as connection:
            connection.execute("""
                UPDATE notification_outbox
                SET status='FAILED', attempts=1, last_error=?
                WHERE id=?
            """, (str(exc)[:500], notification_id))
        raise HTTPException(status_code=502, detail=f"Email test failed: {str(exc)[:300]}")
    return {"message": "Test email sent successfully.", "recipient": config["recipient"]}


@app.post("/api/admin/notifications/retry")
def admin_retry_notifications(admin: str = Depends(require_admin)):
    delivery = deliver_pending_notifications(force=True)
    with get_connection() as connection:
        counts = {
            row["status"]: row["count"]
            for row in connection.execute("""
                SELECT status, COUNT(*) AS count
                FROM notification_outbox WHERE notification_type IN ('EMAIL', 'TEST', 'DIGEST', 'ESCALATION', 'RESOLUTION') GROUP BY status
            """).fetchall()
        }
    return {
        "message": "Eligible pending / failed email notifications processed.",
        "delivery": delivery,
        "counts": counts,
    }


@app.patch("/api/admin/alerts/{alert_id}/acknowledge")
def admin_acknowledge_intelligence_alert(
    alert_id: int,
    admin: str = Depends(require_admin),
):
    acknowledged_at = datetime.now(timezone.utc).isoformat()
    with get_connection() as connection:
        alert = connection.execute(
            "SELECT id, status FROM intelligence_alerts WHERE id = ?",
            (alert_id,)
        ).fetchone()
        if alert is None:
            raise HTTPException(status_code=404, detail="Alert not found.")
        if alert["status"] != "ACKNOWLEDGED":
            connection.execute("""
                UPDATE intelligence_alerts
                SET status = 'ACKNOWLEDGED', acknowledged_by = ?, acknowledged_at = ?
                WHERE id = ?
            """, (admin, acknowledged_at, alert_id))
            connection.execute("""
                INSERT INTO admin_audit (
                    reference, admin_username, action, previous_status,
                    new_status, notes, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """, (
                f"INTELLIGENCE-ALERT-{alert_id}", admin,
                "INTELLIGENCE_ALERT_ACKNOWLEDGED", "OPEN", "ACKNOWLEDGED",
                "Administrator acknowledged a report-based intelligence alert.",
                acknowledged_at
            ))
    return {"message": "Alert acknowledged.", "id": alert_id, "status": "ACKNOWLEDGED"}

