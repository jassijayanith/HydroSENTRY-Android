# HYDROSENTRY backend security and test notes

## Required administrator configuration

Set all three variables in the backend runtime environment:

- `FLOODLENS_ADMIN_USERNAME`
- `FLOODLENS_ADMIN_PASSWORD`
- `FLOODLENS_SECRET_KEY`

The API deliberately does not fall back to a built-in administrator username. If any variable is missing, administrator login returns HTTP 503 rather than using a predictable default.

Use a unique, long password and a randomly generated secret key. Keep these values in the deployment platform's secret manager or environment configuration; never commit them to Git, a `.env` file tracked by Git, source code, screenshots, or logs. If a credential was previously exposed, rotate it.

## Administrator login throttling

The login endpoint now records failed attempts in SQLite. Five failed attempts from the same client IP within a 15-minute window trigger a 15-minute lockout. While locked, the API returns HTTP 429 and a `Retry-After` header. A successful login clears the corresponding failure record.

The IP identifier is HMAC-hashed with `FLOODLENS_SECRET_KEY` before storage; raw client IP addresses are not stored in this table. The limiter is persistent across application restarts and uses a SQLite write transaction when updating attempts.

If the API is deployed behind a reverse proxy, configure the ASGI server's trusted-proxy settings narrowly for that proxy. Do not blindly trust arbitrary `X-Forwarded-For` headers. The limiter uses the client address supplied by the ASGI connection.

This is an application-level control, not a replacement for a reverse-proxy/WAF rate limit, HTTPS, monitoring, or strong credentials.

## Backend tests

From the repository root:

```powershell
python -m pip install -r backend/requirements-test.txt
python -m pytest backend/tests -q
```

The tests use a temporary SQLite database and temporary upload directory. They do not access or reset the developer's local production database.

GitHub Actions runs the backend test suite when backend files change on the production hardening branch or in a pull request to `main`.

## Current scope and remaining work

This change adds persistent administrator login throttling and tests for report validation, idempotent retries, authentication, and protected admin routes. It does not yet constitute a production security certification. HTTPS deployment, CORS review for the actual production domain, database backup/restore drills, upload-serving policy, and offline queue recovery testing remain release gates.


## SQLite backup, verification, and restore

Run these commands from the `backend` directory. The utility uses SQLite's online backup API so the snapshot is transactionally consistent; it then runs `PRAGMA integrity_check` against the backup. It refuses to overwrite an existing backup file.

Create a timestamped backup:

```powershell
python .\db_maintenance.py backup
```

Choose an explicit backup path:

```powershell
python .\db_maintenance.py backup --output .\backups\before-maintenance.db
```

Verify a backup before relying on it:

```powershell
python .\db_maintenance.py verify --input .\backups\before-maintenance.db
```

Restore a verified backup:

```powershell
# Stop the HYDROSENTRY API process first.
python .\db_maintenance.py restore --input .\backups\before-maintenance.db
```

When restoring over an existing database, the utility first creates a separately named `*.pre-restore-*.db` backup of the current database. It verifies the incoming backup and staged restore before replacing the destination. Keep the API stopped during restore; do not copy or replace the live database while the application is writing to it.

Backups contain personal and operational report data. Store them outside the Git repository in access-controlled storage, encrypt them at rest and in transit, restrict access, and define a retention policy. A local backup on the same disk is not disaster recovery; maintain a protected off-device/off-site copy. Periodically perform a restore drill into a separate test location. Never commit database backups, SQLite sidecar files, or uploaded report photos.

## Migration and restore test coverage

The automated tests verify that:
- repeated database initialization is safe and preserves existing report rows;
- a legacy schema receives the currently defined additive columns without losing report or notification records;
- a backup can be created and passes SQLite integrity checking;
- existing backup files are not overwritten;
- restore preserves the pre-restore database and installs the verified backup;
- a corrupt backup is rejected without changing the destination database.

These are automated temporary-database tests, not a substitute for a deployment-specific restore drill and confirmation that uploaded photos referenced by report records are also backed up.
