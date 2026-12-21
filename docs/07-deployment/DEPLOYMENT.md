# Deployment Guide

## Overview

This guide covers deploying the Raghvi backend and distributing the Android app.

> **Current production**: the backend runs on **Render** (free Docker web service, auto-deploys
> `main`) with **Neon** Postgres + pgvector. Follow [RENDER.md](RENDER.md) for that setup.
> The Kubernetes and Compose sections below are a reference for moving to a larger setup later;
> nothing in the repo deploys them today.

---

## Prerequisites

### Infrastructure

- **Container Orchestration**: Kubernetes (recommended) or Docker Swarm / single-server Docker Compose
- **Database**: Managed PostgreSQL (AWS RDS, Google Cloud SQL, Azure Database, Neon, Supabase)
- **Object Storage**: AWS S3 / GCS / Azure Blob (for voice samples)
- **Secrets Management**: AWS Secrets Manager / GCP Secret Manager / HashiCorp Vault / Doppler
- **CDN/Load Balancer**: Cloudflare / AWS ALB / GCP Load Balancer / Nginx
- **Monitoring**: Prometheus + Grafana / Datadog / New Relic / Sentry
- **CI/CD**: GitHub Actions (existing) → deploy to staging/production

### External Services

| Service | Purpose | Required For |
|---------|---------|--------------|
| PostgreSQL + pgvector | Primary database, memory vectors | All features |
| Gemini | Replies, request understanding, embeddings | Chat (required) |
| Other AI providers | Fallback replies | Optional |
| Google Cloud OAuth client | Per-user Gmail and Calendar | Mail, calendar, meetings |
| Firebase Cloud Messaging | Push notifications | Reminders, briefings |
| Brevo | Transactional email (password reset) | Account emails |
| Stripe / Razorpay / Google Play | Payments, subscriptions | Premium |
| Voice providers | TTS, cloning (`edge_tts` needs no key) | Premium voices |
| AWS S3 | Voice sample storage | Voice cloning |

Redis is not used today: rate limiting and the background scheduler run inside the app.

---

## Environment Configuration

### Environment Variables

Every setting, with defaults and notes, is in [backend/.env.example](../../backend/.env.example)
(it mirrors `backend/app/core/config.py`). The minimum for a working deployment:

```env
DATABASE_URL=postgresql://user:pass@host/raghvi?sslmode=require   # coerced to asyncpg
JWT_SECRET_KEY=<32+ char random string>
GEMINI_API_KEY=...
AI_PROVIDER=gemini
GEMINI_MODEL=gemini-flash-latest
REQUEST_UNDERSTANDING_MODEL=gemini-flash-lite-latest
```

Add these for the features you use: `GOOGLE_OAUTH_CLIENT_ID` / `_SECRET` / `_REDIRECT_URI`
(mail and calendar), `FCM_PROJECT_ID` + `FCM_CREDENTIALS_PATH` (push), `BREVO_API_KEY` +
`EMAIL_FROM` (password reset emails), payment keys for your `PAYMENT_PROVIDER`, `CORS_ALLOW_ORIGINS`
(web clients only), `SENTRY_DSN`. An empty key turns its feature off; the app still boots.

**Google OAuth publishing status:** while the OAuth consent screen is in "Testing", Google expires
every connected account's access after 7 days. Publish the app ("In production") and have users
reconnect once. Gmail scopes also need Google's verification before a public launch; until then
users see an "unverified app" warning and the app is limited to 100 users.

### Secrets Management

**Never commit secrets to git.** Use:

- **Local**: `.env` files (gitignored)
- **CI/CD**: GitHub Actions Secrets / Repository Environments
- **Production**: AWS Secrets Manager / GCP Secret Manager / Vault
- **Kubernetes**: Sealed Secrets / External Secrets Operator

---

## Docker Image

### Build

```bash
docker build -t raghvi-backend ./backend
```

### What the image does (`backend/Dockerfile`, `backend/entrypoint.sh`)

- Multi-stage build on `python:3.13-slim`; dependencies installed with `uv sync --locked --no-dev`.
- Runs as a non-root `app` user and exposes port `8000`.
- On start, `entrypoint.sh` runs `alembic upgrade head`, seeds subscription plans, then starts
  `uvicorn app.main:app` (one worker; the in-process scheduler expects a single instance).

---

## Database Migrations

### Run Migrations

Migrations run automatically when the container starts (`entrypoint.sh`). To run them by hand
against a database:

```bash
cd backend
DATABASE_URL=... uv run alembic upgrade head
```

### Migration Strategy

- **Backward compatible**: Add columns with defaults, never drop columns in same release
- **Test in staging**: Run migrations against staging DB copy first
- **Rollback plan**: Keep `alembic downgrade -1` tested

---

## Kubernetes Deployment (reference for later)

> Not used today. If you run more than one replica, turn the scheduler on in only one of them
> (`SCHEDULER_ENABLED=false` elsewhere), or move background work to a separate worker.

### Namespace

```yaml
apiVersion: v1
kind: Namespace
metadata:
  name: raghvi
  labels:
    name: raghvi
```

### ConfigMap

```yaml
apiVersion: v1
kind: ConfigMap
metadata:
  name: raghvi-config
  namespace: raghvi
data:
  AI_PROVIDER: "gemini"
  VOICE_PROVIDER_PRIORITY: "elevenlabs,cartesia,deepgram,coqui_xtts"
  LOG_LEVEL: "info"
  ENVIRONMENT: "production"
```

### Secret

```yaml
apiVersion: v1
kind: Secret
metadata:
  name: raghvi-secrets
  namespace: raghvi
type: Opaque
stringData:
  DATABASE_URL: "postgresql+asyncpg://..."
  JWT_SECRET_KEY: "..."
  OPENAI_API_KEY: "..."
  GEMINI_API_KEY: "..."
  STRIPE_API_KEY: "..."
  STRIPE_WEBHOOK_SECRET: "..."
  AWS_ACCESS_KEY_ID: "..."
  AWS_SECRET_ACCESS_KEY: "..."
  SENTRY_DSN: "..."
```

### Deployment

```yaml
apiVersion: apps/v1
kind: Deployment
metadata:
  name: raghvi-backend
  namespace: raghvi
spec:
  replicas: 3
  selector:
    matchLabels:
      app: raghvi-backend
  template:
    metadata:
      labels:
        app: raghvi-backend
    spec:
      containers:
      - name: backend
        image: ghcr.io/your-org/raghvi-backend:v1.2.3
        ports:
        - containerPort: 8000
        envFrom:
        - configMapRef:
            name: raghvi-config
        - secretRef:
            name: raghvi-secrets
        resources:
          requests:
            memory: "512Mi"
            cpu: "250m"
          limits:
            memory: "1Gi"
            cpu: "1000m"
        livenessProbe:
          httpGet:
            path: /health
            port: 8000
          initialDelaySeconds: 10
          periodSeconds: 30
        readinessProbe:
          httpGet:
            path: /ready
            port: 8000
          initialDelaySeconds: 5
          periodSeconds: 10
      # Init container for migrations
      initContainers:
      - name: migrate
        image: ghcr.io/your-org/raghvi-backend:v1.2.3
        command: ["uv", "run", "alembic", "upgrade", "head"]
        envFrom:
        - configMapRef:
            name: raghvi-config
        - secretRef:
            name: raghvi-secrets
```

### Service

```yaml
apiVersion: v1
kind: Service
metadata:
  name: raghvi-backend
  namespace: raghvi
spec:
  selector:
    app: raghvi-backend
  ports:
  - port: 80
    targetPort: 8000
  type: ClusterIP
```

### Ingress

```yaml
apiVersion: networking.k8s.io/v1
kind: Ingress
metadata:
  name: raghvi-backend
  namespace: raghvi
  annotations:
    cert-manager.io/cluster-issuer: letsencrypt-prod
    nginx.ingress.kubernetes.io/proxy-body-size: "20m"
spec:
  tls:
  - hosts:
    - api.raghvi.example.com
    secretName: raghvi-tls
  rules:
  - host: api.raghvi.example.com
    http:
      paths:
      - path: /
        pathType: Prefix
        backend:
          service:
            name: raghvi-backend
            port:
              number: 80
```

### Horizontal Pod Autoscaler

```yaml
apiVersion: autoscaling/v2
kind: HorizontalPodAutoscaler
metadata:
  name: raghvi-backend-hpa
  namespace: raghvi
spec:
  scaleTargetRef:
    apiVersion: apps/v1
    kind: Deployment
    name: raghvi-backend
  minReplicas: 3
  maxReplicas: 20
  metrics:
  - type: Resource
    resource:
      name: cpu
      target:
        type: Utilization
        averageUtilization: 70
  - type: Resource
    resource:
      name: memory
      target:
        type: Utilization
        averageUtilization: 80
```

---

## Docker Compose (Single Server / Staging)

```yaml
# compose.prod.yml
version: '3.8'

services:
  backend:
    image: ghcr.io/your-org/raghvi-backend:v1.2.3
    restart: unless-stopped
    env_file:
      - .env.prod
    ports:
      - "8000:8000"
    depends_on:
      redis:
        condition: service_healthy
    healthcheck:
      test: ["CMD", "curl", "-f", "http://localhost:8000/health"]
      interval: 30s
      timeout: 5s
      retries: 3

  redis:
    image: redis:7-alpine
    restart: unless-stopped
    command: redis-server --appendonly yes --requirepass ${REDIS_PASSWORD}
    volumes:
      - redis_data:/data
    healthcheck:
      test: ["CMD", "redis-cli", "--raw", "incr", "ping"]
      interval: 5s
      timeout: 3s
      retries: 5

  nginx:
    image: nginx:alpine
    restart: unless-stopped
    ports:
      - "80:80"
      - "443:443"
    volumes:
      - ./nginx.conf:/etc/nginx/nginx.conf:ro
      - ./certbot/conf:/etc/letsencrypt:ro
    depends_on:
      - backend

volumes:
  redis_data:
```

---

## Database Setup (Managed PostgreSQL)

### Recommended Configuration

| Parameter | Value | Notes |
|-----------|-------|-------|
| Version | PostgreSQL 16+ | |
| Instance Class | db.t3.medium (start) | Scale based on load |
| Storage | 100 GB GP3, auto-scale | |
| Multi-AZ | Yes (production) | High availability |
| Backup Retention | 30 days | Point-in-time recovery |
| Performance Insights | Enabled | Query analysis |
| Parameter Group | Custom | See below |

### Custom Parameters

```ini
max_connections = 200
shared_buffers = 256MB
effective_cache_size = 1GB
work_mem = 4MB
maintenance_work_mem = 64MB
random_page_cost = 1.1
effective_io_concurrency = 200
max_worker_processes = 8
max_parallel_workers_per_gather = 4
max_parallel_workers = 8
```

### Extensions

```sql
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";
CREATE EXTENSION IF NOT EXISTS pg_trgm;  -- For future full-text search
-- CREATE EXTENSION IF NOT EXISTS vector;  -- For pgvector (future)
```

---

## Payment Configuration (Stripe shown; Razorpay and Google Play work the same way)

### Products & Prices

The plan catalog is seeded on every start by `backend/scripts/seed_subscriptions.py`:

| Plan id | Name | Price (display) | Sold through |
|---------|------|-----------------|--------------|
| `free` | Free | ₹0 | — |
| `premium_monthly` | Raghvi Premium (Monthly) | ₹299 | Google Play `raghvi_premium_monthly` |
| `premium_annual` | Raghvi Premium (Annual) | ₹2999 | Google Play `raghvi_premium_annual` |

The Play Console is the source of truth for what users are charged. The older USD tiers
(`pro`, `premium`, `platinum`) are deactivated by the seed. For Stripe or Razorpay, create matching
products in their dashboards and map them (`RAZORPAY_PLAN_IDS`, `PAYMENT_PROVIDER_CONFIG`).

**Razorpay**: Test and Live mode have separate keys, plans and webhooks. `RAZORPAY_PLAN_IDS` must
hold plans created in the same mode (and account) as `RAZORPAY_KEY_ID`; otherwise checkout fails and
the logs show "The ID provided is invalid or could not be found". To list the plans a key can see
(curl asks for the secret):

```bash
curl -u <RAZORPAY_KEY_ID> https://api.razorpay.com/v1/plans
```

### Webhook Endpoint

```
URL: https://raghvi-backend.onrender.com/webhooks/stripe   (Razorpay: /webhooks/razorpay, Google Play RTDN: /webhooks/google_play)
Events:
  - checkout.session.completed
  - customer.subscription.created
  - customer.subscription.updated
  - customer.subscription.deleted
  - invoice.payment_failed
  - invoice.payment_succeeded
```

### Google Play Notifications

Play sends renewals, cancellations and expiries through Cloud Pub/Sub. The backend accepts them only
with a Google-signed identity token from your own subscription:

1. In Google Cloud, create a Pub/Sub topic and give
   `google-play-developer-notifications@system.gserviceaccount.com` the Pub/Sub Publisher role on it.
2. Create a service account for the push (it needs no other roles).
3. Create a **push** subscription on the topic to
   `https://raghvi-backend.onrender.com/webhooks/google_play`, turn on **Enable authentication**,
   choose that service account, and set the audience to the same URL.
4. On Render set `GOOGLE_PLAY_RTDN_SERVICE_ACCOUNT` (its email) and `GOOGLE_PLAY_RTDN_AUDIENCE`
   (the URL).
5. In Play Console → Monetization setup, enter the topic name and send a test notification.

### Test Mode

Use Stripe test keys for staging:
- `sk_test_...` / `pk_test_...`
- Webhook: your test deployment's `/webhooks/stripe`

---

## CI/CD Pipeline

### What runs today

| Workflow | What it does |
|----------|--------------|
| `.github/workflows/backend-ci.yml` | Ruff lint and format; tests on PostgreSQL after Alembic migrations (≥70% coverage); Docker build and start; Gitleaks secret scan; Bandit and pip-audit |
| `.github/workflows/android-ci.yml` | Android build and unit tests |
| `.github/workflows/keep-warm.yml` | Pings the Render `/health` URL so the free instance doesn't sleep |

Pull requests to `main` need every check green before merging. Render auto-deploys `main` after
the merge (`autoDeploy: true` in `render.yaml`); there is no separate deploy workflow.

---

## Android App Distribution

### Build Release

```bash
cd android
./gradlew bundleRelease
# Output: app/build/outputs/bundle/release/app-release.aab
```

### Google Play Internal Testing

1. Upload `.aab` to Play Console → Internal Testing
2. Add testers via email list
3. Testers get invite link to install

### Direct APK (Development)

```bash
./gradlew assembleRelease
# Output: app/build/outputs/apk/release/app-release.apk
```

### App Configuration

The backend URL is `BASE_URL` in `android/app/build.gradle.kts`:

```kotlin
buildConfigField("String", "BASE_URL", "\"https://raghvi-backend.onrender.com/\"")
// Emulator against a local backend: "http://10.0.2.2:8000/"
```

---

## Post-Deployment Verification

### Health Checks

```bash
# Backend health
curl https://raghvi-backend.onrender.com/health
curl https://raghvi-backend.onrender.com/ready

# API smoke test
curl -X POST https://raghvi-backend.onrender.com/auth/login \
  -H "Content-Type: application/json" \
  -d '{"username":"<user>","password":"<password>"}'

# Voice synthesis
curl -X POST https://raghvi-backend.onrender.com/voices/synthesize \
  -H "Authorization: Bearer <token>" \
  -F "text=Hello world"
```

### Monitoring Dashboards

- **Latency**: p50, p95, p99 for `/chat/send` and `/chat/live-gemini-voice/stream`
- **Request understanding**: how often it falls back to the parsers (log line
  "understanding failed (...); using the parsers") — a rise usually means a Gemini quota limit
- **Error Rate**: 5xx by endpoint
- **AI Provider Failover Rate**: Chain attempts per request
- **Voice Synthesis Latency**: Per provider
- **Database**: Connections, query latency, replication lag
- **Payments**: Webhook success rate per provider, subscription events

---

## Rollback Procedure

**Render (current)**: Dashboard → raghvi-backend → Events → pick the last good deploy →
"Rollback to this deploy", or revert the commit on `main`. If the bad release included a migration,
check that the old code works with the new schema before rolling back, or downgrade the migration
first.

```bash
# Kubernetes
kubectl rollout undo deployment/raghvi-backend -n raghvi

# Docker Compose
docker compose -f compose.prod.yml pull  # Previous tag
docker compose -f compose.prod.yml up -d

# Database (if migration caused issue)
uv run alembic downgrade -1
```

---

## Security Checklist

- [ ] All secrets in secret manager (not env vars in repo)
- [ ] TLS 1.2+ enforced (HSTS, secure headers)
- [ ] CORS restricted to known origins
- [ ] Rate limiting on (`RATE_LIMIT_ENABLED=true`, per IP)
- [ ] Payment webhook verification for every enabled provider
- [ ] S3 bucket: private, no public access
- [ ] Database: SSL required, no public access
- [ ] Sentry/APM configured for error tracking
- [ ] Dependency scanning (Dependabot/Snyk)
- [ ] Container image scanning (Trivy/Snyk)