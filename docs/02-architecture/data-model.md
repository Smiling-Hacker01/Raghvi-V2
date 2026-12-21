# Data Model

## Entity Relationship Diagram

Core tables only; every table is defined below.

```
┌─────────────────┐       ┌─────────────────┐       ┌─────────────────┐
│      User       │       │  Conversation   │       │    Message      │
├─────────────────┤       ├─────────────────┤       ├─────────────────┤
│ id (PK)         │◄──────│ id (PK)         │◄──────│ id (PK)         │
│ username (UQ)   │       │ user_id (FK,UQ) │       │ conversation_id │
│ email (UQ)      │       │ title           │       │ (FK)            │
│ password_hash   │       │ created_at      │       │ role            │
│ name            │       │ updated_at      │       │ content         │
│ phone           │       └─────────────────┘       │ tokens_used     │
│ preferences     │                                 │ created_at      │
│ created_at      │                                 └─────────────────┘
│ updated_at      │
└─────────────────┘
        │
        │ 1:N
        ▼
┌─────────────────┐       ┌─────────────────┐       ┌─────────────────┐
│  RefreshToken   │       │     Memory      │       │      Task       │
├─────────────────┤       ├─────────────────┤       ├─────────────────┤
│ id (PK)         │       │ id (PK)         │       │ id (PK)         │
│ user_id (FK)    │       │ user_id (FK)    │       │ user_id (FK)    │
│ token_hash      │       │ content         │       │ title           │
│ expires_at      │       │ is_sensitive    │       │ description     │
│ revoked_at      │       │ is_encrypted    │       │ priority        │
│ created_at      │       │ approved_at     │       │ due_date        │
└─────────────────┘       │ created_at      │       │ status          │
                          │ updated_at      │       │ tags            │
                          │ deleted_at      │       │ auto_extracted  │
                          └─────────────────┘       │ completed_at    │
                                    │              │ created_at      │
                                    │ 1:N          │ updated_at      │
                                    ▼              │ deleted_at      │
                          ┌─────────────────┐       └─────────────────┘
                          │   Reminder      │                   │
                          ├─────────────────┤                   │ 1:N
                          │ id (PK)         │                   ▼
                          │ task_id (FK)    │       ┌─────────────────┐
                          │ user_id (FK)    │       │   Subscription  │
                          │ reminder_time   │       ├─────────────────┤
                          │ reminder_type   │       │ id (PK)         │
                          │ sent            │       │ user_id (FK,UQ) │
                          │ sent_at         │       │ plan_id (FK)    │
                          │ created_at      │       │ started_at      │
                          └─────────────────┘       │ expires_at      │
                                                    │ is_active       │
                                                    │ auto_renew      │
                                                    │ stripe_sub_id   │
                                                    │ stripe_cust_id  │
                                                    │ created_at      │
                                                    │ updated_at      │
                                                    └─────────────────┘
                                                              │
                                                              │ N:1
                                                              ▼
                                                    ┌─────────────────┐
                                                    │SubscriptionPlan │
                                                    ├─────────────────┤
                                                    │ id (PK)         │
                                                    │ name            │
                                                    │ description     │
                                                    │ price_usd       │
                                                    │ billing_cycle   │
                                                    │ max_custom_voices│
                                                    │ supported_langs │
                                                    │ daily_msg_limit │
                                                    │ priority_support│
                                                    │ family_slots    │
                                                    │ is_active       │
                                                    └─────────────────┘
                                                              ▲
                                                              │ 1:N
                                                              │
                                                    ┌─────────────────┐
                                                    │    UserVoice    │
                                                    ├─────────────────┤
                                                    │ id (PK)         │
                                                    │ user_id (FK)    │
                                                    │ voice_type      │
                                                    │ voice_id        │
                                                    │ voice_name      │
                                                    │ provider        │
                                                    │ languages       │
                                                    │ sub_plan_id(FK) │
                                                    │ expires_at      │
                                                    │ expires_w_sub   │
                                                    │ audio_sample_url│
                                                    │ is_default      │
                                                    │ is_active       │
                                                    │ deleted_at      │
                                                    │ created_at      │
                                                    │ updated_at      │
                                                    └─────────────────┘
                                                              ▲
                                                              │ 1:N
                                                              │
                                                    ┌─────────────────┐
                                                    │  SystemVoice    │
                                                    ├─────────────────┤
                                                    │ id (PK)         │
                                                    │ voice_name      │
                                                    │ provider        │
                                                    │ language        │
                                                    │ quality_score   │
                                                    │ is_active       │
                                                    └─────────────────┘
```

---

## Table Definitions

Generated from the SQLAlchemy models (`backend/app/models/`) for PostgreSQL, so they match the
code. Foreign keys are enforced in code rather than in the schema for most user-owned tables.
Migrations also create `ix_memory_embedding`, an HNSW index (`vector_cosine_ops`) on
`memories.embedding`, and enable the `vector` extension.

### How the newer tables fit together

- `users` 1:N `connected_accounts` 1:N `communication_items` (emails, WhatsApp messages)
- `users` 1:N `action_proposals` (what Raghvi proposed and what happened)
- `users` 1:N `device_tokens`, `background_jobs`, `meeting_notes`, `password_reset_tokens`
- `user_subscriptions` / `payment_transactions` / `webhook_events` record payments from every
  provider

### action_proposals

Actions Raghvi proposes (meetings, email replies, calendar changes, WhatsApp drafts) and their outcome; executed meetings keep `meet_link`, `when`, `title`, `attendees` in `parameters`.

```sql
CREATE TABLE action_proposals (
    id UUID NOT NULL,
    user_id VARCHAR(36) NOT NULL,
    action_type VARCHAR(50) NOT NULL,
    parameters JSON NOT NULL,
    status VARCHAR(30) NOT NULL,
    description VARCHAR(255),
    expires_at TIMESTAMP WITHOUT TIME ZONE NOT NULL,
    confirmed_at TIMESTAMP WITHOUT TIME ZONE,
    created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL,
    PRIMARY KEY (id)
);
CREATE INDEX ix_action_proposals_user_id ON action_proposals (user_id);
```

### background_jobs

Durable job queue (memory/task extraction) with retries.

```sql
CREATE TABLE background_jobs (
    id UUID NOT NULL,
    user_id VARCHAR(36),
    job_type VARCHAR(50) NOT NULL,
    payload JSON NOT NULL,
    status VARCHAR(20) NOT NULL,
    attempts INTEGER NOT NULL,
    max_attempts INTEGER NOT NULL,
    last_error TEXT,
    created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL,
    updated_at TIMESTAMP WITHOUT TIME ZONE NOT NULL,
    PRIMARY KEY (id)
);
CREATE INDEX ix_background_job_status ON background_jobs (status);
CREATE INDEX ix_background_jobs_user_id ON background_jobs (user_id);
```

### communication_items

Synced emails and WhatsApp messages captured from notifications.

```sql
CREATE TABLE communication_items (
    id UUID NOT NULL,
    user_id VARCHAR(36) NOT NULL,
    channel VARCHAR(20) NOT NULL,
    sender VARCHAR(150) NOT NULL,
    sender_name VARCHAR(100) NOT NULL,
    recipient VARCHAR(150) NOT NULL,
    subject VARCHAR(255),
    body TEXT NOT NULL,
    thread_id VARCHAR(100),
    account_id UUID,
    account_label VARCHAR(100),
    is_read BOOLEAN NOT NULL,
    received_at TIMESTAMP WITHOUT TIME ZONE NOT NULL,
    created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL,
    PRIMARY KEY (id)
);
CREATE INDEX ix_comm_user_account ON communication_items (user_id, account_id);
CREATE INDEX ix_comm_user_channel_read ON communication_items (user_id, channel, is_read);
CREATE INDEX ix_comm_user_sender ON communication_items (user_id, sender_name);
CREATE INDEX ix_communication_items_account_id ON communication_items (account_id);
CREATE INDEX ix_communication_items_thread_id ON communication_items (thread_id);
CREATE INDEX ix_communication_items_user_id ON communication_items (user_id);
```

### connected_accounts

Per-user connected accounts (Google OAuth for Gmail/Calendar, IMAP); tokens encrypted.

```sql
CREATE TABLE connected_accounts (
    id UUID NOT NULL,
    user_id VARCHAR(36) NOT NULL,
    account_type VARCHAR(20) NOT NULL,
    provider VARCHAR(50) NOT NULL,
    account_label VARCHAR(100) NOT NULL,
    identifier VARCHAR(150) NOT NULL,
    encrypted_credentials TEXT,
    is_primary BOOLEAN NOT NULL,
    is_active BOOLEAN NOT NULL,
    needs_reauth BOOLEAN DEFAULT false NOT NULL,
    sync_interval_minutes INTEGER NOT NULL,
    last_synced_at TIMESTAMP WITHOUT TIME ZONE,
    created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL,
    updated_at TIMESTAMP WITHOUT TIME ZONE NOT NULL,
    PRIMARY KEY (id)
);
CREATE INDEX ix_conn_user_active ON connected_accounts (user_id, is_active);
CREATE INDEX ix_conn_user_label ON connected_accounts (user_id, account_label);
CREATE INDEX ix_conn_user_type ON connected_accounts (user_id, account_type);
CREATE INDEX ix_connected_accounts_user_id ON connected_accounts (user_id);
```

### conversations

One conversation per user.

```sql
CREATE TABLE conversations (
    id VARCHAR(36) NOT NULL,
    user_id VARCHAR(36) NOT NULL,
    title VARCHAR(255),
    created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL,
    updated_at TIMESTAMP WITHOUT TIME ZONE NOT NULL,
    PRIMARY KEY (id)
);
CREATE UNIQUE INDEX ix_conversations_user_id ON conversations (user_id);
```

### creator_profile

Singleton (`id = "1"`) facts about Raghvi's creator; no family names or social handles are stored.

```sql
CREATE TABLE creator_profile (
    id VARCHAR(1) NOT NULL,
    name VARCHAR(100) NOT NULL,
    family_lineage TEXT,
    birthplace VARCHAR(100) NOT NULL,
    ancestral_roots VARCHAR(100) NOT NULL,
    hometown VARCHAR(100) NOT NULL,
    education_background TEXT,
    graduation_year VARCHAR(4) NOT NULL,
    graduation_degree VARCHAR(100) NOT NULL,
    personality TEXT,
    hobbies TEXT,
    dreams TEXT,
    linkedin_url VARCHAR(500),
    github_url VARCHAR(500),
    twitter_url VARCHAR(500),
    raghvi_name_origin TEXT,
    creation_purpose TEXT,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL,
    last_sync_social TIMESTAMP WITH TIME ZONE,
    PRIMARY KEY (id)
);
```

### device_tokens

FCM tokens for push notifications.

```sql
CREATE TABLE device_tokens (
    id UUID NOT NULL,
    user_id VARCHAR(36) NOT NULL,
    token VARCHAR(512) NOT NULL,
    platform VARCHAR(20) NOT NULL,
    created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL,
    last_seen_at TIMESTAMP WITHOUT TIME ZONE NOT NULL,
    PRIMARY KEY (id),
    UNIQUE (token)
);
CREATE INDEX ix_device_token_user ON device_tokens (user_id);
CREATE INDEX ix_device_tokens_user_id ON device_tokens (user_id);
```

### meeting_notes

Meeting notes saved by the user.

```sql
CREATE TABLE meeting_notes (
    id UUID NOT NULL,
    user_id VARCHAR(36) NOT NULL,
    title VARCHAR(200) NOT NULL,
    meeting_date TIMESTAMP WITHOUT TIME ZONE NOT NULL,
    duration_seconds INTEGER NOT NULL,
    raw_transcript TEXT NOT NULL,
    summary TEXT NOT NULL,
    key_decisions JSON NOT NULL,
    discussion_points JSON NOT NULL,
    action_items JSON NOT NULL,
    confidence_score FLOAT NOT NULL,
    uncertainty_notes VARCHAR(500),
    created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL,
    updated_at TIMESTAMP WITHOUT TIME ZONE NOT NULL,
    deleted_at TIMESTAMP WITHOUT TIME ZONE,
    PRIMARY KEY (id)
);
CREATE INDEX ix_meeting_notes_user_date ON meeting_notes (user_id, meeting_date);
CREATE INDEX ix_meeting_notes_user_deleted ON meeting_notes (user_id, deleted_at);
CREATE INDEX ix_meeting_notes_user_id ON meeting_notes (user_id);
```

### memories

Long-term memories with sensitivity, approval, soft delete and a 768-dim pgvector `embedding`.

```sql
CREATE TABLE memories (
    id UUID NOT NULL,
    user_id VARCHAR(36) NOT NULL,
    content TEXT NOT NULL,
    is_sensitive BOOLEAN NOT NULL,
    is_encrypted BOOLEAN NOT NULL,
    approved_at TIMESTAMP WITHOUT TIME ZONE,
    created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL,
    updated_at TIMESTAMP WITHOUT TIME ZONE NOT NULL,
    deleted_at TIMESTAMP WITHOUT TIME ZONE,
    embedding VECTOR(768),
    PRIMARY KEY (id)
);
CREATE INDEX ix_memories_user_id ON memories (user_id);
CREATE INDEX ix_memory_created_desc ON memories (user_id, created_at);
CREATE INDEX ix_memory_user_approved ON memories (user_id, approved_at);
CREATE INDEX ix_memory_user_sensitive ON memories (user_id, is_sensitive);
```

### messages

Chat messages (user and assistant).

```sql
CREATE TABLE messages (
    id VARCHAR(36) NOT NULL,
    conversation_id VARCHAR(36) NOT NULL,
    role VARCHAR(20) NOT NULL,
    content TEXT NOT NULL,
    tokens_used INTEGER,
    created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL,
    PRIMARY KEY (id),
    FOREIGN KEY(conversation_id) REFERENCES conversations (id) ON DELETE CASCADE
);
CREATE INDEX ix_messages_conversation_id ON messages (conversation_id);
CREATE INDEX ix_messages_created_at ON messages (created_at);
```

### password_reset_tokens

One-time password reset codes (hashed).

```sql
CREATE TABLE password_reset_tokens (
    id VARCHAR(36) NOT NULL,
    user_id VARCHAR(36) NOT NULL,
    code_hash VARCHAR(64) NOT NULL,
    expires_at TIMESTAMP WITH TIME ZONE NOT NULL,
    used_at TIMESTAMP WITH TIME ZONE,
    attempts INTEGER NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    PRIMARY KEY (id),
    FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE
);
CREATE INDEX ix_password_reset_tokens_code_hash ON password_reset_tokens (code_hash);
CREATE INDEX ix_password_reset_tokens_user_id ON password_reset_tokens (user_id);
```

### payment_transactions

Payments recorded from provider webhooks and purchase verification.

```sql
CREATE TABLE payment_transactions (
    id VARCHAR(36) NOT NULL,
    user_id VARCHAR(36) NOT NULL,
    provider_name VARCHAR(50) NOT NULL,
    provider_payment_id VARCHAR(100) NOT NULL,
    provider_subscription_id VARCHAR(100),
    amount FLOAT NOT NULL,
    currency VARCHAR(10) NOT NULL,
    status VARCHAR(50) NOT NULL,
    created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL,
    updated_at TIMESTAMP WITHOUT TIME ZONE NOT NULL,
    PRIMARY KEY (id),
    FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE
);
CREATE INDEX ix_payment_transactions_provider_name ON payment_transactions (provider_name);
CREATE UNIQUE INDEX ix_payment_transactions_provider_payment_id ON payment_transactions (provider_payment_id);
CREATE INDEX ix_payment_transactions_provider_subscription_id ON payment_transactions (provider_subscription_id);
CREATE INDEX ix_payment_transactions_status ON payment_transactions (status);
CREATE INDEX ix_payment_transactions_user_id ON payment_transactions (user_id);
```

### refresh_tokens

Hashed refresh tokens; `rotated_at` tells rotation apart from logout.

```sql
CREATE TABLE refresh_tokens (
    id VARCHAR(36) NOT NULL,
    user_id VARCHAR(36) NOT NULL,
    token_hash VARCHAR(64) NOT NULL,
    expires_at TIMESTAMP WITH TIME ZONE NOT NULL,
    revoked_at TIMESTAMP WITH TIME ZONE,
    rotated_at TIMESTAMP WITH TIME ZONE,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    PRIMARY KEY (id),
    FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE
);
CREATE UNIQUE INDEX ix_refresh_tokens_token_hash ON refresh_tokens (token_hash);
CREATE INDEX ix_refresh_tokens_user_id ON refresh_tokens (user_id);
```

### reminders

Reminders for tasks, dispatched by the scheduler.

```sql
CREATE TABLE reminders (
    id UUID NOT NULL,
    task_id UUID NOT NULL,
    user_id VARCHAR(36) NOT NULL,
    reminder_type VARCHAR(20),
    reminder_time TIMESTAMP WITHOUT TIME ZONE NOT NULL,
    sent BOOLEAN,
    sent_at TIMESTAMP WITHOUT TIME ZONE,
    created_at TIMESTAMP WITHOUT TIME ZONE,
    PRIMARY KEY (id)
);
CREATE INDEX ix_reminder_time ON reminders (reminder_time);
CREATE INDEX ix_reminder_user_sent ON reminders (user_id, sent);
CREATE INDEX ix_reminders_task_id ON reminders (task_id);
CREATE INDEX ix_reminders_user_id ON reminders (user_id);
```

### subscription_plans

Plan catalog (seeded on startup).

```sql
CREATE TABLE subscription_plans (
    id VARCHAR(50) NOT NULL,
    name VARCHAR(100) NOT NULL,
    description VARCHAR(500),
    price_usd FLOAT NOT NULL,
    billing_cycle VARCHAR(20) NOT NULL,
    max_custom_voices INTEGER NOT NULL,
    supported_languages VARCHAR(500) NOT NULL,
    system_voices_available BOOLEAN NOT NULL,
    daily_message_limit INTEGER,
    priority_support BOOLEAN NOT NULL,
    family_sharing_slots INTEGER NOT NULL,
    play_product_id VARCHAR(100),
    price_inr FLOAT,
    is_active BOOLEAN NOT NULL,
    created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL,
    updated_at TIMESTAMP WITHOUT TIME ZONE NOT NULL,
    PRIMARY KEY (id)
);
```

### system_voices

Built-in voices.

```sql
CREATE TABLE system_voices (
    id VARCHAR(50) NOT NULL,
    voice_name VARCHAR(200) NOT NULL,
    voice_id VARCHAR(500) NOT NULL,
    provider VARCHAR(50) NOT NULL,
    language VARCHAR(10) NOT NULL,
    quality_score FLOAT,
    is_active BOOLEAN NOT NULL,
    created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL,
    PRIMARY KEY (id)
);
CREATE INDEX ix_system_voices_language ON system_voices (language);
```

### tasks

User tasks, manual or extracted from chat.

```sql
CREATE TABLE tasks (
    id UUID NOT NULL,
    user_id VARCHAR(36) NOT NULL,
    title VARCHAR(500) NOT NULL,
    description TEXT,
    status VARCHAR(20) NOT NULL,
    priority VARCHAR(20) NOT NULL,
    created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL,
    updated_at TIMESTAMP WITHOUT TIME ZONE NOT NULL,
    due_date TIMESTAMP WITHOUT TIME ZONE,
    completed_at TIMESTAMP WITHOUT TIME ZONE,
    tags VARCHAR(500),
    auto_extracted BOOLEAN NOT NULL,
    deleted_at TIMESTAMP WITHOUT TIME ZONE,
    PRIMARY KEY (id)
);
CREATE INDEX ix_task_due_date ON tasks (user_id, due_date);
CREATE INDEX ix_task_user_priority ON tasks (user_id, priority);
CREATE INDEX ix_task_user_status ON tasks (user_id, status);
CREATE INDEX ix_tasks_user_id ON tasks (user_id);
```

### user_subscriptions

A user's plan and its provider identifiers.

```sql
CREATE TABLE user_subscriptions (
    id UUID NOT NULL,
    user_id VARCHAR(36) NOT NULL,
    plan_id VARCHAR(50) NOT NULL,
    started_at TIMESTAMP WITHOUT TIME ZONE NOT NULL,
    expires_at TIMESTAMP WITHOUT TIME ZONE NOT NULL,
    renewed_at TIMESTAMP WITHOUT TIME ZONE,
    is_active BOOLEAN NOT NULL,
    provider_name VARCHAR(50),
    provider_subscription_id VARCHAR(100),
    provider_customer_id VARCHAR(100),
    last_provider_payment_id VARCHAR(100),
    stripe_subscription_id VARCHAR(100),
    stripe_customer_id VARCHAR(100),
    auto_renew BOOLEAN NOT NULL,
    created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL,
    updated_at TIMESTAMP WITHOUT TIME ZONE NOT NULL,
    deleted_at TIMESTAMP WITHOUT TIME ZONE,
    PRIMARY KEY (id)
);
CREATE INDEX ix_user_sub_active ON user_subscriptions (user_id, is_active);
CREATE INDEX ix_user_sub_expires ON user_subscriptions (user_id, expires_at);
CREATE INDEX ix_user_sub_provider_subscription ON user_subscriptions (provider_name, provider_subscription_id);
CREATE UNIQUE INDEX ix_user_subscriptions_user_id ON user_subscriptions (user_id);
```

### user_voices

Users' cloned or chosen voices.

```sql
CREATE TABLE user_voices (
    id UUID NOT NULL,
    user_id VARCHAR(36) NOT NULL,
    voice_type VARCHAR(20) NOT NULL,
    voice_id VARCHAR(500) NOT NULL,
    voice_name VARCHAR(200) NOT NULL,
    provider VARCHAR(50) NOT NULL,
    languages VARCHAR(100) NOT NULL,
    is_active BOOLEAN NOT NULL,
    is_default BOOLEAN NOT NULL,
    subscription_plan_id VARCHAR(50),
    expires_with_subscription BOOLEAN NOT NULL,
    expires_at TIMESTAMP WITHOUT TIME ZONE,
    audio_sample_url VARCHAR(500),
    audio_sample_duration INTEGER,
    created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL,
    deleted_at TIMESTAMP WITHOUT TIME ZONE,
    PRIMARY KEY (id)
);
CREATE INDEX ix_user_voice_active ON user_voices (user_id, is_active);
CREATE INDEX ix_user_voice_expires ON user_voices (user_id, expires_at);
CREATE INDEX ix_user_voices_user_id ON user_voices (user_id);
```

### users

Accounts, profile, timezone and preferences.

```sql
CREATE TABLE users (
    id VARCHAR(36) NOT NULL,
    username VARCHAR(64) NOT NULL,
    email VARCHAR(255) NOT NULL,
    password_hash VARCHAR(255) NOT NULL,
    name VARCHAR(120),
    phone VARCHAR(32),
    preferences JSON NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    PRIMARY KEY (id)
);
CREATE UNIQUE INDEX ix_users_email ON users (email);
CREATE UNIQUE INDEX ix_users_username ON users (username);
```

### webhook_events

Processed payment webhook ids, for idempotency.

```sql
CREATE TABLE webhook_events (
    id VARCHAR(36) NOT NULL,
    provider_name VARCHAR(50) NOT NULL,
    event_id VARCHAR(100) NOT NULL,
    event_type VARCHAR(100) NOT NULL,
    payload JSON NOT NULL,
    processed BOOLEAN NOT NULL,
    processed_at TIMESTAMP WITHOUT TIME ZONE,
    error_message VARCHAR(500),
    created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL,
    PRIMARY KEY (id)
);
CREATE UNIQUE INDEX ix_webhook_events_event_id ON webhook_events (event_id);
CREATE INDEX ix_webhook_events_processed ON webhook_events (processed);
CREATE INDEX ix_webhook_events_provider_name ON webhook_events (provider_name);
```

---

## Key Design Decisions

### UUID vs String(36) IDs

| Table | ID Type | Reason |
|-------|---------|--------|
| users | UUID (native) | Primary entity, SQLAlchemy `Uuid(as_uuid=True)` |
| conversations | CHAR(36) | JWT extracts `user_id` as string; avoids bind processor issues |
| messages | CHAR(36) | Same as conversations |
| memories | UUID (native) | Independent, no JWT coupling |
| tasks | UUID (native) | Independent |
| refresh_tokens | UUID (native) | Independent |

**Note**: Conversation/Message use `String(36)` for JWT compatibility. Future sprint will unify to native UUID.

### Soft Deletes

All user-data tables use `deleted_at TIMESTAMP` for soft deletes:
- Queries filter `WHERE deleted_at IS NULL`
- Hard delete only via admin/account deletion workflow
- Enables recovery and audit trail

### Timestamps

- All `created_at`/`updated_at` use timezone-naive UTC (`datetime.now(UTC).replace(tzinfo=None)`)
- Compatible with PostgreSQL `TIMESTAMP WITHOUT TIME ZONE`
- Avoids Python 3.12+ `datetime.utcnow()` deprecation

### JSONB for Preferences

- `users.preferences`: Flexible key-value for user settings
- No schema migration needed for new preference keys

---

## Migration History

| # | Revision | Description |
|---|----------|-------------|
| 1 | `39b25b96c42a` | Init |
| 2 | `7c2d492c2a4f` | Add auth tables |
| 3 | `defaf42c39c7` | Create conversations and messages tables |
| 4 | `b5faaa39919b` | Add unique constraint on conversations user_id |
| 5 | `45baa27d1453` | Create memories table |
| 6 | `12f10a85d09e` | Create creator profile table |
| 7 | `1e0df95b33b6` | Create tasks table |
| 8 | `8e2ddcc87da0` | Create reminders table |
| 9 | `8af8727cf82a` | Create subscription and voice tables |
| 10 | `b25e23833241` | Add subscription plans and user subscriptions tables |
| 11 | `d6a7f90b1c42` | Add provider-agnostic payment identifiers to subscriptions |
| 12 | `e7f1a2b3c4d5` | Add connected_accounts, communication_items, action_proposals, and meeting_notes tables |
| 13 | `f3a9c1b7d2e4` | Add pgvector embedding column + ANN index to memories |
| 14 | `c7e2a4f8b1d3` | Add device_tokens table for push notification registration |
| 15 | `a4e8c2f0d7b9` | Add background_jobs table (durable deferred-work queue) |
| 16 | `b8f3c1a9e021` | Add password reset tokens |
| 17 | `c3b9e5a1f204` | Add Google Play Billing fields to subscription plans |
| 18 | `a4d2e8c6f913` | Add refresh_tokens.rotated_at to tell refresh rotation apart from logout |
| 19 | `b7e3c9d1a2f6` | Drop the creator's family names and Instagram from creator_profile |
| 20 | `d5f1b8a3c7e2` | Add needs_reauth to connected_accounts |

---

## Query Patterns

### Common Access Patterns

| Query | Index Used |
|-------|------------|
| Get user by username/email | `ix_users_username`, `ix_users_email` |
| Get conversation by user | `ix_conversations_user_id` (UNIQUE `user_id`) |
| Get recent messages | `ix_messages_conversation_id`, `ix_messages_created_at` |
| Get approved / pending memories | `ix_memory_user_approved`, `ix_memory_user_sensitive` |
| Find memories by meaning | `ix_memory_embedding` (HNSW, cosine) |
| Get active tasks | `ix_task_user_status`, `ix_task_due_date` |
| Get due reminders | `ix_reminder_time`, `ix_reminder_user_sent` |
| Get active subscription | `ix_user_sub_active` |
| Read inbox / WhatsApp | `ix_comm_user_channel_read`, `ix_comm_user_sender` |
| Active connected accounts | `ix_conn_user_active` |
| Pending background jobs | `ix_background_job_status` |

---

## Related ADRs

- [ADR-001: Memory Strategy](../03-decisions/ADR-001-memory-strategy.md)
- [ADR-004: Data Storage & Retrieval](../03-decisions/ADR-004-data-storage-and-retrieval.md)
- [ADR-005: Authentication & Authorization](../03-decisions/ADR-005-Authentication-Authorization-privacy.md)
- [ADR-012: Data Retention & Lifecycle](../03-decisions/ADR-012-data-retention-deletion-export-and-life-cycle.md)