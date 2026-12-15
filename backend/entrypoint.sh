#!/usr/bin/env sh
# Apply database migrations, then start the API server. Schema is owned by
# Alembic (not the app), so it must be up to date before the server accepts traffic.
set -e

echo "Applying database migrations (alembic upgrade head)..."
alembic upgrade head

# Seed/refresh the subscription catalog (idempotent upsert). Non-fatal: a seeding
# error must not stop the API from serving traffic.
echo "Seeding subscription plans..."
python -m scripts.seed_subscriptions || echo "WARN: subscription seeding skipped/failed"

echo "Starting Raghvi backend..."
exec uvicorn app.main:app --host 0.0.0.0 --port 8000
