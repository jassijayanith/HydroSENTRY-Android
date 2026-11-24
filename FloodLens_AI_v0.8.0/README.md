# FloodLens AI v0.8.0 — SMS & Multi-Channel Emergency Notifications

This is a two-file update overlay for an existing FloodLens AI v0.7.0 installation. It updates only `backend/main.py` and `website/src/Admin.tsx`. It does not replace the project, database, uploads, Android app, public reporting pages, analytics or geographic risk map.

## v0.8.0 features

- Adds Twilio Programmable Messaging integration using Python's standard library; no new Python package is required.
- Keeps the existing Gmail SMTP email channel unchanged.
- Automatically queues SMS only for newly generated CRITICAL report-based alerts; ELEVATED alerts continue to use email only.
- Supports multiple SMS recipients separated by commas or semicolons.
- Adds per-alert/per-recipient SMS deduplication using the existing SQLite notification deduplication ledger.
- Uses the existing bounded retry schedule (1, 5, 15 and 60 minutes; maximum five attempts).
- Adds a test SMS endpoint and SMS configuration/status panel in the Admin dashboard.
- Stores Twilio message SID and provider status in additive outbox columns.
- Records successful Twilio API acceptance as `SUBMITTED`, not `SENT`. `SUBMITTED` means Twilio accepted the API request; it is not proof of carrier delivery or handset receipt. Delivery receipts/webhooks are not included in v0.8.0.
- Stores provider credentials only in backend environment variables. They are not sent to the browser or stored in SQLite.

## Sri Lanka SMS requirements and costs

Twilio's current Sri Lanka guidance says sender-ID registration is required for Dialog, Etisalat and Hutchison; the guidance states that unregistered sender IDs will be blocked on those networks from 29 July 2026. Twilio lists international pre-registration for alphanumeric sender IDs and a provisioning time of about three weeks. Mobitel permits only OTP, OTT and transactional traffic under the cited guidance. Check current carrier rules and obtain approval before using this for operational alerts. Twilio's listed outbound Sri Lanka SMS price at development time is US$0.42 per message segment, with possible additional carrier fees; prices can change. Verify pricing and carrier coverage in your Twilio console before sending.

Official references:
- https://www.twilio.com/en-us/guidelines/lk/sms
- https://www.twilio.com/en-us/sms/pricing/lk
- https://www.twilio.com/docs/messaging/guides/sending-international-sms-guide

Do not enable real SMS until the intended recipient numbers have opted in and the sender ID has been registered/approved for the target Sri Lankan networks. Keep recipients limited to authorized administrators at first.

## Configure Twilio

Create/verify a Twilio account and obtain:
- Account SID
- Auth Token
- An approved sender ID or SMS-capable sender accepted for the destination networks
- Administrator recipient mobile number(s) in E.164 format, e.g. `+9477XXXXXXX`

Do not paste credentials into ChatGPT, source code, or the website. In the same PowerShell window used to launch Uvicorn, set:

```powershell
$env:FLOODLENS_TWILIO_ACCOUNT_SID = Read-Host "Twilio Account SID"
$secureTwilioToken = Read-Host "Twilio Auth Token" -AsSecureString
$env:FLOODLENS_TWILIO_AUTH_TOKEN = [System.Net.NetworkCredential]::new("", $secureTwilioToken).Password
$env:FLOODLENS_TWILIO_FROM = Read-Host "Approved Twilio sender ID"
$env:FLOODLENS_SMS_TO = Read-Host "Administrator mobile number(s), E.164; separate multiple numbers with commas"
```

Existing SMTP and administrator environment variables must also be present in this backend session. These settings last only for that PowerShell session.

## Install

Extract the ZIP directly into `C:\Users\Dell\FloodLensAI`, so the `FloodLens_AI_v0.8.0` folder is inside the project root. Stop the backend with Ctrl+C before installing, then run:

```powershell
cd C:\Users\Dell\FloodLensAI
Set-ExecutionPolicy -Scope Process Bypass -Force
.\FloodLens_AI_v0.8.0\Install-FloodLens-v0.8.0.ps1
```

The installer backs up the current backend and Admin dashboard, copies the overlay, validates Python syntax and runs the actual website production build. It restores the previous two files if validation/build fails. It does not replace SQLite databases or uploads.

After installation, configure the Twilio environment variables above in the backend PowerShell session, then restart:

```powershell
cd C:\Users\Dell\FloodLensAI\backend
.\.venv\Scripts\python.exe -m uvicorn main:app --host 0.0.0.0 --port 8000
```

Keep that window open. The database migrations run automatically at startup.

## Verify

1. Open `http://localhost:5173/admin` and sign in.
2. Open the Early-warning engine / notification section.
3. Confirm SMS shows CONFIGURED only after all credentials and recipient numbers validate.
4. Use **Send test SMS** only after the sender ID and recipient are approved and you understand provider charges.
5. A successful API request appears as `SUBMITTED`. This means accepted by Twilio, not confirmed delivered to the phone.
6. CRITICAL alerts queue one SMS per configured recipient. ELEVATED alerts remain email-only.
7. Review combined email/SMS notification history and retry timing.

## Safety and operational notes

- This release sends one-way SMS. Inbound replies, STOP/HELP processing and delivery receipt webhooks are not included.
- SMS recipient numbers must be E.164 (`+` followed by country code and digits).
- Keep the recipient list small to control cost and avoid alert fatigue.
- SMS is queued only for CRITICAL levels. ELEVATED remains email-only.
- SMS retry delays use the existing bounded schedule; maximum five attempts per outbox item.
- `SUBMITTED` is not handset delivery confirmation.
- All alert content is based on community-submitted reports and is not an official warning, measured water level or hydrological forecast. Maintain human review and follow official local guidance.

## Developer-side offline tests

The package includes `test_v08_sms.py`. It uses a temporary SQLite database and a mocked Twilio HTTP response; it does not contact Twilio or send paid SMS. To run it from the extracted package folder with the backend virtual environment active:

```powershell
cd C:\Users\Dell\FloodLensAI\FloodLens_AI_v0.8.0
..\backend\.venv\Scripts\python.exe .\test_v08_sms.py
```

The installer does not run this test file; it validates backend syntax and the user's actual website production build.
