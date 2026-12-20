# Deploying Raghvi to Render (free tier)

This is the zero-cost, no-credit-card deployment: the backend runs as a Docker web
service on **Render free**, the database is **Neon** free Postgres (persistent and
pgvector-capable), and a **keep-warm pinger** stops the web service from sleeping.
The Dockerized backend runs schema migrations on deploy, so there is nothing to run
by hand.

- **Render free web service** — spins down after ~15 min idle; the keep-warm pinger
  below prevents that. 750 instance-hours/month covers one always-on service.
- **Neon free Postgres** — persistent (does not expire), supports the `vector`
  extension we need for semantic memory. Kept separate from Render so the data
  survives redeploys and the 90-day Render-DB limit never applies.

## 1. Create the Neon database

1. Sign up at [neon.tech](https://neon.tech) (no card). Create a project and a
   database named `raghvi`.
2. Enable pgvector once, from the Neon SQL editor:
   ```sql
   CREATE EXTENSION IF NOT EXISTS vector;
   ```
   (Our Alembic migration also runs this, but enabling it up front avoids a
   first-deploy permission surprise.)
3. Copy the **pooled** connection string (Neon → Connection Details → "Pooled
   connection"). It looks like:
   ```
   postgresql://user:pass@ep-xxx-pooler.region.aws.neon.tech/raghvi?sslmode=require
   ```
   Use the pooled host so many short-lived connections don't exhaust Postgres.

## 2. Deploy the backend on Render

1. In the Render dashboard: **New → Blueprint**, connect this GitHub repo, pick the
   deploy branch. Render reads `render.yaml` and creates **raghvi-backend** (the
   Docker web service built from `backend/Dockerfile`) with `JWT_SECRET_KEY`
   auto-generated.
2. Set the secret env vars (listed as `sync: false` in `render.yaml`) under the
   service's **Environment** tab:
   - `DATABASE_URL` — the Neon pooled connection string from step 1. The app coerces
     the bare `postgresql://` URL to the `asyncpg` driver automatically.
   - `GEMINI_API_KEY` — required (replies, request understanding, embeddings).
   - `GOOGLE_OAUTH_CLIENT_ID`, `GOOGLE_OAUTH_CLIENT_SECRET`, `GOOGLE_OAUTH_REDIRECT_URI`
     (`https://<service>.onrender.com/connected-accounts/oauth/google/callback`) — for Gmail and
     Calendar.
   - Payment, AWS and voice-provider keys — only for the features you use.
   - Not in `render.yaml`, add them by hand when needed: `GEMINI_MODEL` (production uses
     `gemini-flash-latest`), `REQUEST_UNDERSTANDING_MODEL` (defaults to
     `gemini-flash-lite-latest`), `BREVO_API_KEY` + `EMAIL_FROM` (password-reset emails; Render
     free blocks SMTP), `MEETING_TIMEZONE` (defaults to `Asia/Kolkata`).
   Every variable is explained in `backend/.env.example`.
3. **FCM (push):** add the service-account JSON as a **Secret File** (Environment →
   Secret Files), then set `FCM_CREDENTIALS_PATH` to that file's mount path and
   `FCM_PROJECT_ID` to your project id. Leave both unset to run without push.

## 3. Keep the service warm (free)

Render free web services sleep after ~15 min idle. Two options, both $0:

- **Built-in (recommended, zero setup):** the `keep-warm` GitHub Actions workflow
  (`.github/workflows/keep-warm.yml`) pings `/health` every 10 minutes. Add a
  repository **variable** `RENDER_HEALTH_URL` (Settings → Secrets and variables →
  Actions → Variables) set to `https://<your-service>.onrender.com/health`. If the
  variable is unset the job no-ops.
- **More reliable interval:** GitHub's scheduled runs can be delayed or dropped under
  load. For a firmer cadence, create a free job at [cron-job.org](https://cron-job.org)
  that GETs the same `/health` URL every 10 minutes. Use either option, not both.

## How deploys work

- On every push to the deploy branch (`main`), Render rebuilds the image. Merge only when CI is
  green: Render does not wait for GitHub checks.
- **Migrations** run from `backend/entrypoint.sh` (`alembic upgrade head`) on container
  startup, before uvicorn serves traffic. (Render's `preDeployCommand` is paid-tier
  only, so the free plan relies on the entrypoint.)
- Health is polled at **`/health`**; `/ready` additionally checks the database.
- Logs are structured JSON (set `LOG_JSON=false` for plain logs). Metrics are at `/metrics`.

## Notes

- This free setup is good for a personal deployment and small user counts. When you
  outgrow it, move the Render service to `starter`+ (removes spin-down, lifts the
  keep-warm need) and Neon to a paid branch for more storage/compute.
- Point the Android release build's `BASE_URL` at the service URL
  (e.g. `https://raghvi-backend.onrender.com/`).
