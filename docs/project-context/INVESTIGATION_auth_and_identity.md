# Investigation — Android Authentication Failure & Raghvi Identity Regression

**Status:** Investigation only. No code changed. Awaiting approval before fixes.
**Date:** 2026-12-14
**Scope:** Why authenticated APIs return `Unauthenticated` on the Android Preview APK (but not Postman), and why Raghvi behaves like a generic assistant in APK conversations.

---

## 0. TL;DR

| | Problem 1 — Auth failure | Problem 2 — Identity/context loss |
|---|---|---|
| **Primary root cause** | Concurrent token-refresh race against a **rotating** refresh-token backend: one refresh rotates (revokes) the shared refresh token, every other in-flight refresh then fails and **wipes all tokens**, so every subsequent call is unauthenticated until re-login. | Android defaults to `isLiveGeminiMode = true` and sends chat to **`POST /chat/live-gemini-voice`**, a *different, unauthenticated* code path than Postman's `POST /chat/send`. That path skips per-user memory retrieval, skips conversation persistence, and resolves "the user" as the **first row in the users table**. |
| **Where** | `AuthInterceptor.kt` (no refresh serialization) + `api/auth.py::refresh` (rotation). Amplified by 15-min access tokens and `SplashScreen` jumping to Chat without validating the token. | `ChatViewModel.kt` default + `api/chat.py::live_gemini_voice`. |
| **Shared cause?** | No single shared bug. **Common theme:** the Android runtime path diverges from the Postman-tested path. Postman exercises the canonical authenticated endpoints; the APK exercises a fragile refresh path and an unauthenticated chat path that were never part of the Postman test matrix. |

**Verify environment first:** confirm Postman and the APK hit the **same** backend. `android/app/build.gradle:…BASE_URL = "https://raghvi-backend.onrender.com/"`. If the Postman collection points at `localhost`/ngrok (both are present, commented, in `build.gradle`), tokens minted by one backend will never validate on the other and would reproduce exactly this symptom independently of the code bugs below.

---

## 1. Path A — Postman (canonical, working)

```
POST /auth/login ─► api/auth.py::login ─► _issue_tokens (access 15m + refresh 30d, refresh hash stored)
   │  (tester pastes fresh access token into Authorization: Bearer … by hand)
POST /chat/send (Bearer) ─► middleware/auth.py::get_current_user ─► ChatService.send_message
   ├─ get_or_create_conversation(user_id)              # persisted, one per user
   ├─ retriever.retrieve(user_id, query)               # per-user semantic memory
   ├─ TaskService.get_active_tasks(user_id)
   ├─ build_system_prompt(user_memories, user_tasks, …)# full persona + creator + MEMORIES
   ├─ get_recent_messages(conversation.id, limit=15)   # history from DB
   ├─ AIClient.send_message (failover chain, persona preserved across providers)
   └─ persists user + assistant messages, enqueues memory/task extraction
```

Because the tester pastes a **just-minted** access token and fires one request at a time, neither the refresh race nor the 15-minute expiry is ever hit, and the full identity+memory pipeline runs. Everything looks correct.

## 2. Path B — Android APK (as shipped)

### Auth lifecycle
```
LoginScreen.submitLogin ─► authApi.login ─► tokens().saveTokens(access, refresh)   # EncryptedSharedPreferences, OK
SplashScreen.onTimeout ─► if tokens().hasRefreshToken() → navigate CHAT             # NOTE: does NOT check access-token validity
Any authed call ─► AuthInterceptor.intercept:
   attach "Authorization: Bearer <accessToken>"                                     # OK
   if response == 401 and token present → refreshTokens():
       refreshApi.refresh(RefreshRequest(refreshToken)) ─► saveTokens(new)          # rotates on server
       retry original request with new access token
   if refresh throws → clearTokens(); onAuthenticationRequired()                    # ← wipes session, kicks to Login
```

### Chat (identity) — default mode
```
ChatViewModel: isLiveGeminiMode = true  (DEFAULT)
sendMessage ─► authApi.sendLiveGeminiVoice(message, mode="chat", history=last 10 client msgs)
            ─► POST /chat/live-gemini-voice            # NO current_user dependency → unauthenticated
   on ANY exception ─► fallback authApi.sendMessage ─► POST /chat/send   # canonical path (correct persona)
```

---

## 3. Problem 1 — Authentication failure

### 3.1 Primary root cause: concurrent-refresh race on a rotating refresh token

**Backend rotates refresh tokens on use** — `backend/app/api/auth.py::refresh` revokes the presented refresh token and issues a new pair:

```python
async def refresh(request, session):
    token_record = await _get_valid_refresh_token(session, request.refresh_token)
    token_record.revoked_at = datetime.now(UTC).replace(tzinfo=None)   # old token now dead
    return await _issue_tokens(session, token_record.user_id)
```
`_get_valid_refresh_token` raises `401 "Token revoked"` for an already-rotated token. (Confirmed as intended design: `SECURITY_ANALYSIS.md:139` — "Refresh token rotation on use.")

**Android does not serialize refreshes** — `android/.../network/AuthInterceptor.kt`:

```kotlin
val response = chain.proceed(authenticatedRequest)
if (response.code != 401 || accessToken.isNullOrBlank()) return response
val refreshedTokens = refreshTokens()          // no mutex / single-flight
if (refreshedTokens == null) {
    tokenStore.clearTokens()                    // ← nukes BOTH tokens
    onAuthenticationRequired()                  // ← routes user to Login
    return response
}
```

**The race** (two concurrent authed requests R1, R2, both with an expired access token and refresh token `RT0`):

1. R1 → 401 → `refresh(RT0)` → server revokes `RT0`, returns `AT1/RT1`, saves them, retries R1 → **200**.
2. R2 → 401 → `refresh(RT0)` → `RT0` already revoked → server `401` → `refreshTokens()` returns `null` → **`clearTokens()` + `onAuthenticationRequired()`**.

Even though R1 succeeded, R2 has wiped the freshly-saved `AT1/RT1`. From that moment **every** authenticated endpoint is `Unauthenticated` until the user logs in again. This matches the report exactly ("the same APIs return Unauthenticated").

**Why Postman never sees it:** one manual request at a time with a fresh token — the refresh branch is never entered, let alone concurrently.

**Why it is reachable on the APK (sources of concurrency with an already-expired token):**
- `SplashScreen` sends the user straight to Chat whenever a refresh token exists, **without validating the access token** (`RaghviNavGraph.kt`), so the stored access token is routinely expired (15-min TTL, `render.yaml: ACCESS_TOKEN_EXPIRE_MINUTES=15`).
- The background `WhatsAppNotificationListenerService` calls `authApi.seedCommunication` independently of any screen; firing while a screen's loader runs gives two concurrent authed calls.
- `DeviceRegistrar.registerCurrentToken` runs right after login alongside the Chat loader (safe only because the token is fresh at that instant).
- Fast navigation between tabs (Memories, Privacy, Tasks, Meetings) each launching their own loaders.

### 3.2 Contributing factors
- **No proactive validity check** before entering Chat (`SplashScreen`/`RaghviNavGraph`): the app relies entirely on reactive 401→refresh, maximizing the number of expired-token requests.
- **Retry-after-refresh is not re-checked** (`AuthInterceptor`): the retried request's status is returned as-is; a second 401 is surfaced raw.
- **15-minute access tokens** keep the refresh branch hot, so the race window recurs constantly in normal use.

### 3.3 Evidence to capture on-device (confirms vs. rules out)
- Backend access log (JSON logs enabled): look for `POST /auth/refresh` **two+ times within the same second**, the second returning `401 "Token revoked"`, immediately followed by `401`s on unrelated endpoints.
- Client: a session that was working suddenly lands on `LoginScreen` with no explicit logout.
- Rule out env mismatch: decode the APK's stored access token (header/payload) and confirm its `iss`/signing backend equals the backend Postman hits; confirm both resolve the same `raghvi-backend.onrender.com`.

### 3.4 Relevant files
- `android/app/src/main/java/com/raghvi/assistant/network/AuthInterceptor.kt`
- `android/app/src/main/java/com/raghvi/assistant/network/TokenManager.kt`
- `android/app/src/main/java/com/raghvi/assistant/network/ApiClient.kt`
- `android/app/src/main/java/com/raghvi/assistant/navigation/RaghviNavGraph.kt` (Splash→Chat gate)
- `backend/app/api/auth.py` (`refresh`, `_get_valid_refresh_token`, `_issue_tokens`)
- `backend/app/middleware/auth.py`, `backend/app/security/jwt.py`

---

## 4. Problem 2 — Raghvi loses her identity / goes generic

### 4.1 Primary root cause: Android uses a different, unauthenticated chat endpoint

`ChatViewModel` defaults to **Live Gemini mode**:
```kotlin
data class ChatUiState( … val isLiveGeminiMode: Boolean = true … )
```
so the shipped default routes chat to `POST /chat/live-gemini-voice`, **not** `POST /chat/send`.

`backend/app/api/chat.py::live_gemini_voice` differs from `ChatService.send_message` in four material ways:

1. **Unauthenticated** — the handler has no `current_user` dependency:
   ```python
   @router.post("/live-gemini-voice")
   async def live_gemini_voice(request: LiveGeminiVoiceRequest) -> dict:
   ```
   It cannot know which user is talking.

2. **No per-user memory / task retrieval.** It calls:
   ```python
   system_prompt = await build_system_prompt(session=…, communication_context=comm_context)
   ```
   with **no `user_memories` and no `user_tasks`**. Raghvi keeps the base persona + creator story (both are embedded in `build_system_prompt`), but loses everything she "knows about you." Compared side-by-side with `/chat/send` (which passes `user_memories=relevant_memories, user_tasks=active_tasks`), she feels generic and forgetful — the reported symptom.

3. **Wrong-user data binding.** For communication context and voice prefs it does:
   ```python
   user = await db_sess.scalar(select(User))   # first row, no filter, no ordering
   ```
   In any multi-user deployment this both misattributes context and **leaks the first user's data to any caller** (see §6).

4. **No conversation persistence / client-supplied history.** The endpoint takes `history` = the client's last 10 in-memory messages and never writes the turn to the DB. The persisted conversation (served by `GET /chat/history`) therefore never receives Live-mode turns:
   - After an app restart, `ChatViewModel.loadHistory()` reads `/chat/history`, which only contains turns written by `/chat/send` and `/chat/send-with-voice` — **Live-mode conversation vanishes**.
   - "Split brain": Live turns are ephemeral/client-only; fallback `/chat/send` turns are persisted to the single per-user conversation.

### 4.2 Why it is intermittent ("sometimes")
`ChatViewModel.sendMessage` wraps the Live call in try/catch and, on **any** failure, falls back to `authApi.sendMessage` → `/chat/send` (the correct persona+memory path). So:
- Live succeeds → generic/forgetful Raghvi (no memories, ephemeral history).
- Live throws (Gemini quota/timeout/network, or the auth wipe from Problem 1) → fallback to `/chat/send` → correct Raghvi.

The two problems interact here: a Problem-1 token wipe makes the authenticated fallback fail too, surfacing the generic "my brain glitched" error from `get_error_response()`.

### 4.3 Against the report's checklist
- Missing system instructions? **No** — persona+creator are present on both paths.
- Incorrect conversation ID? **N/A on Live** — it has no conversation concept.
- Creating new conversations unexpectedly? **No** — `get_or_create_conversation` is 1-per-user; Live creates none.
- Missing conversation history? **Yes** — Live history is client-only and never persisted.
- Skipping memory retrieval? **Yes** — Live never calls the retriever; no `user_memories` in the prompt.
- Different endpoint / execution path? **Yes — this is the core finding.** `/chat/live-gemini-voice` (Gemini-only, unauth) vs `/chat/send` (failover chain, authed, memory-aware).

### 4.4 Request/response differences (Postman vs APK default)
| | Postman `/chat/send` | APK default `/chat/live-gemini-voice` |
|---|---|---|
| Auth | `Authorization: Bearer` required | none |
| User identity | JWT `user_id` | `select(User)` first row |
| Memories in prompt | yes (per-user, top-k=9) | no |
| Tasks in prompt | yes | no |
| History source | DB (last 15) | client body (last 10) |
| Persistence | writes user+assistant msgs | none |
| Provider | failover chain | Gemini only |

### 4.5 Relevant files
- `android/app/src/main/java/com/raghvi/assistant/ui/chat/ChatViewModel.kt` (`isLiveGeminiMode` default, fallback)
- `backend/app/api/chat.py` (`live_gemini_voice` vs `send_message`)
- `backend/app/services/chat.py` (`ChatService.send_message`)
- `backend/app/services/ai/prompt.py` (`build_system_prompt`, creator context)
- `backend/app/services/memory/retrieval.py` (per-user retriever — correctly user-isolated on the `/chat/send` path)

---

## 5. Do the two problems share a root cause?

No single shared defect, but one shared **theme**: *the Android runtime diverges from the Postman-tested path.* Postman tests the canonical, authenticated, memory-aware endpoints one request at a time; the APK leans on (a) a reactive, non-serialized refresh against a rotating-token backend and (b) an unauthenticated, memory-less default chat endpoint. Neither divergence is covered by the existing Postman/test matrix, which is why both only appear on-device.

---

## 6. Additional architectural risks found (not the reported bugs)

1. **Auth bypass + cross-user data leak (high).** `/chat/live-gemini-voice` is public and serves `select(User)` (first row) — any unauthenticated caller can chat *and* trigger reads of the first user's emails/WhatsApp/voice prefs (`CommunicationService.*`, `user.preferences`). This endpoint is not in `AuthInterceptor.publicPaths`, confirming it was not intended to be public.
2. **Opens a DB session per call outside the request session** (`AsyncSession(engine)` several times inside `live_gemini_voice`) — connection-pool pressure on Render free tier.
3. **Global creator-context cache** (`prompt.py::_creator_context_cache`) is process-wide; `invalidate_creator_cache()` must be called on creator-profile edits or stale identity persists until restart.
4. **`AuthInterceptor` uses `runBlocking`** inside an OkHttp interceptor thread for refresh — acceptable, but combined with the missing single-flight it is the mechanism of §3.1.

---

## 7. Proposed minimal, production-grade fixes (for approval — NOT yet applied)

**Problem 1 (pick the first; others are hardening):**
- **A. Single-flight refresh in `AuthInterceptor`.** Guard `refreshTokens()` with a `Mutex`/synchronized block; the loser re-reads the now-current access token and retries instead of refreshing again. Clears tokens only if, after the winning refresh, the stored token still yields 401. *(Smallest change that removes the race.)*
- B. Make backend refresh rotation tolerant of a short reuse window (grace period / keep previous token valid briefly), so a lost race self-heals. Optional, server-side.
- C. `SplashScreen`/bootstrap: perform one proactive refresh (or a cheap `/auth/me`) before fanning out to screen loaders, so the common path starts with a valid access token.

**Problem 2:**
- D. Authenticate `/chat/live-gemini-voice` (add `current_user`) and thread the real `user_id` into memory retrieval, comm context, voice prefs, and persistence — i.e. route it through `ChatService` so Live mode matches `/chat/send` for identity/memory/history. Replace every `select(User)` with the authenticated user.
- E. Minimal alternative if Live must stay voice-only: flip `isLiveGeminiMode` default to `false` so the APK uses `/chat/send-with-voice` (authed, memory-aware, persisted) by default. Lowest-risk client-only change; keeps Live as an opt-in.

Recommendation: **A + D** for a correct fix; **A + E** if a one-line-risk client fix is preferred first.

---

## 8. Regression tests required (to add with the fixes)

**Problem 1**
- Backend unit: `/auth/refresh` with an already-rotated token returns 401 `Token revoked` (lock current behavior).
- Android (`AuthInterceptor`): N concurrent 401s with one shared refresh token → exactly **one** `/auth/refresh`, all N requests ultimately succeed, tokens are **not** cleared. (JUnit + MockWebServer.)
- Android: refresh failure (truly invalid refresh) still clears tokens and fires `onAuthenticationRequired` exactly once.

**Problem 2**
- Backend: `/chat/live-gemini-voice` requires auth (401 without Bearer) after fix; with Bearer, the assembled system prompt contains the caller's memories and the turn is persisted and visible via `/chat/history`.
- Backend: no code path resolves the acting user via unfiltered `select(User)`.
- Backend: identity invariants hold on **both** chat paths (name "Raghavi", father Vishal, never "an AI") — extend existing `test_conversation_quality.py`.
- Android: default `ChatUiState.isLiveGeminiMode` matches the agreed decision; sending a message hits the intended endpoint (MockWebServer path assertion).

**On-device validation (not just backend tests)**
- Install the Preview APK, log in, idle >15 min, open Memories + Privacy quickly → confirm no forced logout.
- In a fresh conversation, tell Raghvi a fact, restart the app, ask her to recall it → confirm persistence + recall.
