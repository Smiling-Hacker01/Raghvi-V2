# Operations Guide

## Overview

Day-to-day operational procedures for running Raghvi in production.

> **Current setup**: one Render web service (Docker, free tier, auto-deploys `main`) and a Neon
> Postgres database with pgvector — see [RENDER.md](../07-deployment/RENDER.md). Logs are in the
> Render dashboard (JSON when `LOG_JSON=true`), errors in Sentry when `SENTRY_DSN` is set, and
> Prometheus metrics at `/metrics`. There is no Redis or Kubernetes today; sections that mention
> them describe a larger future setup.

---

## Monitoring & Alerting

### Key Metrics to Monitor

| Category | Metrics | Alert Thresholds |
|----------|---------|------------------|
| **API Health** | Request rate, latency (p50/p95/p99), error rate (5xx) | Error rate > 1%, p99 > 5s |
| **AI Providers** | Chain attempts per request, provider success/fail rates | Fallback rate > 30%, all providers failing |
| **Voice** | Synthesis latency, provider failover rate, S3 upload errors | Latency > 10s, S3 errors > 5/min |
| **Database** | Connections, query latency, replication lag, deadlocks | Connections > 80% pool, lag > 30s |
| **Request understanding** | Share of turns falling back to the parsers ("understanding failed (...); using the parsers" in logs) | Sustained rise (usually a Gemini quota) |
| **Integrations** | Email sync failures (logged per account id), Google token refresh errors | Repeated failures for an account |
| **Background jobs** | Scheduler running, job queue backlog, reminder dispatch | Jobs not draining |
| **Payments** | Webhook success rate per provider, subscription events | Webhook failures > 0 |
| **Business** | Active users, messages/day, voice synth/day, subscription conversions | N/A (trend monitoring) |

### Dashboards

- **Render dashboard**: Deploys, logs, CPU/memory, health checks
- **Neon console**: Database size, connections, query stats
- **Sentry** (optional): Error tracking
- **Google AI Studio / Cloud console**: Gemini usage and quota
- **Payment dashboards** (Play Console, Stripe, Razorpay): Revenue, subscriptions, failed payments

### Alert Channels

| Severity | Channel | Response Time |
|----------|---------|---------------|
| Critical (P0) | PagerDuty → SMS + Call | 5 min |
| High (P1) | Slack #alerts + Email | 15 min |
| Medium (P2) | Slack #alerts | 1 hour |
| Low (P3) | Daily digest | 24 hours |

---

## Incident Response

### Severity Definitions

| Level | Definition | Examples |
|-------|------------|----------|
| **SEV-0** | Complete outage, data loss | DB down, all AI providers down, data corruption |
| **SEV-1** | Major feature broken | Chat not working, voice synthesis failing, auth broken |
| **SEV-2** | Degraded performance | High latency, intermittent errors, single provider down |
| **SEV-3** | Minor issue | Non-critical bug, cosmetic issue, docs error |

### Runbooks

#### SEV-0: Database Unavailable

1. Check cloud provider status page
2. Verify connection pooling not exhausted
3. Check for long-running queries: `SELECT * FROM pg_stat_activity WHERE state = 'active'`
4. Failover to replica (if configured)
5. Scale up DB instance if CPU/memory saturated
6. Post-incident: Review connection pool settings, add read replica

#### SEV-1: All AI Providers Failing

1. Check each provider status page
2. Verify API keys not rotated/expired
3. Check network connectivity (egress firewall)
4. Review recent deployments for config changes
5. Temporary: Increase timeouts, reduce `max_tokens`
6. Post-incident: Add more fallback providers, improve circuit breaker

#### SEV-1: Voice Synthesis Failing

1. Check voice provider status pages
2. Verify API keys and quotas
3. Check S3 accessibility for voice samples
4. Fallback: Disable voice features via feature flag
5. Post-incident: Add more voice providers, cache synthesized audio

#### SEV-1: Gemini Quota Exhausted (429)

Symptoms: replies come from fallback providers, commands are understood only by the parsers, logs
show `ClientError 429` / `RESOURCE_EXHAUSTED`.

1. Check which model's quota ran out (the 429 body names the quota and model). Free tier limits are
   per model and per day; replies (`GEMINI_MODEL`) and understanding
   (`REQUEST_UNDERSTANDING_MODEL`) count separately.
2. Chat keeps working: fallbacks answer and the parsers handle commands. Confirm at least one
   fallback key (Groq, OpenRouter, ...) is set.
3. Short term: point `REQUEST_UNDERSTANDING_MODEL` or `GEMINI_MODEL` at a model with quota left,
   or set `REQUEST_UNDERSTANDING_ENABLED=false`.
4. Lasting fix: a paid Gemini tier or a separate key/project.

#### SEV-2: Mail or Calendar Not Working for a User

1. Ask whether Raghvi told them to connect in Settings — that means no active Google account.
2. Logs: email sync failures are logged with the account id. "Google access revoked for account"
   means Google ended our access: that account stops syncing, the user gets one notification, and
   reconnecting in Settings → Connected accounts starts it again. If it happens about 7 days after
   connecting, the Google OAuth app is still in "Testing" (see DEPLOYMENT.md).
3. Check `GOOGLE_OAUTH_CLIENT_ID` / `_SECRET` / `_REDIRECT_URI` match the Google Cloud console.
4. Raghvi syncs the inbox when asked about mail (at most every 2 minutes) and in the background
   every `EMAIL_SYNC_SECONDS`.

#### SEV-2: High Latency on `/chat/send`

1. Check AI provider latency (each provider logs response time)
2. Check DB query performance (slow query log)
3. Check memory retrieval (pgvector search; the TF-IDF fallback runs when embeddings fail)
4. Check request understanding time (~2 s normally; capped by `REQUEST_UNDERSTANDING_TIMEOUT_SECONDS`)
5. Move Render to a paid instance if CPU-bound (one instance: the scheduler runs in-process)

#### SEV-2: Payment Webhook Failures

1. Check the provider's dashboard (Stripe → Webhooks, Razorpay, Play Console RTDN) for failed deliveries
2. Verify webhook secret matches. `503` and "webhook secret is not configured" in the logs mean
   `RAZORPAY_WEBHOOK_SECRET` / `STRIPE_WEBHOOK_SECRET` is empty: set it, then let the provider retry.
   For Google Play, check `GOOGLE_PLAY_RTDN_SERVICE_ACCOUNT` and `GOOGLE_PLAY_RTDN_AUDIENCE`
3. Check backend logs for unhandled event types
4. Replay failed events from Stripe Dashboard
5. Post-incident: Add idempotency keys, improve error handling

---

## Routine Operations

### Daily

- [ ] Review error rates and latency dashboards
- [ ] Check failed payment webhooks (replay if needed)
- [ ] Verify backup completed successfully
- [ ] Check disk space on all nodes
- [ ] Review Sentry for new error patterns

### Weekly

- [ ] Rotate API keys (quarterly for AI providers, monthly for Stripe)
- [ ] Review slow query log, add indexes if needed
- [ ] Update dependencies (security patches)
- [ ] Review subscription metrics (churn, conversion)
- [ ] Clean up old voice samples (orphaned S3 objects)

### Monthly

- [ ] Database vacuum/analyze (autovacuum should handle)
- [ ] Review and update dependency versions
- [ ] Capacity planning: project 3-month growth
- [ ] Security scan: container images, dependencies
- [ ] Disaster recovery drill (restore from backup)

---

## Database Operations

### Backup

```bash
# Automated via managed PG (daily snapshots, 30-day retention)
# Manual backup before major changes:
pg_dump -h <host> -U <user> -d raghvi > backup_$(date +%Y%m%d).sql
```

### Restore

```bash
# Point-in-time recovery (managed PG)
# Or manual:
psql -h <host> -U <user> -d raghvi < backup_20260820.sql
```

### Common Queries

```sql
-- Active connections
SELECT count(*) FROM pg_stat_activity WHERE datname = 'raghvi';

-- Long-running queries
SELECT pid, now() - pg_stat_activity.query_start AS duration, query
FROM pg_stat_activity
WHERE (now() - pg_stat_activity.query_start) > interval '30 seconds';

-- Table sizes
SELECT schemaname, tablename, pg_size_pretty(pg_total_relation_size(schemaname||'.'||tablename)) AS size
FROM pg_tables WHERE schemaname = 'public' ORDER BY size DESC;

-- Index usage
SELECT * FROM pg_stat_user_indexes WHERE relname IN ('messages', 'memories', 'tasks');
```

### Migration Safety

```bash
# Before deploying migration:
# 1. Test on staging with production data copy
# 2. Verify backward compatibility (old code works with new schema)
# 3. Have rollback plan: alembic downgrade -1

# During deployment:
# 1. Run migration via init container or pre-deploy step
# 2. Verify migration completed: alembic current
# 3. Deploy application
```

---

## Scaling Operations

### Horizontal Scaling (Backend)

```bash
# Kubernetes HPA handles automatically based on CPU/memory
# Manual scale:
kubectl scale deployment raghvi-backend --replicas=10 -n raghvi

# Check HPA status:
kubectl get hpa raghvi-backend-hpa -n raghvi
```

### Vertical Scaling (Database)

```bash
# AWS RDS: Modify instance class (requires reboot)
# Or: Enable storage autoscaling
# Read replicas for read-heavy workloads (chat history, memory retrieval)
```

### Redis Scaling (not used today)

```bash
# Cluster mode for > 50GB data
# Or: Increase instance size
# Monitor: used_memory, connected_clients, keyspace_hits/misses
```

---

## Security Operations

### Secret Rotation

| Secret | Frequency | Process |
|--------|-----------|---------|
| JWT_SECRET_KEY | Only on leak | Set the new key in Render and redeploy. Every user signs in again (refresh tokens are signed with it) **and must reconnect Google**: connected-account tokens are encrypted with a key derived from it |
| AI Provider Keys | Quarterly | Update in Render → Environment; the service restarts |
| Google OAuth client secret | Yearly or on leak | Create a new secret in Google Cloud, update Render; users stay connected |
| Stripe Keys | Monthly | Update in Stripe Dashboard + secret manager |
| Database Password | Quarterly | Update in secret manager, rotate via managed PG |
| S3 Access Keys | Quarterly | Create new, update secret manager, delete old |

### Certificate Management

- **TLS**: Managed by cert-manager (Let's Encrypt), auto-renews 30 days before expiry
- **Monitor**: `kubectl get certificates -A` for expiry dates

### Access Control

- **Production DB**: No direct access. Use bastion/SSM session manager
- **Kubernetes**: RBAC with least privilege
- **GitHub**: Branch protection, required reviews, signed commits

---

## Log Management

### Log Structure

```json
{
  "timestamp": "2026-08-20T10:30:00.123Z",
  "level": "INFO",
  "logger": "app.services.chat",
  "message": "Chat response generated",
  "user_id": "uuid",
  "provider": "gemini",
  "tokens": 156,
  "latency_ms": 1234
}
```

### Log Retention

| Log Type | Retention | Storage |
|----------|-----------|---------|
| Application | 30 days | CloudWatch / Loki |
| Audit (auth, payments) | 7 years | S3 / CloudWatch |
| Access (nginx) | 90 days | S3 |
| Debug | 7 days | Local / CloudWatch |

### Querying Logs

```bash
# CloudWatch Insights
fields @timestamp, @message, user_id, provider, latency_ms
| filter @logStream like /backend/
| filter provider = "gemini"
| stats avg(latency_ms) by bin(5m)

# Sentry
# Search: "chat" "timeout" "user_id:xxx"
```

---

## Feature Flags

### Current Flags

| Flag | Default | Purpose |
|------|---------|---------|
Switches are plain environment variables (see `backend/.env.example`):

| Variable | Default | Purpose |
|----------|---------|---------|
| `REQUEST_UNDERSTANDING_ENABLED` | true | Gemini understands requests; false = pattern parsers only |
| `SCHEDULER_ENABLED` | true | Reminders, briefings, expiry, email sync, job queue |
| `EMBEDDING_PROVIDER` | gemini | `fake` for offline tests; retrieval falls back to TF-IDF without embeddings |
| `VOICE_PROVIDER_PRIORITY` | edge_tts,... | Which voice providers are tried, in order |
| `RATE_LIMIT_ENABLED` | true | Per-IP rate limiting |
| `SECURITY_HEADERS_ENABLED` | true | Security response headers |
| `LOG_JSON` | true | JSON logs |

### Managing Flags

```bash
# Render: Dashboard → raghvi-backend → Environment → edit → Save (the service restarts)
# Local: edit backend/.env, then restart the backend
```

---

## Cost Optimization

### Monthly Cost Review

| Component | Optimization |
|-----------|--------------|
| AI Providers | Use cheaper fallbacks (Groq, Gemini) as primary; cache responses |
| Voice Providers | Cache synthesized audio in Redis (30 min TTL) |
| Database | Right-size instance, enable read replicas for reads |
| S3 | Lifecycle policy: move old voice samples to Glacier |
| Kubernetes | Spot instances for non-critical workloads |

### AI Cost Controls (per ADR-013)

- Daily message limits per subscription tier
- Token budget per conversation turn
- Prefer cheaper providers in chain order
- Monitor: `tokens_used` in chat responses

---

## Disaster Recovery

### RPO/RTO Targets

| Component | RPO | RTO |
|-----------|-----|-----|
| PostgreSQL | 5 min (PITR) | 30 min |
| Redis | 1 hour (AOF) | 15 min |
| S3 | 0 (versioning) | 5 min |
| Application | N/A (stateless) | 5 min |

### Recovery Procedures

1. **Database**: Point-in-time restore to new instance, update DNS/connection string
2. **Redis**: Restore from AOF/RDB, or rebuild from DB (sessions, cache)
3. **S3**: Cross-region replication enabled, promote replica
4. **Kubernetes**: Re-deploy from Git (GitOps), secrets from secret manager

### Backup Validation

- Quarterly: Full restore to staging environment
- Verify: Data integrity, application functionality, performance

---

## Communication

### Status Page

- **Internal**: Slack #status-updates
- **External**: status.raghvi.example.com (if public)

### Incident Communication Template

```
**Incident**: [SEV-1] Chat unavailable
**Start**: 2026-08-20 14:32 UTC
**Impact**: Users cannot send messages (500 errors)
**Root Cause**: All AI providers returning rate limit errors
**Mitigation**: Increased timeouts, added Groq as primary
**Resolution**: 2026-08-20 14:45 UTC
**Action Items**: 
  - Add more fallback providers
  - Implement request queuing
  - Review provider quotas
```

---

## On-Call

### Rotation

- Primary: 1 week
- Secondary: 1 week (shadow)
- Handoff: Monday 10:00 UTC via Slack

### On-Call Runbook

1. Acknowledge alert within 5 min
2. Assess severity (runbook above)
3. Communicate in #incidents channel
4. Fix or escalate
5. Post-incident review within 48 hours

### Escalation Contacts

| Role | Contact |
|------|---------|
| Engineering Lead | @lead |
| Database Admin | @dba |
| Security | @security |
| Stripe Support | Dashboard → Support |

---

## Useful Commands

```bash
# Render: logs and shell are in the dashboard (Logs / Shell tabs)

# Local stack
docker compose logs -f backend
docker compose exec postgres psql -U raghvi -d raghvi

# Kubernetes (future setup)
kubectl logs -n raghvi -l app=raghvi-backend --tail=100 -f
kubectl exec -it -n raghvi <pod> -- uv run python -c "import app; print('OK')"
kubectl port-forward -n raghvi svc/raghvi-backend 8000:80

# Database
kubectl exec -it -n raghvi postgresql-0 -- psql -U raghvi -d raghvi

# Redis
kubectl exec -it -n raghvi redis-0 -- redis-cli -a $REDIS_PASSWORD

# Stripe CLI (local testing)
stripe listen --forward-to localhost:8000/webhooks/stripe
stripe trigger checkout.session.completed
```