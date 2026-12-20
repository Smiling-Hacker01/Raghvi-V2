# Raghvi V2 — The AI Assistant

Raghvi is a personal AI companion for Android, backed by a Python/FastAPI service. You talk to her
by text or voice in Hindi, English or Hinglish. She remembers what matters, and she can act for you:
set alarms, read and reply to mail, schedule meetings, draft WhatsApp messages and plan your day.

**Vision**: help people *think better, remember what matters, and get meaningful work done* through
natural conversation, long-term memory and safe actions that always ask before they happen.

---

## What Raghvi can do

| Area | What works today |
|------|------------------|
| **Conversation** | Text and live voice chat; replies stream as speech; Hindi numbers, times and dates read naturally |
| **Understanding** | Gemini reads the recent conversation to work out what you want, with the built-in parsers as a fallback, so commands don't need fixed phrases |
| **Memory** | Remembers facts from chat (with your approval for sensitive ones) and recalls them by meaning (pgvector) |
| **Alarms & timers** | Set, list and dismiss through the phone's Clock app |
| **Mail** | Reads your real inbox (Gmail over Google OAuth), answers questions about it, drafts replies |
| **Calendar & meetings** | Shows your schedule; schedules, reschedules and cancels meetings with Google Meet links and invites |
| **WhatsApp** | Reads incoming messages from notifications; drafts messages you send with one tap, including a meeting's real link |
| **Today** | Daily briefing, tasks and reminders with push notifications |
| **Honesty** | Asks for missing details, asks you to connect an account in Settings when needed, and never claims an action happened when it didn't |

Every action that changes something (a meeting, an email, a message) is shown as a card you confirm first.

---

## Architecture

### Backend (`backend/`)
- **Runtime**: Python 3.13, FastAPI, SQLAlchemy 2 (async), PostgreSQL 16 + pgvector, Alembic
- **Tooling**: `uv`, Ruff, pytest (≥70% coverage enforced in CI)
- **AI**: Gemini first, with an automatic fallback chain to any other provider whose key is set
  (OpenRouter, Groq, GitHub Models, Hugging Face, OpenAI)
- **Request understanding**: one structured Gemini call per turn (`services/request_understanding.py`,
  `services/turn_requests.py`); its output is checked before anything runs, and the pattern parsers
  take over if Gemini is unavailable
- **Memory**: sensitivity rules, LLM extraction, Gemini embeddings (768-dim) in pgvector, encryption
  for critical memories
- **Voice**: provider chain (`edge_tts` needs no key; ElevenLabs, Cartesia, Deepgram, IndicF5,
  Coqui XTTS optional); live voice replies stream over SSE
- **Integrations**: Google OAuth per user for Gmail and Calendar, tokens encrypted in the database
- **Background**: in-process APScheduler for reminders, briefings, subscription expiry, email sync and
  a durable job queue; Firebase Cloud Messaging for push
- **Payments**: adapter pattern for Stripe, Razorpay and Google Play Billing

### Android (`android/`)
- **Stack**: Kotlin, Jetpack Compose, Material 3, Navigation Compose, Retrofit + OkHttp
- **Tabs**: Chat · Today · Memories · Settings
- **Device actions**: Clock app intents for alarms and timers, WhatsApp drafts with contact lookup,
  notification listener for incoming WhatsApp messages
- **Auth**: encrypted token storage, biometric gate, automatic token refresh

---

## Getting started

### Prerequisites
- [Docker Desktop](https://www.docker.com/products/docker-desktop/)
- [uv](https://docs.astral.sh/uv/getting-started/installation/)
- Android Studio (for the app)

### 1. Configure

```powershell
git clone <repo-url>
cd Raghvi-V2-The-AI-Assistant
Copy-Item backend\.env.example backend\.env
```

Open `backend/.env` and set at least `JWT_SECRET_KEY` and `GEMINI_API_KEY`. Every other key is
optional and documented in [backend/.env.example](backend/.env.example); an empty key just turns that
feature off. The root [.env.example](.env.example) only changes the Postgres credentials used by
`compose.yaml`.

### 2. Run the backend

```powershell
docker compose up --build
```

This starts Postgres with pgvector (host port `5435`) and the backend (port `8000`). The backend
applies migrations on startup (`entrypoint.sh` runs `alembic upgrade head`).

```powershell
curl http://127.0.0.1:8000/health   # process is up
curl http://127.0.0.1:8000/ready    # database is reachable
```

### 3. Run the app

Open `android/` in Android Studio and run it. The app talks to the URL in `BASE_URL`
(`android/app/build.gradle.kts`); it points at the deployed backend by default, and commented lines
show the emulator (`http://10.0.2.2:8000/`) and device options for local runs.

---

## Common commands

```bash
# Backend stack
docker compose up --build
docker compose down          # keep data
docker compose down -v       # wipe the database
docker compose logs -f backend

# Backend checks (from backend/)
uv sync
uv run alembic upgrade head
uv run pytest
uv run ruff check .
uv run ruff format --check .

# Tests against real models (needs keys in backend/.env)
RUN_LLM_INTEGRATION_TESTS=1 uv run pytest tests/integration/ -v

# Android (from android/)
./gradlew testDebugUnitTest lintDebug assembleDebug
# APK: android/app/build/outputs/apk/debug/app-debug.apk
```

---

## API overview

The full reference is in [docs/06-api/API.md](docs/06-api/API.md); the running server also serves
OpenAPI docs at `/docs`.

| Prefix | Purpose |
|--------|---------|
| `/auth` | Sign up, login, refresh, logout, profile, password change and reset |
| `/chat` | Send messages, live voice (`/live-gemini-voice`, `/live-gemini-voice/stream`), history |
| `/actions` | Proposed actions and their confirmation |
| `/memories` | Create, list, approve and delete memories |
| `/tasks` | Tasks and their stats |
| `/briefings` | Today's briefing and its preferences |
| `/calendar`, `/meetings` | Calendar events, meeting notes |
| `/communications` | Mail and WhatsApp items, draft replies, meeting scheduling |
| `/connected-accounts` | Google connect (OAuth), sync |
| `/devices` | Push notification device registration |
| `/voices` | Voice settings, synthesis, cloning |
| `/subscriptions`, `/webhooks/{provider}` | Plans, upgrades, Google Play verification, payment webhooks |
| `/users` | Data export and account deletion |
| `/creator` | Raghvi's creator story |
| `/health`, `/ready`, `/metrics` | Liveness, readiness, Prometheus metrics |

---

## Project structure

```
Raghvi-V2-The-AI-Assistant/
├── backend/
│   ├── app/
│   │   ├── api/            # FastAPI routers
│   │   ├── core/           # Settings (config.py), logging
│   │   ├── db/             # Engine, sessions, base model
│   │   ├── models/         # SQLAlchemy models
│   │   ├── payments/       # Payment provider adapters
│   │   ├── schemas/        # Pydantic schemas
│   │   ├── security/       # JWT, password hashing
│   │   └── services/       # Chat, understanding, AI chain, memory, voice, mail, calendar,
│   │                       # WhatsApp, device commands, scheduler, push
│   ├── alembic/            # Migrations
│   ├── tests/              # Unit tests; tests/integration/ for real-model tests
│   ├── .env.example
│   └── Dockerfile
├── android/app/src/main/java/com/raghvi/assistant/
│   ├── actions/            # Clock, WhatsApp, contact lookup
│   ├── network/            # API client, auth, live voice stream
│   ├── notifications/      # FCM, WhatsApp notification capture
│   ├── voice/              # Playback, speech input, on-device TTS
│   └── ui/                 # Compose screens (chat, today, memories, settings, ...)
├── docs/                   # Product, architecture, ADRs, API, deployment, operations
├── compose.yaml            # Local Postgres + backend
└── render.yaml             # Render blueprint for the hosted backend
```

---

## CI/CD

- **Backend CI** (`.github/workflows/backend-ci.yml`): Ruff lint and format; tests on PostgreSQL with
  Alembic migrations and ≥70% coverage; Docker build and start; Gitleaks secret scan; Bandit and
  pip-audit.
- **Android CI** (`.github/workflows/android-ci.yml`): build and unit tests.
- **Deploy**: Render auto-deploys `main` (see [docs/07-deployment/RENDER.md](docs/07-deployment/RENDER.md));
  `keep-warm.yml` pings the free instance so it doesn't sleep.

All checks must pass before a pull request can merge.

---

## Known limits

- Android only; no web or iOS client.
- One conversation per user.
- Raghvi can't place calls or write a new email yet (she can reply to one); she says so instead
  of pretending.
- WhatsApp messages are read only from notifications that arrive on the phone while notification
  access is on.
- On a free Gemini key, heavy use can hit the daily quota; request understanding then falls back to
  the pattern parsers.
- The wake word ("Hey Raghvi") is on hold (draft PR #96).

---

## Documentation

Start at [docs/README.md](docs/README.md) for the full index.

---

## License

Proprietary — portfolio project by Vishal Singh Kushwaha.
