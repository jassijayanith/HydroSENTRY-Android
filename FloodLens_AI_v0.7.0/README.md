# FloodLens AI v0.7.0 — Notification Reliability & Alert Intelligence

This is a two-file update overlay for an existing FloodLens AI v0.6.0 installation. It updates only:

- `backend/main.py`
- `website/src/Admin.tsx`

It does not replace the project, database, uploaded photos, Android application, public reporting pages, analytics, geographic risk map, or existing administrator records.

## v0.7.0 changes

### Email formatting and priority
- Alert emails now use actual line breaks and a clearer plain-text layout.
- CRITICAL emails include high-importance mail headers (`Importance: high`, `X-Priority: 1`).
- CRITICAL now takes precedence over ELEVATED during the same district evaluation, preventing two different alert emails for one evaluation when both thresholds are exceeded.
- The email continues to state that the signal is derived from community reports and is not an official warning or hydrological forecast.

### Duplicate protection
- Adds a SQLite `notification_deduplication` ledger with a primary key on `(alert_id, notification_type)`.
- Existing alert-email history is backfilled into the ledger during migration.
- Existing notification records are retained; no historical notifications are deleted.
- Queue insertion is idempotent, including repeated evaluator calls and concurrent attempts.

### Retry and diagnostics
- Adds `priority`, `last_attempt_at`, and `next_attempt_at` to notification history through safe additive SQLite migrations.
- Automatic retry delays after failures: 1, 5, 15, then 60 minutes.
- Delivery stops after five total attempts for a notification.
- The administrator's manual retry action can immediately process eligible pending/failed messages without waiting for the next scheduled retry time.
- The delivery API returns processed/sent/failed counts.
- Notification history displays priority, attempts out of five, and the next scheduled retry time.

## Installation

Extract this ZIP directly into `C:\Users\Dell\FloodLensAI` so the `FloodLens_AI_v0.7.0` folder is inside the project root.

Open PowerShell at `C:\Users\Dell\FloodLensAI` and run:

```powershell
Set-ExecutionPolicy -Scope Process Bypass -Force
.\FloodLens_AI_v0.7.0\Install-FloodLens-v0.7.0.ps1
```

The installer backs up the current backend and Admin dashboard files, copies the update, validates Python syntax, runs the website production build, and restores the two files if validation/build fails. It does not replace `floodlens.db` or uploaded photos.

After successful installation, stop the old backend with `Ctrl+C` and restart it in the PowerShell session that contains your administrator and Gmail SMTP environment variables. If those environment variables are not in that session, re-enter them before starting Uvicorn. Do not paste credentials into ChatGPT or source files.

```powershell
cd C:\Users\Dell\FloodLensAI\backend
.\.venv\Scripts\python.exe -m uvicorn main:app --host 0.0.0.0 --port 8000
```

On startup, the backend applies additive database migrations. Existing reports, alerts, notification history, and uploaded photos are retained.

## Verification after installation

1. Open `http://localhost:5173/admin` and sign in.
2. Open **Early-warning engine** and refresh the notification history.
3. Confirm SMTP displays **CONFIGURED**.
4. Send one test email and verify the message arrives with readable formatting.
5. Confirm the dashboard shows priority, attempts, and retry timing columns.
6. For a controlled CRITICAL test, use an isolated database copy—not the live `floodlens.db`—and confirm one high-priority CRITICAL email is queued.
7. Verify the same alert ID cannot create a second EMAIL outbox entry.

## Operational notes

- Automatic monitoring and delivery continue every 60 seconds while the backend process is running.
- Retry attempts are bounded to five per notification. Automatic retry delays are 1, 5, 15, and 60 minutes.
- The dashboard's manual retry action bypasses the wait time for eligible messages but does not reset the five-attempt limit.
- A notification already marked SENT is not automatically resent by the retry action.
- The database idempotency ledger protects one EMAIL notification per alert ID. It does not prevent a genuinely new alert ID after the district cooldown expires.
- These are report-based indicators, not official government warnings, measured water levels, hydrological forecasts, or proof of flooding. Maintain human review and follow official local guidance.

## Validation performed during development

- Python syntax compilation passed.
- Isolated backend tests passed for CRITICAL alert generation, single alert/email queueing, real newline formatting, HIGH priority metadata, retry scheduling, backoff behavior, manual retry, and successful delivery-state recording.
- Migration test passed: existing notification history was preserved and the deduplication ledger was backfilled.
- The installer runs the actual TypeScript/Vite production build on the user's project before reporting success.
