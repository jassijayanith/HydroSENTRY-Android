# FloodLens AI v0.8.1 — Email-only update

This is an overlay update for an already installed FloodLens AI v0.8.0 project. It removes Twilio/SMS sending and SMS dashboard controls while preserving Gmail email alerts, CRITICAL priority, retries, and email duplicate protection.

## Install
1. Extract this ZIP into `C:\Users\Dell\FloodLensAI`.
2. Stop the backend with Ctrl+C.
3. Run PowerShell from the project root:

```powershell
Set-ExecutionPolicy -Scope Process Bypass -Force
.\FloodLens_AI_v0.8.1\Install-FloodLens-v0.8.1.ps1
```

4. Restart Uvicorn in the PowerShell session where your existing admin and Gmail SMTP environment variables are configured.

The installer backs up `backend\main.py` and `website\src\Admin.tsx`, validates Python syntax, and runs the website production build. It does not replace the SQLite database or uploads. Existing historical SMS rows are retained in notification history but are excluded from future dispatch. No Twilio credentials are needed.
