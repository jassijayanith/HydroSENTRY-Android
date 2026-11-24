# FloodLens AI v0.5.0 — Flood Intelligence and Early-Warning Engine

This is an update overlay for the existing FloodLens AI project. It preserves the current database, uploaded photos, Android application, website styles, API helper, report workflows, analytics, geographic risk map, login, and audit history.

## Included changes

- District-level report counts for a configurable monitoring window.
- Comparison with the immediately preceding equal-length window.
- Report-based district indicators: NORMAL, WATCH, ELEVATED, CRITICAL.
- Configurable severe-report and total-report thresholds.
- Repeat-alert cooldown to avoid creating a new alert on every refresh.
- Persistent alert history in SQLite.
- Administrator alert acknowledgement.
- Audit records for threshold changes and alert acknowledgements.
- Automatic dashboard evaluation every 60 seconds while the Early-warning Engine tab is open.
- Backend API version updated to 0.5.0.

## Default thresholds

- Monitoring window: 24 hours
- Severe-report threshold: 3
- Total-report threshold: 8
- Repeat-alert cooldown: 180 minutes

Rejected reports are excluded from the calculations. Verified and unverified community submissions are included. The dashboard labels these sources and the alert status.

## Installation

1. Extract this ZIP into the main `FloodLensAI` project folder so the `FloodLens_AI_v0.5.0` folder is beside `backend` and `website`.
2. Open PowerShell in the project root.
3. Run:

```powershell
Set-ExecutionPolicy -Scope Process Bypass -Force
.\FloodLens_AI_v0.5.0\Install-FloodLens-v0.5.0.ps1
```

The installer backs up both existing source files, installs the update, checks backend Python syntax, and runs the website production build. If validation fails, it restores both previous source files. It does not overwrite `floodlens.db` or the `uploads` folder. The new SQLite tables and default settings are added automatically when the backend starts.

## Required restart after installation

The backend must be restarted to load the new endpoints and create the additive database tables. In the existing backend PowerShell window, press `Ctrl+C`, then run:

```powershell
cd C:\Users\Dell\FloodLensAI\backend
.\.venv\Scripts\python.exe -m uvicorn main:app --host 0.0.0.0 --port 8000
```

Keep the existing environment variables for administrator login and token signing in that same PowerShell session. Do not create a second Uvicorn process on port 8000.

The Vite website usually hot-reloads the updated Admin.tsx. If it does not, refresh `http://localhost:5173/admin`.

## New admin APIs

- `GET /api/admin/intelligence`
- `PUT /api/admin/intelligence/settings`
- `PATCH /api/admin/alerts/{alert_id}/acknowledge`

All endpoints require the existing administrator bearer token.

## Important interpretation limit

This feature is an operational triage aid based only on community report volume and submitted severity. It does not use rainfall gauges, river sensors, satellite imagery, hydrological models, or official agency feeds. CRITICAL/ELEVATED/WATCH are internal report-based labels, not flood probabilities, forecasts, or government warnings. Dashboard alerts are visible in the administrator portal; this release does not send SMS, email, or push notifications.
