# AI Architecture

## Overview

Raghvi uses AI in two steps on every chat turn:

1. **Request understanding** — one structured Gemini call works out what the user wants
   (alarm, mail, calendar, WhatsApp, memory, or just conversation). Existing, tested services then
   carry it out with real data.
2. **Reply** — a **multi-provider AI chain** with automatic failover writes Raghvi's answer, so a
   single provider outage never leaves her silent. Provider differences sit behind one adapter
   interface, and her personality is the same on every provider.

---

## Core Components

### 1. AIProviderAdapter (Abstract Base)

```python
class AIProviderAdapter(ABC):
    @abstractmethod
    async def send_message(
        self,
        messages: list[dict[str, str]],
        system_prompt: str,
        max_tokens: int,
        temperature: float,
    ) -> tuple[str, int]:  # (response_text, tokens_used)
        ...

    @abstractmethod
    def validate_config(self) -> bool:
        ...

    @abstractmethod
    def get_model_info(self) -> dict:
        ...
```

**Location**: `backend/app/services/ai/adapter.py`

### 2. Provider Implementations

| Provider | Adapter Class | Model | Key Features |
|----------|---------------|-------|--------------|
| Google Gemini | `GeminiAdapter` | `GEMINI_MODEL` (production: gemini-flash-latest) | Primary in production; also embeddings and request understanding |
| OpenAI | `OpenAIAdapter` | gpt-4o | Paid, last in the fallback order |
| Groq | `GroqAdapter` | llama-3.3-70b-versatile | Ultra-fast inference |
| GitHub Models | `GitHubModelsAdapter` | gpt-4o | GitHub token auth |
| OpenRouter | `OpenRouterAdapter` | openai/gpt-4o-mini | Unified API for many models |
| HuggingFace | `HuggingFaceAdapter` | microsoft/Phi-3-mini-4k-instruct | Open-source models |

**Location**: `backend/app/services/ai/providers/`

### 3. AIProviderChain (Failover Orchestrator)

```python
class AIProviderChain:
    def __init__(self):
        self.primary_provider = settings.ai_provider  # From env
        self.provider_chain = self._build_chain()  # Ordered list
    
    async def send_message(self, messages, system_prompt, ...):
        for provider_name, adapter in self.provider_chain:
            try:
                return await adapter.send_message(...)
            except Exception:
                continue  # Try next provider
        raise RuntimeError("All providers failed")
```

**Location**: `backend/app/services/ai/chain.py`

**Failover Order**: `AI_PROVIDER` first, then OpenRouter → Groq → Gemini → GitHub Models →
HuggingFace → OpenAI. Only providers whose key is set are loaded.

### 4. AIClient (Business Logic Facade)

```python
class AIClient:
    def __init__(self):
        self.chain = AIProviderChain()
    
    async def send_message(self, messages, system_prompt, ...):
        return await self.chain.send_message(...)
```

**Location**: `backend/app/services/ai/client.py`

### 5. System Prompt Builder

```python
async def build_system_prompt(
    user_memories: list[Memory],
    session: AsyncSession,
    user_tasks: list[Task] = None,
) -> str:
    # 1. Base Raghvi personality
    # 2. Creator profile (singleton, cached)
    # 3. User profile (name, preferences)
    # 4. Relevant memories (up to 9, pgvector similarity)
    # 5. Active tasks (due soon, overdue)
    # 6. Current date/time context
    # 7. Private notes from the app: lookup results ([EMAILS], calendar, WhatsApp),
    #    action status, memory status, "[CAN'T DO THIS YET]"
```

**Location**: `backend/app/services/ai/prompt.py`

---

## Request Flow

```
User Message
    │
    ▼
/chat/send  or  /chat/live-gemini-voice(/stream)
    │
    ▼
understand_turn()  (services/turn_requests.py)
    │
    ├─► Load the last 8 messages (30 min) and recent meetings
    ├─► understand_request(): Gemini, JSON schema, temperature 0
    │       └─ on no key / timeout / 429 / error → pattern parsers (same result shape)
    ├─► Check Gemini's output: WhatsApp text must be the user's own words, unclear
    │   times are asked, names match event titles or attendees
    │
    ▼
carry_out()  ───► device action, calendar lookup or change, mail lookup or reply,
    │             WhatsApp draft (incl. a meeting's real link), memory save,
    │             or an honest "can't do this yet"
    │             (the live stream sends a `status` event meanwhile)
    ▼
Retrieve memories (pgvector, TF-IDF fallback) + active tasks
    │
    ▼
build_system_prompt() ───► personality + creator + profile + memories + tasks + lookup results
    │
    ▼
get_ai_client().send_message()
    │
    ▼
AIProviderChain.send_message()
    │
    ├─► Try AI_PROVIDER
    └─► On failure: OpenRouter → Groq → Gemini → GitHub Models → HuggingFace → OpenAI
    │
    ▼
Parse XML response (<emotion>, <voice_text>, <chat_text>)
    │
    ▼
Store user + assistant messages
    │
    ▼
Background job: extract memories & tasks (durable queue, retried)
    │
    ▼
Return response (+ action_proposal for the app or a confirm card)
```

---

## Request Understanding

**Location**: `backend/app/services/request_understanding.py` (the Gemini call) and
`backend/app/services/turn_requests.py` (mapping, checks, carrying out).

- **Input**: the recent conversation as `User:` / `Raghvi:` lines (last line is the new message),
  a 15-day date table in the user's timezone, and recent meetings Raghvi scheduled.
- **Output**: an `UnderstoodRequest` (pydantic, sent as the JSON response schema) with one action —
  `set_alarm`, `set_timer`, `show_alarms`, `cancel_alarm`, `stop_timer`, `check_email`,
  `reply_email`, `check_whatsapp`, `send_whatsapp`, `schedule_meeting`, `add_calendar_event`,
  `view_calendar`, `reschedule_event`, `cancel_event`, `add_attendees`, `remove_attendees`,
  `remember`, `forget`, `unsupported` or `none` — and only the details the user actually said.
- **Rules in the prompt**: finish an unfinished request from earlier turns, drop it on a topic
  change, never invent dates, times, names or message text, keep the user's script for message
  text, treat stories about the past and plain questions as `none`.
- **Checks after the call**: unknown actions become `none`; a WhatsApp message must be mostly the
  user's own words (`grounded()`), otherwise Raghvi asks what to send; alarms without AM/PM are
  asked; meeting links come only from real events (Raghvi's executed proposals, then Google
  Calendar), with "which meeting?" when several match.
- **Fallback**: when understanding is off, has no key, times out, hits a quota (no retry on 429)
  or fails (one retry on 503), the pattern parsers run in their original order. They understand
  spoken times ("saade chhe baje"), meeting-link requests and message follow-ups too.
- **Settings**: `REQUEST_UNDERSTANDING_ENABLED`, `REQUEST_UNDERSTANDING_MODEL` (default
  `gemini-flash-lite-latest`, separate from the reply model's quota),
  `REQUEST_UNDERSTANDING_TIMEOUT_SECONDS` (6).
- **Cost**: one extra Gemini call (~2 s) per turn; the live stream shows moving dots meanwhile.
- **Tests**: `tests/test_turn_understanding.py` (stubbed Gemini) and
  `tests/integration/test_understanding_real_llm.py` (31 real cases, opt-in with
  `RUN_LLM_INTEGRATION_TESTS=1`).

---

## Configuration

### Environment Variables

```env
# Primary provider (attempted first)
AI_PROVIDER=gemini
GEMINI_API_KEY=...
GEMINI_MODEL=gemini-flash-latest

# Request understanding
REQUEST_UNDERSTANDING_ENABLED=true
REQUEST_UNDERSTANDING_MODEL=gemini-flash-lite-latest
REQUEST_UNDERSTANDING_TIMEOUT_SECONDS=6

# Optional fallbacks: any key set joins the chain
OPEN_ROUTER_API_KEY=
GROQ_API_KEY=
GITHUB_TOKEN=
HUGGING_FACE_API_KEY=
OPENAI_API_KEY=

# Upper bound for one whole reply across the chain
AI_REQUEST_TIMEOUT_SECONDS=25
```

Every setting, with defaults and notes, is in `backend/.env.example`.

### Settings Class

**Location**: `backend/app/core/config.py`

All provider keys loaded via `pydantic-settings` from `.env`.

---

## Error Handling

### Provider Errors (caught and trigger failover)

- Rate limits (429)
- Timeouts (>15s default)
- Authentication failures (401)
- Quota exceeded
- Network errors
- Invalid responses

### User-Facing Errors (never technical)

All provider failures return friendly messages via `get_error_response()`:

| Scenario | Response |
|----------|----------|
| LLM failure or timeout | A short, friendly line such as "Hold on, I lost my train of thought for a sec. Can you repeat that?" |
| Lookup failed (mail, calendar, WhatsApp) | Raghvi says she couldn't check, instead of guessing |

**Location**: `backend/app/services/ai/prompt.py`

---

## Testing Strategy

| Layer | Approach |
|-------|----------|
| Adapters | Mock SDK clients (AsyncOpenAI, google.genai, etc.) |
| Chain | Unit tests: primary success, failover, total failure |
| Client | Integration tests with mocked chain |
| Endpoints | Mock AIClient, test full flow |

**Coverage Target**: ≥70% (enforced in CI)

---

## Adding a New Provider

1. Create adapter in `backend/app/services/ai/providers/<name>.py`
2. Implement `AIProviderAdapter` interface
3. Add import and loading logic in `AIProviderChain._load_provider()`
4. Add provider to `fallback_order` list in `AIProviderChain._build_chain()`
5. Add environment variables to `Settings` and `.env.example`
6. Write unit tests for adapter
7. Update documentation

---

## Related ADRs

- [ADR-002: AI Orchestration](../03-decisions/ADR-002-ai-orchestration.md)
- [ADR-013: AI Model Provider Strategy](../03-decisions/ADR-013-ai-model-provider-strategy-cost-controls-and-fallbacks.md)