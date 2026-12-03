# HYDROSENTRY on Vercel (free-tier deployment)

This deployment keeps the existing React/Vite website, FastAPI backend, Neon PostgreSQL database, and Cloudflare R2 photo storage. It uses two Vercel projects from the same GitHub repository; no Render service is required.

## Important serverless differences

- Vercel runs FastAPI as request-driven Python Functions, not as an always-on Uvicorn server.
- The continuous intelligence/email monitor is intentionally disabled when `VERCEL=1`. Do not rely on an in-process infinite loop for scheduled alerts or daily digests. Those need a separately scheduled invocation/worker before being treated as dependable.
- Persistent report data must stay in Neon; uploaded photos must stay in Cloudflare R2. Do not rely on the function's local filesystem.
- Vercel's default function request-body limit is 4.5 MB. The current API validates images up to 5 MB, so photos near the application limit may be rejected by the platform before FastAPI receives them. Keep uploads below the platform limit or implement direct-to-R2 uploads before promising the full 5 MB limit.
- The local Hugging Face image model is not part of the lightweight runtime requirements. Configure the optional Roboflow provider and its server-side key if image inference is needed; otherwise reports still save and image AI may remain unavailable.
- The Vercel Hobby plan is intended for personal, non-commercial use. Confirm that this fits the project's use before using it for a public institutional service.

## 1. Deploy the API project

In Vercel, import `jassijayanith/HydroSENTRY-Android` and create a project named `hydrosentry-api`.

Project settings:
- Root Directory: `backend`
- Framework Preset: Other (or let Vercel detect FastAPI)
- Build Command: leave default / empty
- Output Directory: leave default / empty
- Install Command: `pip install -r requirements.txt`
- Production Branch: `cloud-deployment`

The `main.py` file is the FastAPI entrypoint and `requirements.txt` contains the lightweight API dependencies. Vercel detects the FastAPI app automatically.

Set these Production environment variables in Vercel (do not put secrets in GitHub):
- `VERCEL=1`
- `DATABASE_URL`: the rotated Neon PostgreSQL connection string (use the pooled connection string)
- `FLOODLENS_SECRET_KEY`: a newly generated long random secret
- `FLOODLENS_ADMIN_USERNAME`: your chosen admin username
- `FLOODLENS_ADMIN_PASSWORD`: a strong unique admin password
- `HYDROSENTRY_CORS_ORIGINS`: the exact website URL, e.g. `https://hydrosentry-web.vercel.app`
- `HYDROSENTRY_REQUIRE_R2=true`
- `R2_ACCOUNT_ID`
- `R2_ACCESS_KEY_ID`
- `R2_SECRET_ACCESS_KEY`
- `R2_BUCKET_NAME`
- `R2_PUBLIC_BASE_URL`: public R2 custom-domain base URL, without a trailing slash

Optional image inference:
- `HYDROSENTRY_IMAGE_PROVIDER=roboflow`
- `ROBOFLOW_API_KEY`
- `ROBOFLOW_WORKSPACE`
- `ROBOFLOW_WORKFLOW_ID`

Do not set `HYDROSENTRY_IMAGE_PROVIDER=local` expecting the large Hugging Face model to be available in the small runtime dependencies.

Deploy the API and copy its production origin, e.g. `https://hydrosentry-api.vercel.app`. Test:
- `/`
- `/api/health`

## 2. Deploy the website project

Create a second Vercel project from the same repository named `hydrosentry-web`.

Project settings:
- Root Directory: `HYDROSENTRY_UPLOAD/website`
- Framework Preset: Vite
- Build Command: `npm run build`
- Output Directory: `dist`
- Production Branch: `cloud-deployment`

Set the Production environment variable:
- `VITE_API_URL`: the API origin copied from step 1, without a trailing slash.

Deploy the website. Copy its production origin and add that exact origin to `HYDROSENTRY_CORS_ORIGINS` in the API project, then redeploy the API.

## 3. Android app

In GitHub repository Settings → Secrets and variables → Actions → Variables, set:
- Name: `HYDROSENTRY_API_URL`
- Value: the HTTPS API origin from step 1.

Then run the existing `HYDROSENTRY Android APK Build` workflow on `cloud-deployment`.

## 4. Existing data

The Neon project already has the 12 HYDROSENTRY tables created. No local SQLite data or existing photos have been migrated. If you need existing local records, migrate them from the original SQLite database using the read-only migration script after verifying the Neon database contents. Copy any existing photo files to R2 separately, preserving their filenames.

## 5. Verification checklist

1. `GET /api/health` returns healthy and database connected.
2. Submit one test report from the website and confirm it appears in the Neon `reports` table.
3. Submit one small test photo and confirm the object exists in R2 and the report's photo URL opens.
4. Sign in to the admin dashboard and test report review.
5. Build the Android APK with the HTTPS API URL and submit a test report.

This is a demonstration/pilot deployment, not a safety-critical emergency-warning system. Official flood warnings and emergency response must continue through authorized channels.
