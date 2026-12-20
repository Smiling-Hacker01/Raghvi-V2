# Security & Privacy

This document explains how to report a security problem, how Raghvi protects user data, and who
owns this code.

---

## Reporting a vulnerability

Please **do not** open a public issue for security problems.

Report privately through GitHub: **Security → Report a vulnerability** on this repository. Include
what you found, how to reproduce it, and its likely impact. You will get an acknowledgement, and
a fix will be prioritised by severity. Please give a reasonable time to fix the issue before
disclosing it.

In scope: the backend (`backend/`), the Android app (`android/`), and the deployment configuration
in this repository. Out of scope: third-party services Raghvi connects to (Google, WhatsApp,
payment providers, AI providers), denial-of-service testing, and social engineering.

Only test against your own local deployment. Testing against the production service or other
people's accounts is not authorised.

---

## How user data is protected

### Accounts and sessions
- Passwords are hashed with **Argon2id**; plain passwords are never stored or logged.
- Short-lived access tokens (15 minutes) and rotating refresh tokens (30 days). Refresh tokens are
  stored hashed; reusing an old one revokes the user's sessions.
- Password reset codes are single-use, hashed and time-limited, and the reset endpoint answers the
  same way whether or not an email is registered.
- Every query is scoped to the signed-in user; users cannot read each other's data.

### Data at rest
- Google account tokens (Gmail and Calendar) are encrypted per user with **AES-256-GCM** and are
  never returned by the API.
- Memories marked critical are encrypted with AES-256-GCM. Sensitive memories need the user's
  approval before Raghvi uses them.
- Secrets (API keys, database URL, JWT key) live only in environment variables, never in the
  repository. `.env` files are git-ignored, and every pull request is scanned with **Gitleaks**.

### What Raghvi reads, and only with permission
- **Mail and calendar**: only after the user connects their Google account; they can disconnect
  any time in Settings.
- **WhatsApp**: only messages that arrive as notifications while the user has granted notification
  access. These messages are sent to the Raghvi backend and stored for that user so Raghvi can
  answer about them. Raghvi never sends a WhatsApp message on her own; the user taps send.
- **Contacts**: read on the phone to find the right number for a WhatsApp draft.
- **Microphone**: while the user is talking to Raghvi. Background listening for the wake phrase
  runs only if the user turns it on in Privacy settings, and shows a persistent notification
  while active.
- Anything that changes something (a meeting, an email reply, a calendar change, a message) is
  shown as a card and runs only after the user confirms it.

### User control
- **Export**: users can download all their data (`GET /users/export`).
- **Delete**: users can delete their account and all associated data (`DELETE /users/me`).
- **Memories**: users can review, approve, and delete what Raghvi remembers.

### Service hardening
- Per-IP rate limiting, request size limits, and security headers (HSTS, `frame-ancestors 'none'`,
  `nosniff`).
- CORS is closed by default.
- Payment webhooks are signature-verified and processed idempotently.
- Outbound web research is protected against SSRF and prompt injection.
- CI runs **Bandit** (static analysis) and **pip-audit** (dependency vulnerabilities) on every
  pull request, alongside tests and secret scanning.

### Third-party processors
To work, Raghvi sends the minimum needed data to: Google (Gemini models, Gmail, Calendar),
optional fallback AI providers, voice providers for speech, Firebase for push notifications,
Brevo for account emails, and the payment provider used for a purchase. Hosting is on Render
(backend) and Neon (database).

---

## Ownership and rights

Raghvi is proprietary software. **Copyright © 2026 Vishal Singh Kushwaha. All rights reserved.**

The code is public for viewing only. Cloning or forking this repository **does not** grant any
right to use, copy, modify, deploy, distribute, or sell it, or to use the name "Raghvi" or its
branding. All rights remain with the owner. See [LICENSE](LICENSE) for the full terms. For any
other use, ask for written permission by opening an issue.
