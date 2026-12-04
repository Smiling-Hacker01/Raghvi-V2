# ---- Builder stage ----
FROM python:3.13-slim AS builder

# Install uv (single static binary, no pip bootstrap needed)
# Pinned to a specific version, never :latest, for reproducible builds
COPY --from=ghcr.io/astral-sh/uv:0.11.26 /uv /usr/local/bin/uv

WORKDIR /app

# Copy only dependency manifests first for better layer caching
COPY pyproject.toml uv.lock ./

# --locked: verify uv.lock actually matches pyproject.toml and FAIL if not
# (stricter than --frozen, which would silently use a stale lockfile as-is)
# --no-dev: exclude dev-only tools (ruff, pytest, httpx) from the runtime image
RUN uv sync --locked --no-dev --no-install-project

# Now copy the actual application code and install it
COPY app ./app
COPY alembic ./alembic
COPY alembic.ini ./alembic.ini
RUN uv sync --locked --no-dev

# ---- Runtime stage ----
FROM python:3.13-slim AS runtime

# Copy uv from builder (needed for running scripts)
COPY --from=builder /usr/local/bin/uv /usr/local/bin/uv

# Create an unprivileged user to run the app (never run as root)
RUN groupadd --system app && useradd --system --gid app --no-create-home app

WORKDIR /app

# Copy the virtual environment and app code from the builder stage
COPY --from=builder /app/.venv /app/.venv
COPY --from=builder /app/app /app/app
COPY --from=builder /app/alembic /app/alembic
COPY --from=builder /app/alembic.ini /app/alembic.ini

# Copy scripts directory for migrations and seeding
COPY scripts ./scripts

# Entrypoint applies migrations then starts the server
COPY entrypoint.sh ./entrypoint.sh
RUN chmod +x ./entrypoint.sh

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

USER app

EXPOSE 8000

CMD ["./entrypoint.sh"]