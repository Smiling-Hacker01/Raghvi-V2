# Deploying Raghvi to Render

The repo ships a Render Blueprint (`render.yaml`) that provisions the backend and a
managed PostgreSQL in one step. The Dockerized backend already runs schema migrations
on deploy, so there is nothing to run by hand.

## One-time setup

1. Push `render.yaml` to the repo (it lives at the repo root).
2. In the Render dashboard: **New → Blueprint**, connect this GitHub repo, and pick the
   branch (`main`). Render reads `render.yaml` and creates:
   - **raghvi-postgres** — managed PostgreSQL.
   - **raghvi-backend** — the Docker web service (built from `backend/Dockerfile`),
     with `DATABASE_URL` wired from the database and `JWT_SECRET_KEY` auto-generated.
3. Set the secret env vars (listed as `sync: false` in `render.yaml`) under the service's
   **Environment** tab: at minimum `GEMINI_API_KEY`. Add Stripe / AWS / Google OAuth keys
   only for the features you use.
4. **FCM (push):** add the service-account JSON as a **Secret File** (Environment →
   Secret Files), then set `FCM_CREDENTIALS_PATH` to that file's mount path and
   `FCM_PROJECT_ID` to your project id. Leave both unset to run without push.

## How deploys work

- On every push to the deploy branch, Render rebuilds the image.
- **`preDeployCommand: alembic upgrade head`** runs migrations once, before the new
  version receives traffic (so schema changes land safely, with no per-instance races).
- Health is polled at **`/health`**; `/ready` additionally checks the database.
- Logs are structured JSON (set `LOG_JSON=false` for plain logs). Metrics are at `/metrics`.

## Notes

- **Free tier** is fine for testing but web instances spin down when idle and the free
  database expires after 90 days — move both to a paid plan (`starter`+ / `basic`+) for
  production.
- `DATABASE_URL` from Render is a bare `postgresql://` URL; the app coerces it to the
  `asyncpg` driver automatically, so no manual editing is needed.
- Point the Android release build's `BASE_URL` at the service URL
  (e.g. `https://raghvi-backend.onrender.com/`).
