# FloodLens AI v0.6.0 — Administrator Email Notifications

This is a two-file update overlay for the existing FloodLens AI project. It preserves the existing database, reports, uploaded photos, Android app, website styles, public reporting workflows, analytics, geographic risk map, administrator login, v0.5.0 intelligence thresholds, alert history and acknowledgement records.

## v0.6.0 additions

- SMTP email notifications for newly generated ELEVATED and CRITICAL report-based alerts.
- Persistent SQLite notification outbox with PENDING, SENDING, SENT and FAILED delivery states.
- Delivery attempt counts and bounded error details.
- Retry of pending/failed notifications (maximum five attempts per notification).
- Authenticated test-email and retry endpoints.
- Administrator dashboard email status, test-email action, retry action and notification history.
- SMTP credentials remain on the backend; no SMTP password is returned to the browser.
- Backend background monitor evaluates report indicators and processes queued email notifications every 60 seconds while Uvicorn is running. The dashboard does not need to remain open.

## Installation

Extract this ZIP directly into `C:\Users\Dell\FloodLensAI` so the `FloodLens_AI_v0.6.0` folder is inside the project root.

Open PowerShell at `C:\Users\Dell\FloodLensAI` and run:

```powershell
Set-ExecutionPolicy -Scope Process Bypass -Force
.\FloodLens_AI_v0.6.0\Install-FloodLens-v0.6.0.ps1
```

The installer backs up the current `backend\main.py` and `website\src\Admin.tsx`, copies the update, validates Python syntax, builds the website, and restores the two files if validation/build fails. It does not replace the SQLite database or uploaded photos.

## Configure email (example: Gmail SMTP)

Use a dedicated sending mailbox where possible. For Gmail, create an App Password in the Google Account security settings (requires 2-Step Verification). Do not use your normal account password.

In the **same backend PowerShell window** used to run Uvicorn, stop the old server with `Ctrl+C`, then enter:

```powershell
$env:FLOODLENS_SMTP_HOST = "smtp.gmail.com"
$env:FLOODLENS_SMTP_PORT = "587"
$env:FLOODLENS_SMTP_SECURITY = "starttls"
$env:FLOODLENS_SMTP_USERNAME = "YOUR_SENDER@gmail.com"
$env:FLOODLENS_SMTP_PASSWORD = [System.Net.NetworkCredential]::new("", (Read-Host "SMTP app password" -AsSecureString)).Password
$env:FLOODLENS_EMAIL_FROM = "YOUR_SENDER@gmail.com"
$env:FLOODLENS_ALERT_EMAIL_TO = "ADMIN_RECIPIENT@example.com"

cd C:\Users\Dell\FloodLensAI\backend
.\.venv\Scripts\python.exe -m uvicorn main:app --host 0.0.0.0 --port 8000
```

Replace the three email-address placeholders with the sender and recipient addresses. For other SMTP providers, use the provider's host, port and TLS settings. Supported security modes are `starttls`, `ssl` and `none`; use encrypted transport (`starttls` or `ssl`) in production.

These environment variables exist only in that PowerShell session. Keep the backend window open. Do not paste SMTP credentials into ChatGPT, website source files, screenshots, or the ZIP.

## Test delivery

1. Open `http://localhost:5173/admin` and sign in.
2. Open **Early-warning engine**.
3. In **Email notification delivery**, confirm the status is CONFIGURED.
4. Click **Send test email**. This sends a test message, not a flood alert.
5. Confirm the message arrives in the recipient mailbox (check spam/junk too).
6. Only after successful test delivery, allow the system to send generated alert emails.

New ELEVATED and CRITICAL alerts are queued once when created. The cooldown continues to prevent duplicate alerts. Email notification delivery does not change alert status; administrators must still review and acknowledge alerts in the dashboard.

## Operational notes and safety

- The monitor runs in the backend process every 60 seconds, even when the admin browser is closed. If Uvicorn stops, monitoring and email delivery stop.
- Existing v0.5.0 alert generation and its cooldown remain in force.
- Pending/failed notification records are retained in SQLite. The dashboard can request a retry; delivery is capped at five attempts per notification.
- Email failures are recorded in the notification history. A failed SMTP connection does not delete an alert.
- These are community-report indicators only, not official government warnings, hydrological forecasts, river-level measurements, or confirmation of flooding.
- For production use, run the backend as a supervised service on a reliable host, protect the SMTP account with an app password, and restrict access to the administrator dashboard.
