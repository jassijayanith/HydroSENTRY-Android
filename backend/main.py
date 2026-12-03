from contextlib import asynccontextmanager, contextmanager
from datetime import datetime, timezone, timedelta
from zoneinfo import ZoneInfo
from pathlib import Path
from typing import Optional
import asyncio
import base64
import hashlib
import html as html_lib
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
from html.parser import HTMLParser

from fastapi import (
    FastAPI, HTTPException, Query, Depends, UploadFile, File, Form, Request, BackgroundTasks
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi.responses import FileResponse, RedirectResponse
from pydantic import BaseModel, Field, model_validator


BASE_DIR = Path(__file__).resolve().parent
DATABASE = BASE_DIR / "floodlens.db"
UPLOAD_DIR = Path("/tmp/hydrosentry_uploads") if os.environ.get("VERCEL") == "1" else BASE_DIR / "uploads"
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
    database_url = os.environ.get("DATABASE_URL", "").strip()
    if database_url:
        try:
            from .db_compat import connect_postgres
        except ImportError:
            from db_compat import connect_postgres
        connection = connect_postgres(database_url)
    else:
        connection = sqlite3.connect(DATABASE, timeout=20)
        connection.row_factory = sqlite3.Row
    try:
        if not database_url:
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
            CREATE TABLE IF NOT EXISTS report_ai_analyses (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                report_reference TEXT NOT NULL,
                result_json TEXT NOT NULL,
                analyzed_by TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY (report_reference)
                    REFERENCES reports(reference) ON DELETE CASCADE
            )
        """)
        connection.execute("""
            CREATE INDEX IF NOT EXISTS idx_report_ai_analyses_reference
            ON report_ai_analyses(report_reference)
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


class AdminReport(PublicReport):
    reporter_type: str
    reporter_name: str | None
    phone: str | None
    review_notes: str | None
    reviewed_by: str | None
    reviewed_at: str | None
    ai_analysis: dict | list | None = None
    ai_analysis_created_at: str | None = None
    newsfirst_status: str | None = None
    newsfirst_checked_at: str | None = None
    newsfirst_analysis: dict | list | None = None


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


def queue_severe_report_email(connection, report: ReportCreate, reference: str, created_at: str):
    """Queue one high-priority email for each newly stored Severe report."""
    config = email_configuration()
    if not config["recipient"]:
        return False

    subject = f"HYDROSENTRY — SEVERE FLOOD REPORT: {reference}"
    body = (
        "HYDROSENTRY — INDIVIDUAL SEVERE REPORT NOTIFICATION\n"
        "==================================================\n\n"
        f"Report reference: {reference}\n"
        f"District: {report.district}\n"
        f"Location: {report.location_name or 'Not provided'}\n"
        f"Severity selected by reporter: SEVERE\n"
        f"Submitted at (UTC): {created_at}\n"
        f"Location method: {report.location_method}\n\n"
        f"Description: {report.description}\n\n"
        "Verification status: UNVERIFIED\n\n"
        "IMPORTANT: This is an individual community-submitted report. "
        "It has not necessarily been verified and is not an official government "
        "warning, measured water level, hydrological forecast, or confirmation "
        "of flooding. Review the report and follow official local guidance."
    )
    connection.execute("""
        INSERT INTO notification_outbox (
            alert_id, notification_type, recipient, subject, body,
            status, created_at, priority
        ) VALUES (NULL, 'SEVERE_REPORT', ?, ?, ?, 'PENDING', ?, 'HIGH')
    """, (config["recipient"], subject, body, created_at))
    return True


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
            if (report.severity or "").strip().lower() == "severe":
                queue_severe_report_email(connection, report, reference, created_at)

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


# --------------------------------------------------
# NEWSFIRST FLOOD-NEWS CORROBORATION (NOT OFFICIAL VERIFICATION)
# --------------------------------------------------

NEWSFIRST_SOURCES = [
    {
        "language": "English",
        "url": "https://english.newsfirst.lk/",
    },
    {
        "language": "Sinhala",
        "url": "https://sinhala.newsfirst.lk/",
    },
    {
        "language": "Tamil",
        "url": "https://www.newsfirst.lk/tamil/home",
    },
]

NEWSFIRST_FLOOD_TERMS = (
    "flood", "flooding", "flooded", "inundation", "overflow",
    "heavy rain", "heavy rainfall", "river rises", "water level",
    "landslide", "ගංවතුර", "ගංවතුර තත්ත්වය", "අධික වැසි", "වැසි", "අධික වර්ෂා",
    "නායයෑම්", "ජල මට්ටම", "வெள்ளம்", "வெள்ளப்பெருக்கு",
    "கடும் மழை", "அடைமழை", "வெள்ள அனர்த்தம்", "நீர்ப்பெருக்கு", "மழை", "ஆற்றில்", "நீர்மட்டம்", "மண்சரிவு",
)

NEWSFIRST_DISTRICT_ALIASES = {
    "batticaloa": ("batticaloa", "மட்டக்களப்பு", "මඩකලපුව"),
    "ampara": ("ampara", "அம்பாறை", "අම්පාර"),
    "trincomalee": ("trincomalee", "திருகோணமலை", "ත්‍රිකුණාමලය"),
    "colombo": ("colombo", "கொழும்பு", "කොළඹ"),
    "gampaha": ("gampaha", "கம்பஹா", "ගම්පහ"),
    "kalutara": ("kalutara", "களுத்துறை", "කළුතර"),
    "kandy": ("kandy", "கண்டி", "මහනුවර"),
    "matale": ("matale", "மாத்தளை", "මාතලේ"),
    "nuwara eliya": ("nuwara eliya", "நுவரெலியா", "නුවරඑළිය"),
    "galle": ("galle", "காலி", "ගාල්ල"),
    "matara": ("matara", "மாத்தறை", "මාතර"),
    "hambantota": ("hambantota", "அம்பாந்தோட்டை", "හම්බන්තොට"),
    "jaffna": ("jaffna", "யாழ்ப்பாணம்", "යාපනය"),
    "kilinochchi": ("kilinochchi", "கிளிநொச்சி", "කිලිනොච්චිය"),
    "mannar": ("mannar", "மன்னார்", "මන්නාරම"),
    "mullaitivu": ("mullaitivu", "முல்லைத்தீவு", "මුලතිව්"),
    "vavuniya": ("vavuniya", "வவுனியா", "වවුනියාව"),
    "kurunegala": ("kurunegala", "குருநாகல்", "කුරුණෑගල"),
    "puttalam": ("puttalam", "புத்தளம்", "පුත්තලම"),
    "anuradhapura": ("anuradhapura", "அனுராதபுரம்", "අනුරාධපුරය"),
    "polonnaruwa": ("polonnaruwa", "பொலன்னறுவை", "පොළොන්නරුව"),
    "badulla": ("badulla", "பதுளை", "බදුල්ල"),
    "monaragala": ("monaragala", "மொனராகலை", "මොනරාගල"),
    "ratnapura": ("ratnapura", "இரத்தினபுரி", "රත්නපුර"),
    "kegalle": ("kegalle", "கேகாலை", "කෑගල්ල"),
}


def initialize_newsfirst_database():
    with get_connection() as connection:
        connection.execute("""
            CREATE TABLE IF NOT EXISTS report_newsfirst_checks (
                report_reference TEXT PRIMARY KEY,
                status TEXT NOT NULL DEFAULT 'PENDING',
                result_json TEXT,
                checked_at TEXT,
                error TEXT,
                FOREIGN KEY (report_reference)
                    REFERENCES reports(reference) ON DELETE CASCADE
            )
        """)
        connection.execute("""
            CREATE INDEX IF NOT EXISTS idx_newsfirst_checks_checked
            ON report_newsfirst_checks(checked_at DESC)
        """)


class NewsfirstAnchorParser(HTMLParser):
    """Extract visible linked headlines from Newsfirst listing pages."""
    def __init__(self):
        super().__init__()
        self.items = []
        self._href = None
        self._parts = []

    def handle_starttag(self, tag, attrs):
        if tag.lower() == "a":
            self._href = dict(attrs).get("href", "")
            self._parts = []

    def handle_data(self, data):
        if self._href is not None:
            value = " ".join(data.split())
            if value:
                self._parts.append(value)

    def handle_endtag(self, tag):
        if tag.lower() == "a" and self._href is not None:
            title = " ".join(self._parts).strip()
            if title and self._href:
                self.items.append((title, self._href))
            self._href = None
            self._parts = []


def fetch_newsfirst_headlines(source):
    request = urllib.request.Request(
        source["url"],
        headers={
            "User-Agent": "Mozilla/5.0 (compatible; HYDROSENTRY/1.0; flood-news-check)",
            "Accept": "text/html,application/xhtml+xml",
        },
    )
    with urllib.request.urlopen(request, timeout=12) as response:
        html = response.read(2 * 1024 * 1024).decode("utf-8", errors="replace")

    parser = NewsfirstAnchorParser()
    parser.feed(html)

    results = []
    seen = set()
    for title, href in parser.items:
        article_url = urllib.parse.urljoin(source["url"], href)
        parsed = urllib.parse.urlparse(article_url)
        if parsed.scheme not in ("http", "https"):
            continue
        if not any(host in parsed.netloc.lower() for host in (
            "newsfirst.lk", "english.newsfirst.lk", "sinhala.newsfirst.lk"
        )):
            continue
        if article_url in seen:
            continue
        seen.add(article_url)
        if len(title) < 12:
            continue
        published_match = re.search(
            r"\b(\d{2}-\d{2}-\d{4})\s*\|\s*(\d{1,2}:\d{2}\s*[AP]M)\b",
            title,
            re.IGNORECASE,
        )
        published_label = (
            f"{published_match.group(1)} {published_match.group(2)}"
            if published_match else None
        )
        results.append({
            "title": title[:500],
            "url": article_url,
            "language": source["language"],
            "source_url": source["url"],
            "excerpt": title[:500],
            "published_label": published_label,
        })
        if len(results) >= 150:
            break
    return results


def _newsfirst_location_terms(report):
    district = (report.get("district") or "").strip().lower()
    terms = []
    if district:
        terms.append(district)
        for key, aliases in NEWSFIRST_DISTRICT_ALIASES.items():
            if key == district or key in district or district in key:
                terms.extend(aliases)

    location = (report.get("location_name") or "").strip()
    if location:
        terms.append(location)

    # Keep only meaningful words from the supplied location description.
    description = (report.get("description") or "").strip()
    for token in re.findall(r"[A-Za-z][A-Za-z'-]{3,}|[\u0B80-\u0BFF]{3,}|[\u0D80-\u0DFF]{3,}", description):
        if token.lower() not in {"water", "flood", "flooding", "rain", "please", "help", "near"}:
            terms.append(token)

    unique = []
    seen = set()
    for term in terms:
        value = " ".join(str(term).lower().split())
        if len(value) >= 3 and value not in seen:
            seen.add(value)
            unique.append(value)
    return unique


def check_newsfirst_report(reference: str):
    """Compare a citizen report with visible Newsfirst headlines in 3 languages."""
    with get_connection() as connection:
        report_row = connection.execute("""
            SELECT reference, district, location_name, description, created_at
            FROM reports WHERE reference = ?
        """, (reference,)).fetchone()
    if report_row is None:
        return

    report = dict(report_row)
    with get_connection() as connection:
        cursor = connection.execute("""
            INSERT OR IGNORE INTO report_newsfirst_checks (
                report_reference, status
            ) VALUES (?, 'CHECKING')
        """, (reference,))
        if cursor.rowcount != 1:
            return

    checked_at = datetime.now(timezone.utc).isoformat()
    all_headlines = []
    source_errors = []
    successful_sources = 0

    for source in NEWSFIRST_SOURCES:
        try:
            all_headlines.extend(fetch_newsfirst_headlines(source))
            successful_sources += 1
        except Exception as exc:
            source_errors.append({
                "language": source["language"],
                "message": str(exc)[:300],
            })

    if successful_sources == 0:
        result = {
            "source": "Newsfirst Sri Lanka",
            "status": "CHECK_FAILED",
            "articles": [],
            "source_errors": source_errors,
            "notice": "Newsfirst could not be reached. This is not evidence that no related news exists.",
        }
        status = "CHECK_FAILED"
    else:
        location_terms = _newsfirst_location_terms(report)
        matches = []
        for item in all_headlines:
            searchable = (item["title"] + " " + item["excerpt"]).lower()
            has_flood_term = any(term in searchable for term in NEWSFIRST_FLOOD_TERMS)
            has_location = any(term in searchable for term in location_terms)
            if has_flood_term and has_location:
                matches.append(item)

        # Remove duplicate article URLs across language pages.
        unique_matches = []
        seen_urls = set()
        for item in matches:
            if item["url"] not in seen_urls:
                seen_urls.add(item["url"])
                unique_matches.append(item)

        status = "MATCH_FOUND" if unique_matches else "NO_MATCH_FOUND"
        result = {
            "source": "Newsfirst Sri Lanka",
            "status": status,
            "languages_checked": [source["language"] for source in NEWSFIRST_SOURCES if not any(e["language"] == source["language"] for e in source_errors)],
            "articles": unique_matches[:20],
            "source_errors": source_errors,
            "notice": (
                "Media corroboration only. A matching headline does not verify "
                "the citizen report or prove flooding at the reported location."
            ),
        }

    with get_connection() as connection:
        connection.execute("""
            UPDATE report_newsfirst_checks
            SET status = ?, result_json = ?, checked_at = ?, error = ?
            WHERE report_reference = ?
        """, (
            status,
            json.dumps(result, ensure_ascii=False),
            checked_at,
            "; ".join(item["message"] for item in source_errors)[:1000] or None,
            reference,
        ))
    print(f"[NEWSFIRST] Report {reference}: {status}.")


def get_newsfirst_admin_checks(limit=100):
    with get_connection() as connection:
        rows = connection.execute("""
            SELECT c.report_reference, c.status, c.result_json, c.checked_at,
                   r.district, r.location_name, r.severity, r.created_at
            FROM report_newsfirst_checks c
            JOIN reports r ON r.reference = c.report_reference
            ORDER BY COALESCE(c.checked_at, r.created_at) DESC
            LIMIT ?
        """, (limit,)).fetchall()

    checks = []
    for row in rows:
        item = dict(row)
        try:
            parsed = json.loads(item.pop("result_json") or "{}")
        except json.JSONDecodeError:
            parsed = {}
        item["articles"] = parsed.get("articles", [])
        item["notice"] = parsed.get("notice")
        item["source_errors"] = parsed.get("source_errors", [])
        item["languages_checked"] = parsed.get("languages_checked", [])
        checks.append(item)
    return {
        "source": "Newsfirst Sri Lanka",
        "checks": checks,
        "last_checked": checks[0]["checked_at"] if checks else None,
        "notice": "News matches are media corroboration, not official verification of citizen reports.",
    }


# APPLICATION
# --------------------------------------------------

async def intelligence_monitor_loop():
    while True:
        try:
            now = datetime.now(timezone.utc)
            with get_connection() as connection:
                settings = get_intelligence_settings(connection)
                _evaluate_intelligence(connection, settings, now)
            await asyncio.to_thread(deliver_pending_notifications)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            print(f"[FloodLens notification monitor] {exc}")
        await asyncio.sleep(60)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Vercel's PostgreSQL schema is provisioned separately. Do not run DDL or
    # data-recovery UPDATE statements during serverless cold starts: several
    # instances can start concurrently and deadlock while migrating tables.
    # Local deployments retain automatic SQLite initialization.
    is_vercel = os.environ.get("VERCEL") == "1"
    if not is_vercel:
        initialize_database()
        initialize_newsfirst_database()

    # Vercel Functions are request-driven and may be suspended between calls.
    # Never start an infinite monitor loop inside a serverless instance.
    monitor_task = None
    if not is_vercel:
        monitor_task = asyncio.create_task(intelligence_monitor_loop())

    try:
        yield
    finally:
        if monitor_task is not None:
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

_local_origins = [
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:8081",
    "http://127.0.0.1:8081",
]
_configured_origins = [
    item.strip() for item in os.environ.get("HYDROSENTRY_CORS_ORIGINS", "").split(",")
    if item.strip()
]
app.add_middleware(
    CORSMiddleware,
    allow_origins=list(dict.fromkeys(_local_origins + _configured_origins)),
    allow_credentials=False,
    allow_methods=["GET", "POST", "PATCH", "PUT", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization"],
)

def _r2_settings():
    keys = (
        "R2_ACCOUNT_ID", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY",
        "R2_BUCKET_NAME", "R2_PUBLIC_BASE_URL",
    )
    values = {key: os.environ.get(key, "").strip() for key in keys}
    present = [bool(value) for value in values.values()]
    if any(present) and not all(present):
        raise RuntimeError("Cloudflare R2 configuration is incomplete; set all five R2 variables.")
    if not any(present) and os.environ.get("HYDROSENTRY_REQUIRE_R2", "").lower() == "true":
        raise RuntimeError("Cloudflare R2 is required for hosted photo storage but is not configured.")
    return values if all(present) else None

def _r2_client(settings):
    try:
        import boto3
    except ImportError as exc:
        raise RuntimeError("R2 storage requires boto3; install backend requirements.") from exc
    return boto3.client(
        "s3",
        endpoint_url=f"https://{settings['R2_ACCOUNT_ID']}.r2.cloudflarestorage.com",
        aws_access_key_id=settings["R2_ACCESS_KEY_ID"],
        aws_secret_access_key=settings["R2_SECRET_ACCESS_KEY"],
        region_name="auto",
    )

def store_uploaded_photo(filename: str, data: bytes, content_type: str | None = None):
    """Store photos in R2 when configured; otherwise use local disk for development."""
    settings = _r2_settings()
    if settings:
        _r2_client(settings).put_object(
            Bucket=settings["R2_BUCKET_NAME"], Key=filename, Body=data,
            ContentType=content_type or "application/octet-stream",
        )
        return
    (UPLOAD_DIR / filename).write_bytes(data)

def delete_uploaded_photo(filename: str):
    settings = _r2_settings()
    if settings:
        _r2_client(settings).delete_object(Bucket=settings["R2_BUCKET_NAME"], Key=filename)
    else:
        (UPLOAD_DIR / filename).unlink(missing_ok=True)

@app.get("/uploads/{filename}")
def get_uploaded_photo(filename: str):
    # Filenames are generated UUIDs; reject path separators and traversal.
    if not re.fullmatch(r"[a-fA-F0-9-]+\.(?:jpg|jpeg|png|webp)", filename):
        raise HTTPException(status_code=404, detail="Photo not found.")
    settings = _r2_settings()
    if settings:
        public_base = settings["R2_PUBLIC_BASE_URL"].rstrip("/")
        return RedirectResponse(f"{public_base}/{filename}", status_code=302)
    path = UPLOAD_DIR / filename
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Photo not found.")
    return FileResponse(path)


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
def create_report(
    report: ReportCreate,
    background_tasks: BackgroundTasks,
):
    result, created = save_report_record(
        report,
        report.client_id
    )
    if created and result and result.get("reference"):
        if (result.get("severity") or "").strip().lower() == "severe":
            background_tasks.add_task(deliver_pending_notifications)
        background_tasks.add_task(check_newsfirst_report, result["reference"])
    return result


@app.post(
    "/api/reports/with-photo",
    response_model=PublicReport,
    status_code=201
)
async def create_report_with_photo(
    background_tasks: BackgroundTasks,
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
    try:
        store_uploaded_photo(filename, data, photo.content_type)
        result, created = save_report_record(
            report,
            report.client_id,
            filename
        )
        if not created:
            delete_uploaded_photo(filename)
        elif result and result.get("reference"):
            if (result.get("severity") or "").strip().lower() == "severe":
                background_tasks.add_task(deliver_pending_notifications)
            background_tasks.add_task(
                process_report_photo,
                result["reference"],
                data
            )
            background_tasks.add_task(
                check_newsfirst_report,
                result["reference"]
            )
        return result
    except Exception:
        delete_uploaded_photo(filename)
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
                   verification_status, ai_classification,
                   created_at, review_notes, reviewed_by, reviewed_at,
                   CASE WHEN photo_path IS NOT NULL
                        THEN '/uploads/' || photo_path
                        ELSE NULL END AS photo_url,
                   (
                       SELECT result_json
                       FROM report_ai_analyses ai
                       WHERE ai.report_reference = reports.reference
                       ORDER BY ai.id DESC LIMIT 1
                   ) AS ai_analysis_json,
                   (
                       SELECT created_at
                       FROM report_ai_analyses ai
                       WHERE ai.report_reference = reports.reference
                       ORDER BY ai.id DESC LIMIT 1
                   ) AS ai_analysis_created_at,
                   (
                       SELECT status
                       FROM report_newsfirst_checks nf
                       WHERE nf.report_reference = reports.reference
                       LIMIT 1
                   ) AS newsfirst_status,
                   (
                       SELECT checked_at
                       FROM report_newsfirst_checks nf
                       WHERE nf.report_reference = reports.reference
                       LIMIT 1
                   ) AS newsfirst_checked_at,
                   (
                       SELECT result_json
                       FROM report_newsfirst_checks nf
                       WHERE nf.report_reference = reports.reference
                       LIMIT 1
                   ) AS newsfirst_analysis_json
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

    output = []
    for row in results:
        item = dict(row)
        raw_analysis = item.pop("ai_analysis_json", None)
        try:
            item["ai_analysis"] = json.loads(raw_analysis) if raw_analysis else None
        except (TypeError, json.JSONDecodeError):
            item["ai_analysis"] = None
        raw_newsfirst = item.pop("newsfirst_analysis_json", None)
        try:
            item["newsfirst_analysis"] = json.loads(raw_newsfirst) if raw_newsfirst else None
        except (TypeError, json.JSONDecodeError):
            item["newsfirst_analysis"] = None
        output.append(item)

    return output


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

    # Add a responsive, table-based HTML presentation for individual Severe alerts.
    # The plain-text part above remains available for clients that do not render HTML.
    if subject.startswith("HYDROSENTRY — SEVERE FLOOD REPORT:"):
        fields = {}
        disclaimer = ""
        for line in body.splitlines():
            if ": " in line:
                key, value = line.split(": ", 1)
                fields[key.strip()] = value.strip()
        marker = "IMPORTANT: "
        if marker in body:
            disclaimer = body.split(marker, 1)[1].strip()

        labels = (
            ("Report reference", "Report reference"),
            ("District", "District"),
            ("Location", "Reported location"),
            ("Severity selected by reporter", "Severity"),
            ("Submitted at (UTC)", "Submitted at (UTC)"),
            ("Location method", "Location method"),
            ("Description", "Community description"),
        )
        rows = []
        for key, label in labels:
            value = fields.get(key, "Not provided")
            rows.append(
                '<tr>'
                f'<td style="padding:11px 14px;border-bottom:1px solid #e8edf2;'
                'width:34%;color:#526174;font-size:13px;font-weight:600;'
                'vertical-align:top;">'
                f'{html_lib.escape(label)}</td>'
                '<td style="padding:11px 14px;border-bottom:1px solid #e8edf2;'
                'color:#172536;font-size:14px;line-height:1.5;'
                'vertical-align:top;white-space:pre-wrap;">'
                f'{html_lib.escape(value)}</td></tr>'
            )

        disclaimer_html = html_lib.escape(disclaimer or
            "This community-submitted report has not been independently verified.")
        html_body = (
            '<!doctype html><html><body style="margin:0;padding:24px 10px;'
            'background:#f2f5f8;font-family:Arial,Helvetica,sans-serif;color:#172536;">'
            '<table role="presentation" cellpadding="0" cellspacing="0" border="0" '
            'width="100%" style="max-width:680px;margin:0 auto;background:#ffffff;'
            'border:1px solid #e1e7ee;border-radius:12px;overflow:hidden;">'
            '<tr><td style="padding:25px 28px;background:#10243a;color:#ffffff;">'
            '<div style="font-size:12px;letter-spacing:2px;font-weight:700;'
            'color:#a9c5d8;">HYDROSENTRY · COMMUNITY FLOOD INTELLIGENCE</div>'
            '<div style="font-size:25px;line-height:1.25;font-weight:700;'
            'margin-top:12px;">Severe flood report received</div>'
            '<div style="font-size:13px;color:#d5e1eb;margin-top:7px;">'
            'A new community submission requires prompt review.</div></td></tr>'
            '<tr><td style="padding:22px 28px 8px;">'
            '<span style="display:inline-block;padding:7px 11px;border-radius:20px;'
            'background:#fff1f0;color:#b42318;font-size:12px;font-weight:700;'
            'letter-spacing:.5px;">SEVERE · REVIEW REQUIRED</span>'
            '<span style="display:inline-block;margin-left:8px;padding:7px 11px;'
            'border-radius:20px;background:#fff7e6;color:#8a5200;'
            'font-size:12px;font-weight:700;">UNVERIFIED</span></td></tr>'
            '<tr><td style="padding:12px 28px 22px;">'
            '<table role="presentation" cellpadding="0" cellspacing="0" border="0" '
            'width="100%" style="border:1px solid #e8edf2;border-collapse:collapse;">'
            + "".join(rows) +
            '</table></td></tr>'
            '<tr><td style="padding:0 28px 24px;">'
            '<div style="padding:15px 16px;border-left:4px solid #d97706;'
            'background:#fff8eb;color:#694b16;font-size:12px;line-height:1.6;">'
            '<strong>Important verification notice</strong><br>'
            + disclaimer_html +
            '</div></td></tr>'
            '<tr><td style="padding:17px 28px;background:#f7f9fb;'
            'border-top:1px solid #e8edf2;color:#667487;font-size:11px;'
            'line-height:1.6;">Automated notification from HYDROSENTRY. '
            'This message is for situational awareness and does not constitute '
            'an official flood warning or confirmation. Please review the report '
            'and follow guidance from the relevant authorities.</td></tr>'
            '</table></body></html>'
        )
        message.add_alternative(html_body, subtype="html")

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
                  AND notification_type IN ('SEVERE_REPORT', 'TEST')
                ORDER BY CASE priority WHEN 'HIGH' THEN 0 ELSE 1 END, id
                LIMIT ?
            """, (limit,)).fetchall()
        else:
            pending = connection.execute("""
                SELECT id, notification_type, recipient, subject, body,
                       attempts, priority
                FROM notification_outbox
                WHERE status IN ('PENDING', 'FAILED') AND attempts < 5
                  AND notification_type IN ('SEVERE_REPORT', 'TEST')
                  AND (next_attempt_at IS NULL OR next_attempt_at <= ?)
                ORDER BY CASE priority WHEN 'HIGH' THEN 0 ELSE 1 END, id
                LIMIT ?
            """, (now_text, limit)).fetchall()

    sent = failed = processed = skipped = 0
    for item in pending:
        kind = item["notification_type"]
        # Email-only release: legacy SMS rows remain in history but are never dispatched.
        if kind not in ("SEVERE_REPORT", "TEST"):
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
        # District-level transitions remain visible in the dashboard; they do not email.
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
                # Aggregate district alerts are dashboard-only.
                # Individual Severe submissions are emailed when their report record is created.

    districts.sort(key=lambda item: ({"CRITICAL": 0, "ELEVATED": 1, "WATCH": 2, "NORMAL": 3}[item["level"]], -item["total"]))
    totals = {
        "districts_monitored": len(districts),
        "reports_in_window": sum(item["total"] for item in districts),
        "severe_reports": sum(item["severe"] for item in districts),
        "elevated_districts": sum(item["level"] in ("CRITICAL", "ELEVATED") for item in districts),
        "watch_districts": sum(item["level"] == "WATCH" for item in districts),
    }
    return totals, districts



@app.get("/api/admin/newsfirst/checks")
def admin_get_newsfirst_checks(
    admin: str = Depends(require_admin),
    limit: int = Query(default=100, ge=1, le=500),
):
    return get_newsfirst_admin_checks(limit)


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
            FROM notification_outbox WHERE notification_type IN ('SEVERE_REPORT', 'TEST') ORDER BY id DESC LIMIT 150
        """).fetchall()
        counts = {
            row["status"]: row["count"]
            for row in connection.execute("""
                SELECT status, COUNT(*) AS count
                FROM notification_outbox WHERE notification_type IN ('SEVERE_REPORT', 'TEST') GROUP BY status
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
                FROM notification_outbox WHERE notification_type IN ('SEVERE_REPORT', 'TEST') GROUP BY status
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


# --------------------------------------------------
# FREE AI ASSISTANCE (conservative; never auto-verifies reports)
# --------------------------------------------------
try:
    from .ai_services import analyse_text, analyse_image, fetch_feed_evidence
except ImportError:
    from ai_services import analyse_text, analyse_image, fetch_feed_evidence

def strip_ai_image_payloads(value):
    if isinstance(value, dict):
        return {
            key: strip_ai_image_payloads(item)
            for key, item in value.items()
            if key.lower() not in {
                "output_image",
                "output_images",
                "visualization_image",
            }
        }
    if isinstance(value, list):
        return [strip_ai_image_payloads(item) for item in value]
    return value


def process_report_photo(reference: str, image_bytes: bytes):
    """Analyse a newly submitted photo once, without delaying report submission."""
    try:
        # Atomically claim this report so duplicate tasks cannot scan it twice.
        with get_connection() as connection:
            cursor = connection.execute("""
                UPDATE reports
                SET ai_classification = 'ANALYSING'
                WHERE reference = ?
                  AND ai_classification = 'PENDING'
                  AND NOT EXISTS (
                      SELECT 1 FROM report_ai_analyses
                      WHERE report_reference = ?
                  )
            """, (reference, reference))

            if cursor.rowcount != 1:
                return

        result = analyse_image(image_bytes)
        cleaned_result = strip_ai_image_payloads(result)
        result_json = json.dumps(
            cleaned_result,
            ensure_ascii=False,
            default=str
        )
        created_at = datetime.now(timezone.utc).isoformat()
        provider = str(
            cleaned_result.get("provider", "configured-ai")
            if isinstance(cleaned_result, dict)
            else "configured-ai"
        )

        with get_connection() as connection:
            connection.execute("""
                INSERT INTO report_ai_analyses (
                    report_reference, result_json, analyzed_by, created_at
                )
                VALUES (?, ?, ?, ?)
            """, (reference, result_json, provider, created_at))

            connection.execute("""
                UPDATE reports
                SET ai_classification = 'ANALYSED'
                WHERE reference = ?
            """, (reference,))

        print(f"[AUTO AI] Report {reference} analysed and saved.")

    except Exception as exc:
        try:
            with get_connection() as connection:
                connection.execute("""
                    UPDATE reports
                    SET ai_classification = 'PENDING'
                    WHERE reference = ?
                      AND ai_classification = 'ANALYSING'
                """, (reference,))
        except Exception as db_exc:
            print(f"[AUTO AI] Could not reset status for {reference}: {db_exc}")

        print(f"[AUTO AI] Analysis failed for {reference}: {exc}")


class AITextRequest(BaseModel):
    text: str = Field(min_length=1, max_length=3000)

class EvidenceRequest(BaseModel):
    query: str = Field(min_length=2, max_length=500)
    max_age_hours: int = Field(default=72, ge=1, le=720)

@app.post("/api/ai/analyse-text")
def ai_analyse_text(payload: AITextRequest):
    try:
        return analyse_text(payload.text)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

@app.post("/api/ai/analyse-image")
async def ai_analyse_image(
    photo: UploadFile = File(...),
    admin: str = Depends(require_admin),
):
    data = await photo.read(MAX_PHOTO_SIZE + 1)
    await photo.close()

    if len(data) > MAX_PHOTO_SIZE:
        raise HTTPException(status_code=413, detail="Image must be 5 MB or smaller.")

    try:
        validate_image(data, photo.content_type)
        result = analyse_image(data)

        def remove_image_payloads(value):
            if isinstance(value, dict):
                return {
                    key: remove_image_payloads(item)
                    for key, item in value.items()
                    if key.lower() not in {
                        "output_image",
                        "output_images",
                        "visualization_image",
                    }
                }
            if isinstance(value, list):
                return [remove_image_payloads(item) for item in value]
            return value

        return remove_image_payloads(result)

    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=422, detail=f"Image analysis failed: {exc}") from exc
@app.post("/api/ai/evidence-check")
def ai_evidence_check(payload: EvidenceRequest):
    items = fetch_feed_evidence(payload.query, payload.max_age_hours)
    return {
        "query": payload.query,
        "matches": items,
        "match_count": len(items),
        "assessment": "SUPPORTING_MATERIAL_FOUND" if items else "NO_MATCHING_FEED_ITEMS_FOUND",
        "warning": "No matching article is not evidence that a community report is false. Feed matches are leads for administrator review, not confirmation.",
        "configured_feed_count": len([x for x in os.getenv("HYDROSENTRY_EVIDENCE_FEEDS", "").split(",") if x.strip()]),
    }

# Deployed from the backend directory by Vercel.
