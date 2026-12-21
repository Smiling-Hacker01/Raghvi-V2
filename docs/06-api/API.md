# API Reference

## Base URL

| Environment | URL |
|-------------|-----|
| Local (Docker) | `http://localhost:8000` |
| Local (Android Emulator) | `http://10.0.2.2:8000` |
| Production (Render) | `https://raghvi-backend.onrender.com` |

Endpoints have no version prefix. The running server serves interactive OpenAPI docs at `/docs`;
treat them as the source of truth for exact schemas.

---

## Authentication

### Token Format

```
Authorization: Bearer <access_token>
```

### Token Lifetimes

| Token Type | Lifetime | Storage |
|------------|----------|---------|
| Access Token | 15 minutes (`ACCESS_TOKEN_EXPIRE_MINUTES`) | Client memory |
| Refresh Token | 30 days (`REFRESH_TOKEN_EXPIRE_DAYS`) | Encrypted storage on Android |

A refresh token reused within `REFRESH_TOKEN_REUSE_GRACE_SECONDS` (60 s) of rotation — two requests
racing — is accepted; any later reuse is treated as theft and revokes the user's tokens.

### Refresh Flow

1. Access token expires (401 response)
2. Client calls `POST /auth/refresh` with refresh token
3. Server validates, rotates token (old revoked, new issued)
4. Client retries original request with new access token

---

## Error Responses

### Standard Format

```json
{
  "detail": "Human-readable error message"
}
```

### HTTP Status Codes

| Code | Meaning |
|------|---------|
| 200 | Success |
| 201 | Created |
| 204 | No Content (success) |
| 400 | Bad Request (validation) |
| 401 | Unauthorized (missing/invalid/expired token) |
| 403 | Forbidden (insufficient permissions/plan) |
| 404 | Not Found |
| 409 | Conflict (duplicate) |
| 422 | Unprocessable Entity (validation) |
| 429 | Too Many Requests (rate limited) |
| 500 | Internal Server Error |

---

## Endpoints

### Health & Readiness

#### GET /health
Liveness probe — process is running.

**Response**: `200 OK`
```json
{"service": "raghvi-backend", "status": "running"}
```

#### GET /ready
Readiness probe — database connectivity verified.

**Response**: `200 OK` or `503 Service Unavailable`
```json
{"status": "ready"}
```

---

### Authentication (`/auth`)

#### POST /auth/signup
Register a new user.

**Request**:
```json
{
  "username": "string (3-64 chars)",
  "email": "string (valid email)",
  "password": "string (8-256 chars)",
  "name": "string? (max 120)",
  "phone": "string? (max 32)",
  "preferences": "object? (default {})"
}
```

**Response**: `201 Created`
```json
{
  "access_token": "string",
  "refresh_token": "string",
  "token_type": "bearer"
}
```

**Errors**: `409 Conflict` (username/email exists), `422` (validation)

---

#### POST /auth/login
Authenticate user.

**Request**:
```json
{
  "username": "string (username or email)",
  "password": "string"
}
```

**Response**: `200 OK`
```json
{
  "access_token": "string",
  "refresh_token": "string",
  "token_type": "bearer"
}
```

**Errors**: `401 Unauthorized` (invalid credentials)

---

#### POST /auth/refresh
Rotate access token using refresh token.

**Request**:
```json
{
  "refresh_token": "string"
}
```

**Response**: `200 OK`
```json
{
  "access_token": "string",
  "refresh_token": "string",
  "token_type": "bearer"
}
```

**Errors**: `401` (expired, revoked, invalid)

---

#### POST /auth/logout
Revoke a specific refresh token.

**Request**:
```json
{
  "refresh_token": "string"
}
```

**Response**: `204 No Content`

---

#### POST /auth/revoke-all
Revoke all refresh tokens for current user (password change, security).

**Headers**: `Authorization: Bearer <access_token>`

**Response**: `204 No Content`

---

#### GET /auth/me
Get current user profile.

**Headers**: `Authorization: Bearer <access_token>`

**Response**: `200 OK`
```json
{
  "id": "string",
  "username": "string",
  "email": "string",
  "name": "string|null",
  "phone": "string|null",
  "preferences": "object"
}
```

**Errors**: `401` (missing/invalid token)

---

### Chat (`/chat`)

#### POST /chat/send
Send message to Raghvi, get AI response with memory context.

**Headers**: `Authorization: Bearer <access_token>`

**Request**:
```json
{
  "content": "string (1-5000 chars)"
}
```

**Response**: `200 OK`
```json
{
  "user_message": "string",
  "assistant_message": "string",
  "voice_text": "string",        // For TTS (may differ from assistant_message)
  "emotion": "string",           // neutral, happy, sad, empathetic, etc.
  "tokens_used": "integer",
  "citations": [],               // verified web sources, when a search was used
  "action_proposal": {}          // or null: an action for the app (see below)
}
```

**Behavior**:
- Works out what the user wants with Gemini (request understanding), reading the last few
  messages; falls back to the built-in parsers if Gemini is unavailable
- Carries out lookups with real data only: mail, calendar, WhatsApp, recent meetings
- Retrieves up to 9 relevant memories (pgvector similarity) and active tasks
- Multi-provider AI failover; friendly messages instead of technical errors
- Background job extracts memories and tasks from the message

**`action_proposal`**: present when the turn needs the app or a confirmation, for example a
`set_alarm` / `set_timer` device action, a `send_whatsapp_message` draft, or a meeting, email
reply or calendar change waiting for the user to confirm on its card.

**Errors**: `422` (empty message), `500` (all AI providers failed → friendly message)

---

#### POST /chat/send-with-voice
Send message, get AI response + synthesized audio.

**Headers**: `Authorization: Bearer <access_token>`

**Request**:
```json
{
  "content": "string"
}
```

**Query Params**: `language` (default: "en")

**Response**: `200 OK`
```json
{
  "user_message": "string",
  "assistant_message": "string",
  "tokens_used": "integer",
  "audio": {
    "data_base64": "string",
    "format": "wav",
    "sample_rate": 44100,
    "provider": "voice_synthesis",
    "duration_estimate": "number"
  }
}
```

**Behavior**: Same as `/chat/send` + voice synthesis via multi-provider chain

---

#### POST /chat/live-gemini-voice
Live voice turn: the same understanding, lookups and memory as `/chat/send`, with the reply spoken
by the voice chain.

**Request**:
```json
{
  "message": "string",
  "mode": "chat",      // or "translate" (transliterate the input only)
  "history": [],       // optional, older clients
  "speed": 1.0
}
```

**Response**: `200 OK` with the reply text, its Hindi speech text, base64 audio (or null) and an
optional `action_proposal`.

---

#### POST /chat/live-gemini-voice/stream
Streaming version used by the app. Same request; the response is Server-Sent Events
(`text/event-stream`), each with an `event:` name and JSON `data:`:

| Event | Data | When |
|-------|------|------|
| `meta` | `{"user_message"}` | First |
| `status` | `{"text"}` | While Raghvi looks something up, e.g. "Checking your mail", "Finding the meeting link" |
| `audio` | `{"seq", "text", "audio_base64" \| null, "provider"}` | The spoken reply |
| `done` | `{"assistant_message", "hindi_text", "action_proposal", "provider"}` | Last, on success |
| `error` | `{"detail", "retryable"}` | Instead of `done` when the turn failed |

---

#### DELETE /chat/history
Clears every message in the user's conversation. **Response**: `204 No Content`

---

#### GET /chat/
Get conversation metadata.

**Headers**: `Authorization: Bearer <access_token>`

**Response**: `200 OK`
```json
{
  "id": "string",
  "user_id": "string",
  "title": "string",
  "created_at": "ISO8601",
  "updated_at": "ISO8601",
  "message_count": "integer"
}
```

---

#### GET /chat/history
Get paginated conversation history.

**Headers**: `Authorization: Bearer <access_token>`

**Query Params**:
| Param | Type | Default | Max |
|-------|------|---------|-----|
| limit | integer | 20 | 100 |
| offset | integer | 0 | - |

**Response**: `200 OK`
```json
{
  "messages": [
    {
      "id": "string",
      "role": "user|assistant",
      "content": "string",
      "tokens_used": "integer|null",
      "created_at": "ISO8601"
    }
  ],
  "total": "integer",
  "has_more": "boolean"
}
```

**Ordering**: Messages returned chronological (oldest first) for UI display.

---

### Memories (`/memories`)

#### POST /memories
Create a memory (auto-detects sensitivity).

**Headers**: `Authorization: Bearer <access_token>`

**Request**:
```json
{
  "content": "string (1-10000 chars)"
}
```

**Response**: `201 Created`
```json
{
  "memory": {
    "id": "string",
    "content": "string",
    "is_sensitive": "boolean",
    "is_approved": "boolean",
    "created_at": "ISO8601",
    "updated_at": "ISO8601"
  },
  "is_auto_approved": "boolean",
  "severity_level": "public|sensitive|critical",
  "is_sensitive": "boolean",
  "requires_approval": "boolean",
  "total_score": "integer",
  "matched_rules": ["string"],
  "reason": "string"
}
```

**Auto-Approval Logic**:
- PUBLIC (score < 50): `is_auto_approved=true`, `approved_at=now`
- SENSITIVE (50-99): `is_auto_approved=false`, `approved_at=NULL` (pending)
- CRITICAL (≥100): `is_auto_approved=false`, encrypted if password provided

---

#### GET /memories
List approved memories.

**Headers**: `Authorization: Bearer <access_token>`

**Query Params**: `limit` (default 50, max 1000)

**Response**: `200 OK`
```json
{
  "memories": [
    {
      "id": "string",
      "content": "string",
      "is_sensitive": "boolean",
      "is_approved": true,
      "created_at": "ISO8601",
      "updated_at": "ISO8601"
    }
  ],
  "total": "integer",
  "approved_count": "integer",
  "pending_count": "integer",
  "deleted_count": "integer"
}
```

---

#### GET /memories/pending
List memories pending approval.

**Headers**: `Authorization: Bearer <access_token>`

**Response**: `200 OK` (same structure as `/memories`)

---

#### POST /memories/{memory_id}/approve
Approve or reject a pending memory.

**Headers**: `Authorization: Bearer <access_token>`

**Path**: `memory_id` (UUID)

**Request**:
```json
{
  "approved": "boolean"  // true = approve, false = reject (soft delete)
}
```

**Response**: `200 OK` (approve) or `204 No Content` (reject)
```json
{
  "id": "string",
  "content": "string",
  "is_sensitive": "boolean",
  "is_approved": true,
  "created_at": "ISO8601",
  "updated_at": "ISO8601"
}
```

**Errors**: `404` (not found), `400` (already approved/deleted)

---

#### DELETE /memories/{memory_id}
Soft-delete an approved memory.

**Headers**: `Authorization: Bearer <access_token>`

**Path**: `memory_id` (UUID)

**Response**: `204 No Content`

**Errors**: `404` (not found), `400` (not approved/already deleted)

---

#### GET /memories/stats
Get memory statistics.

**Headers**: `Authorization: Bearer <access_token>`

**Response**: `200 OK`
```json
{
  "total": "integer",
  "approved": "integer",
  "pending": "integer",
  "deleted": "integer"
}
```

---

### Tasks (`/tasks`)

#### POST /tasks
Create a task.

**Headers**: `Authorization: Bearer <access_token>`

**Request**:
```json
{
  "title": "string (1-255 chars)",
  "description": "string? (max 2000)",
  "priority": "low|medium|high|urgent",
  "due_date": "ISO8601 date/time?",
  "tags": "string? (comma-separated)"
}
```

**Response**: `201 Created`
```json
{
  "id": "string",
  "title": "string",
  "description": "string|null",
  "status": "pending",
  "priority": "string",
  "created_at": "ISO8601",
  "updated_at": "ISO8601",
  "due_date": "ISO8601|null",
  "completed_at": "ISO8601|null",
  "tags": "string|null",
  "auto_extracted": "boolean"
}
```

---

#### GET /tasks
List tasks with filtering.

**Headers**: `Authorization: Bearer <access_token>`

**Query Params**: `status` (all|pending|in_progress|completed|overdue)

**Response**: `200 OK`
```json
{
  "tasks": [
    {
      "id": "string",
      "title": "string",
      "description": "string|null",
      "status": "string",
      "priority": "string",
      "created_at": "ISO8601",
      "updated_at": "ISO8601",
      "due_date": "ISO8601|null",
      "completed_at": "ISO8601|null",
      "tags": "string|null",
      "auto_extracted": "boolean"
    }
  ],
  "total": "integer",
  "pending_count": "integer",
  "in_progress_count": "integer",
  "completed_count": "integer"
}
```

---

#### PATCH /tasks/{task_id}
Update a task.

**Headers**: `Authorization: Bearer <access_token>`

**Path**: `task_id` (UUID)

**Request** (all optional):
```json
{
  "title": "string?",
  "description": "string?",
  "status": "pending|in_progress|completed?",
  "priority": "low|medium|high|urgent?",
  "due_date": "ISO8601?",
  "tags": "string?"
}
```

**Response**: `200 OK` (full task object)

**Errors**: `404` (not found)

---

#### POST /tasks/{task_id}/complete
Mark task as completed.

**Headers**: `Authorization: Bearer <access_token>`

**Path**: `task_id` (UUID)

**Response**: `200 OK` (full task object with `completed_at` set)

---

#### DELETE /tasks/{task_id}
Soft-delete a task.

**Headers**: `Authorization: Bearer <access_token>`

**Path**: `task_id` (UUID)

**Response**: `204 No Content`

---

#### GET /tasks/stats
Get task statistics.

**Headers**: `Authorization: Bearer <access_token>`

**Response**: `200 OK`
```json
{
  "total": "integer",
  "pending": "integer",
  "in_progress": "integer",
  "completed": "integer",
  "overdue": "integer"
}
```

---

### Voices (`/voices`)

#### GET /voices
List user's voices.

**Headers**: `Authorization: Bearer <access_token>`

**Response**: `200 OK`
```json
{
  "voices": [
    {
      "id": "string",
      "voice_name": "string",
      "voice_type": "system|custom",
      "provider": "string",
      "languages": "string",
      "is_active": "boolean",
      "is_default": "boolean",
      "is_available": "boolean",
      "audio_sample_url": "string|null",
      "created_at": "ISO8601",
      "expires_at": "ISO8601|null"
    }
  ],
  "total": "integer"
}
```

---

#### POST /voices/upload
Upload voice sample for cloning.

**Headers**: `Authorization: Bearer <access_token>`
**Content-Type**: `multipart/form-data`

**Form Fields**:
| Field | Type | Required |
|-------|------|----------|
| voice_name | string | Yes |
| audio_file | file (audio/*) | Yes |
| languages | string | No (default: "en") |

**Response**: `200 OK`
```json
{
  "voice_id": "string",
  "voice_name": "string",
  "audio_sample_url": "string",
  "status": "uploaded",
  "message": "Voice sample uploaded. Call /voices/{voice_id}/clone to create voice clone."
}
```

**Requirements**: Active Pro/Premium subscription, within voice quota
**Limits**: 45-120 seconds, max 20MB

---

#### POST /voices/{voice_id}/clone
Clone voice from uploaded sample.

**Headers**: `Authorization: Bearer <access_token>`

**Path**: `voice_id` (UUID)

**Response**: `200 OK`
```json
{
  "voice_id": "string",
  "status": "cloning_pending",
  "message": "Voice cloning started. This may take a few minutes."
}
```

**Note**: Actual provider cloning implementation pending; currently returns pending status.

---

#### POST /voices/{voice_id}/set-default
Set voice as default.

**Headers**: `Authorization: Bearer <access_token>`

**Path**: `voice_id` (UUID)

**Response**: `200 OK`
```json
{
  "voice_id": "string",
  "message": "Default voice updated"
}
```

---

#### DELETE /voices/{voice_id}
Delete a voice (also removes S3 audio sample).

**Headers**: `Authorization: Bearer <access_token>`

**Path**: `voice_id` (UUID)

**Response**: `200 OK`
```json
{
  "voice_id": "string",
  "message": "Voice deleted successfully"
}
```

---

#### GET /voices/system
List available system voices.

**Headers**: `Authorization: Bearer <access_token>`

**Query Params**: `language` (optional filter)

**Response**: `200 OK`
```json
{
  "voices": [
    {
      "id": "string",
      "voice_name": "string",
      "provider": "string",
      "language": "string",
      "quality_score": "integer"
    }
  ],
  "total": "integer"
}
```

---

#### POST /voices/synthesize
Synthesize speech from text.

**Headers**: `Authorization: Bearer <access_token>`
**Content-Type**: `multipart/form-data`

**Form Fields**:
| Field | Type | Required |
|-------|------|----------|
| text | string | Yes |
| voice_id | string | No (uses default) |
| language | string | No (default: "en") |

**Response**: `200 OK`
```json
{
  "success": true,
  "text": "string",
  "voice_id": "string",
  "provider": "voice_synthesis",
  "audio_base64": "string",
  "audio_format": "wav",
  "sample_rate": 44100,
  "duration_estimate": "number"
}
```

---

### Subscriptions (`/subscriptions`)

#### GET /subscriptions/plans
List available plans.

**Headers**: `Authorization: Bearer <access_token>`

**Response**: `200 OK`
```json
{
  "plans": [
    {
      "id": "string",
      "name": "string",
      "description": "string",
      "price_usd": "number",
      "billing_cycle": "monthly|yearly",
      "max_custom_voices": "integer",
      "supported_languages": "string",
      "daily_message_limit": "integer",
      "priority_support": "boolean",
      "family_sharing_slots": "integer"
    }
  ],
  "user_current_plan": "string|null"
}
```

---

#### GET /subscriptions/me
Get current subscription.

**Headers**: `Authorization: Bearer <access_token>`

**Response**: `200 OK`
```json
{
  "id": "string",
  "user_id": "string",
  "plan_id": "string",
  "plan_name": "string",
  "started_at": "ISO8601",
  "expires_at": "ISO8601",
  "is_active": "boolean",
  "is_expired": "boolean",
  "days_remaining": "integer",
  "auto_renew": "boolean",
  "stripe_subscription_id": "string|null"
}
```

**Errors**: `404` (no active subscription)

---

#### POST /subscriptions/upgrade
Create a payment checkout session to upgrade or subscribe to a plan.

**Headers**: `Authorization: Bearer <access_token>`

**Request**:
```json
{
  "plan_id": "string",
  "success_url": "string (URL)",
  "cancel_url": "string (URL)",
  "metadata": "object|null"
}
```

**Response**: `200 OK`
```json
{
  "provider_name": "string",
  "session_id": "string",
  "checkout_url": "string",
  "expires_at": "integer|null"
}
```

**Note**: This returns a checkout URL where the user securely enters their payment details. The local subscription will be activated automatically via webhook once the payment is completed.

---

#### POST /subscriptions/cancel
Cancel subscription.

**Headers**: `Authorization: Bearer <access_token>`

**Request**:
```json
{
  "reason": "string|null",
  "feedback": "string|null"
}
```

**Response**: `200 OK`
```json
{
  "status": "cancelled",
  "message": "Subscription cancelled successfully"
}
```

**Effect**: Deactivates subscription, expires custom voices

---

#### GET /subscriptions/stats
Get subscription statistics.

**Headers**: `Authorization: Bearer <access_token>`

**Response**: `200 OK`
```json
{
  "plan_id": "string",
  "plan_name": "string",
  "is_active": "boolean",
  "is_expired": "boolean",
  "days_remaining": "integer",
  "expires_at": "ISO8601",
  "voice_slots_used": "integer",
  "voice_slots_available": "integer",
  "auto_renew": "boolean"
}
```

---

### Webhooks (`/webhooks`)

#### POST /webhooks/{provider_name}
Payment webhooks for `stripe`, `razorpay` and `google_play`. The provider's adapter verifies the
signature (for Google Play, the Pub/Sub identity token) and normalizes the event to `subscription.created`,
`subscription.updated`, `subscription.deleted`, `payment.succeeded`, `payment.failed` or
`checkout.completed`; subscriptions are updated from that.

**Responses**: `200 OK`; `404` for an unregistered provider; `400` when verification fails;
`503` when the provider's webhook check isn't configured or can't run right now (nothing is
processed; the provider sends it again).

**Note**: point each provider's dashboard at `https://<your-domain>/webhooks/<provider_name>`.

---

### Authentication — more (`/auth`)

| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/auth/register` | Same as `/auth/signup` |
| PATCH | `/auth/me` | Update profile (name, phone, email, timezone) |
| POST | `/auth/change-password` | Change password (signed in) |
| POST | `/auth/forgot-password` | Email a reset code (always answers the same, so accounts can't be probed) |
| POST | `/auth/reset-password` | Set a new password with the code |

### Actions (`/actions`)
Actions Raghvi proposes and the user confirms on a card (meetings, email replies, calendar changes).

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/actions` | List the user's proposals |
| POST | `/actions/propose` | Create a proposal |
| GET | `/actions/{proposal_id}` | One proposal |
| POST | `/actions/{proposal_id}/confirm` | `{"confirmed": true}` runs it, `false` cancels; the result (e.g. Meet link) is stored on the proposal |

### Briefings (`/briefings`)

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/briefings/today` | Today's briefing: greeting, summary, pending and overdue tasks |
| GET / PATCH | `/briefings/preferences` | When and whether to send the daily briefing |

### Calendar (`/calendar`) and meeting notes (`/meetings`)

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/calendar/events` | Events from the connected Google Calendar |
| POST | `/meetings` | Save meeting notes |
| GET | `/meetings` | List meeting notes |
| GET / PATCH / DELETE | `/meetings/{meeting_id}` | Read, edit, delete |
| GET | `/meetings/{meeting_id}/export` | Export notes |

### Communications (`/communications`)

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/communications/emails` | Synced emails |
| GET | `/communications/emails/{email_id}/thread` | The email's thread |
| POST | `/communications/emails/{email_id}/draft-reply` | Draft a reply |
| GET | `/communications/whatsapp` | WhatsApp messages captured from notifications |
| POST | `/communications/whatsapp/draft-reply` | Draft a WhatsApp reply |
| POST | `/communications/meetings/schedule` | Propose a meeting (Google Calendar + Meet) |

### Connected accounts (`/connected-accounts`)

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/connected-accounts/presets` | Supported providers |
| GET / POST | `/connected-accounts` | List / add accounts |
| GET / PUT / DELETE | `/connected-accounts/{account_id}` | Read, update, remove |
| POST | `/connected-accounts/{account_id}/sync` | Sync one account now |
| POST | `/connected-accounts/sync-all` | Sync every account |
| GET | `/connected-accounts/oauth/google/authorize` | Start Google connect |
| GET | `/connected-accounts/oauth/google/callback` | Google's redirect target |
| POST | `/connected-accounts/oauth/google/exchange` | Finish the connect from the app |

Google tokens are stored encrypted per user and never returned.

When Google ends our access, the account's `needs_reauth` becomes `true`, syncing it stops
(sync status `needs_reauth`) and the user gets one push notification. Connecting the account
again clears it. Sync results have `status` `success`, `skipped`, `needs_reauth` or `error`.

### Devices (`/devices`)

| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/devices/register` | Register an FCM token for push |
| DELETE | `/devices/{token}` | Unregister it |

### Users (`/users`)

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/users/export` | Export all of the user's data |
| DELETE | `/users/me` | Delete the account and its data |

### Creator (`/creator`)

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/creator/profile` | Public creator profile (no family details) |
| POST | `/creator/story` | A short story about who made Raghvi |

### Voices — more (`/voices`)

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET / PUT | `/voices/settings` | Voice preferences |
| POST | `/voices/clone-custom-sample` | Clone from a custom sample (premium) |
| POST | `/voices/reset-default` | Back to the default voice |
| GET | `/voices/{voice_id}/sample`, `/stream`, `/audio` | Play a voice |
| GET | `/voices/providers/capabilities`, `/voices/providers/health` | Provider info |

### Subscriptions — more (`/subscriptions`)

| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/subscriptions/google-play/verify` | Verify a Google Play purchase |

### Metrics

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/metrics` | Prometheus metrics |

---

## Rate Limits

One limit applies to every endpoint, per client IP: `RATE_LIMIT_DEFAULT` (default `200/minute`).
It can be turned off with `RATE_LIMIT_ENABLED=false`. Exceeded limits return
`429 Too Many Requests`. Request bodies over `MAX_REQUEST_BODY_BYTES` (50 MB) are rejected.

---

## Pagination

List endpoints support:
- `limit` (default varies, max 100-1000)
- `offset` (default 0)

Response includes:
- `total`: Total count
- `has_more`: `(offset + limit) < total`

---

## Versioning

There is a single unversioned API. New fields and endpoints are added without breaking older app
versions (for example, unknown request fields are ignored).

---

## SDKs / Client Libraries

### Android (Kotlin)
- Retrofit + OkHttp + Kotlinx Serialization
- `RaghviApiService` interface in `android/app/src/main/java/com/raghvi/assistant/network/`
- `AuthInterceptor` handles token attachment + auto-refresh

### Python (Backend Testing)
- `httpx.AsyncClient` for integration tests
- See `backend/tests/conftest.py` for test client fixture

---

## Changelog

| Version | Date | Changes |
|---------|------|---------|
| 1.0 | 2026-01 | Initial: Auth, Chat |
| 1.1 | 2026-02 | Memories (CRUD, sensitivity, retrieval) |
| 1.2 | 2026-03 | Tasks, Reminders, Auto-extraction |
| 1.3 | 2026 | Voices, subscriptions (Stripe, Razorpay, Google Play), creator |
| 1.4 | 2026 | Connected accounts (Google OAuth), mail, calendar, meetings, WhatsApp, actions, briefings, devices, users |
| 1.5 | 2026-12 | Live voice streaming with `status` events; request understanding with Gemini |
| 1.3 | 2026-04 | Voice synthesis, cloning, subscriptions |