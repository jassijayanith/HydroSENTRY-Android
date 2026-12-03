# HYDROSENTRY Android

Expo React Native application for community flood reporting.

## GitHub Actions build

The workflow at .github/workflows/android-build.yml builds a debug APK and an unsigned release AAB from HYDROSENTRY_ANDROID_UPLOAD. Run it from Actions -> HYDROSENTRY Android Build -> Run workflow, or push a change to this app folder.

The APK is for device testing. The AAB is an unsigned test artifact and is not ready for Google Play. A protected release keystore and Gradle signing configuration are required for publishing.

## Backend URL

Set the repository Actions variable HYDROSENTRY_API_URL to your backend base URL. The manual workflow input api_url can override the default.

A laptop LAN URL (for example http://192.168.43.92:8000) works only when the phone can reach the laptop on the same network and the FastAPI server is running with --host 0.0.0.0. It will not work outside that LAN. For public use, deploy the API behind HTTPS and set HYDROSENTRY_API_URL to that address.

This development build permits cleartext HTTP for LAN testing. Disable cleartext traffic and use HTTPS for production distribution.

## Security

Do not commit .env files, databases, real report data, passwords, tokens, or Android signing keys.


## Cloud deployment

See [DEPLOYMENT_FREE.md](DEPLOYMENT_FREE.md) for the Render + Neon + Cloudflare R2 + Vercel deployment guide, environment variables, and the read-only SQLite-to-PostgreSQL migration procedure. SQLite remains the default for local development; PostgreSQL is enabled by setting `DATABASE_URL`.
