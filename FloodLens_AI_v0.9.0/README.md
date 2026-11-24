# FloodLens AI v0.9.0 — Advanced Email Alert Intelligence

Email-only update overlay. Adds a Sri Lanka-time daily incident digest with configurable send hour, district/severity breakdown, district state transition tracking, ELEVATED-to-CRITICAL escalation emails, and return-to-NORMAL resolution emails. Uses the existing SMTP environment configuration and retry dispatcher.

All indicators are derived from community-submitted reports, not official warnings or hydrological forecasts.

## Install
1. Extract this ZIP into `C:\Users\Dell\FloodLensAI`.
2. Stop the backend with Ctrl+C.
3. Run `Set-ExecutionPolicy -Scope Process Bypass -Force` then `\FloodLens_AI_v0.9.0\Install-FloodLens-v0.9.0.ps1` from the project root.
4. Restart Uvicorn in the same PowerShell session that holds the existing admin and SMTP environment variables.
5. Open `/admin`, select Flood Intelligence, and configure Daily email digest. It is disabled by default.

The installer backs up the two changed source files and rolls them back if syntax validation or the website build fails. Database migrations are additive; reports, notification history, and uploaded photos are preserved.
