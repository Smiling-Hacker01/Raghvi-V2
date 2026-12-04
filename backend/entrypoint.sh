#!/usr/bin/env sh
# Apply database migrations, then start the API server. Schema is owned by
# Alembic (not the app), so it must be up to date before the server accepts traffic.
set -e

echo "Applying database migrations (alembic upgrade head)..."
alembic upgrade head

echo "Starting Raghvi backend..."
exec uvicorn app.main:app --host 0.0.0.0 --port 8000
