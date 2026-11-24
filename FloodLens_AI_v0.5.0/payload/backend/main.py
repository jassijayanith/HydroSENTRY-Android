from contextlib import asynccontextmanager, contextmanager
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Optional
import base64
import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import time
import uuid

from fastapi import (
    FastAPI, HTTPException, Query, Depends, UploadFile, File, Form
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


class AdminReport(PublicReport):
    reporter_type: str
    reporter_name: str | None
    phone: str | None
    review_notes: str | None
    reviewed_by: str | None
    reviewed_at: str | None


class AdminLogin(BaseModel):
    username: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=1, max_length=200)


class VerificationUpdate(BaseModel):
    status: str = Field(pattern="^(VERIFIED|REJECTED|UNVERIFIED)$")
    notes: str | None = Field(default=None, max_length=1000)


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

        configured_username = os.environ.get(
            "FLOODLENS_ADMIN_USERNAME", "admin"
        )

        if not hmac.compare_digest(username, configured_username):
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
                   ai_classification, created_at,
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
# APPLICATION
# --------------------------------------------------

@asynccontextmanager
async def lifespan(app: FastAPI):
    initialize_database()
    yield


app = FastAPI(
    title="FloodLens AI API",
    description="Community flood reporting and intelligence platform.",
    version="0.5.0",
    lifespan=lifespan
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:8081",
        "http://127.0.0.1:8081",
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
        "version": "0.5.0"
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
                   ai_classification, created_at,
                   CASE WHEN photo_path IS NOT NULL
                        THEN '/uploads/' || photo_path
                        ELSE NULL END AS photo_url
            FROM reports
            ORDER BY id DESC
            LIMIT ?
        """, (limit,)).fetchall()

    return [dict(row) for row in results]


@app.get(
    "/api/reports/{reference}",
    response_model=PublicReport
)
def get_report(reference: str):
    return get_report_by_reference(reference)


# --------------------------------------------------
# ADMINISTRATOR API
# --------------------------------------------------

@app.post("/api/admin/login")
def admin_login(credentials: AdminLogin):
    configured_username = os.environ.get(
        "FLOODLENS_ADMIN_USERNAME", "admin"
    )
    configured_password = os.environ.get(
        "FLOODLENS_ADMIN_PASSWORD"
    )

    if not configured_password or not os.environ.get(
        "FLOODLENS_SECRET_KEY"
    ):
        raise HTTPException(
            status_code=503,
            detail="Admin authentication is not configured."
        )

    username_ok = hmac.compare_digest(
        credentials.username,
        configured_username
    )
    password_ok = hmac.compare_digest(
        credentials.password,
        configured_password
    )

    if not username_ok or not password_ok:
        raise HTTPException(
            status_code=401,
            detail="Incorrect administrator username or password."
        )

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
                   verification_status, ai_classification,
                   created_at, review_notes, reviewed_by, reviewed_at,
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

    return [dict(row) for row in results]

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
    for district in sorted(set(current) | set(previous)):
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
            triggers.append((
                "SEVERE_REPORT_SURGE", "CRITICAL",
                "Severe report concentration detected",
                f"{district} has {now_counts['severe']} severe community reports in the last {settings['window_hours']} hours (threshold: {settings['severe_threshold']})."
            ))
        if now_counts["total"] >= settings["total_threshold"]:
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
                connection.execute("""
                    INSERT INTO intelligence_alerts (
                        district, alert_type, level, title, message,
                        report_count, severe_count, window_hours, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    district, alert_type, alert_level, title, message,
                    now_counts["total"], now_counts["severe"],
                    settings["window_hours"], now.isoformat()
                ))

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

