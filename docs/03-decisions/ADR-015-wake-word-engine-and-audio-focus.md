# ADR-015 — Wake-Word Engine and Audio Focus

**Status:** Accepted — Porcupine (2026-12-20)
**Date:** 2026-12-19, decided 2026-12-20
**Decision Owners:** Vishal Singh Kushwaha
**Related Documents:**

* `docs/02-architecture/voice-architecture.md`
* `docs/03-decisions/ADR-007-android-device-integration-action.md`
* `docs/03-decisions/ADR-014-security-threat-model-and-abuse-prevention.md`

---

## Context

"Hey Raghvi" hands-free activation is unreliable. It interrupts YouTube, Spotify and other
media, and it doesn't work consistently in the background. The fix was scoped as Phase 4 of
the production-readiness work and deliberately **deferred** on 2026-12-19. This record
holds the findings and options so the work can be picked up without re-auditing.

### How it works today

There is no wake-word engine. Detection is general speech-to-text in a loop:

1. `RaghviVoiceDaemonService` is a microphone foreground service, started from the Privacy
   screen's "Wake Phrase Activation" toggle.
2. It runs `VoiceInputManager` in continuous mode. That is Android's `SpeechRecognizer`
   (`hi-IN`, partial results on), restarted 0.7–1.2 s after every result or error
   (`VoiceInputManager.scheduleRestart`).
3. Each transcript is string-matched by `WakePhraseDetector` against "hey raghvi",
   "raghvi", "aur raghvi sun rahi ho", and similar phrases. Any text after the phrase is
   treated as the command.
4. On a match, the command goes to `/chat/live-gemini-voice`. The reply is played and any
   action proposal is dispatched.

---

## Problems found

| # | Problem | Evidence | Confidence |
|---|---------|----------|------------|
| 1 | Media is paused or ducked repeatedly | Each `SpeechRecognizer` session takes audio focus and may play a start beep. With restarts every ~1 s, other apps lose focus over and over. | Loop confirmed in code; exact focus behaviour varies by recognizer and OEM and needs a device check |
| 2 | Detection is unreliable | General STT rarely transcribes an unusual name like "Raghvi" the same way twice ("Raghav", "Ragini", "राघवी"…), and the match is exact string matching. | High |
| 3 | Raghvi can wake herself | The mic is not paused while a reply plays, and replies often contain her own name. | Likely; needs a device check |
| 4 | Continuous network and battery use | The default recognizer is usually cloud-backed (`ERROR_NETWORK` is handled), so ambient audio is streamed for recognition while the toggle is on. This is also a privacy concern under ADR-014. | High for network use; on-device recognizers vary |
| 5 | Background gaps | OEM battery managers kill or throttle the service, and recognizer errors can leave it stuck between restarts. | Medium; device-specific |
| 6 | Reply playback has no audio-focus contract | `AudioPlayer` uses `USAGE_ASSISTANCE_NAVIGATION_GUIDANCE` and requests no focus, so ducking other apps during a reply is undefined. | Confirmed in code |
| 7 | The toggle can say "on" while nothing is listening | `voice_activation_enabled` is saved on the backend, but the service is started only when the toggle is flipped. Nothing restarts it after a reboot or app relaunch: there is no `BOOT_COMPLETED` receiver and no start on launch. | Confirmed in code |
| 8 | Actions from the background are blocked | Android 10+ silently blocks activity starts from a background service. Alarms and timers already work around this with a tap-to-confirm notification (PR #89). Email, WhatsApp, maps and calendar dispatch from the daemon still fail silently. | Confirmed (platform rule) |

---

## Requirements for the fix

From the Module 3 brief:

* Start and stop reliably, recover from service interruptions, and keep a user on/off
  toggle.
* Do not request transient audio focus just to listen, and do not pause or stop other
  media.
* Coordinate the listening, processing and speaking states. Do not let two microphone
  sessions conflict; pause detection while Raghvi speaks.
* Comply with Android foreground-service and microphone-permission rules. Handle devices
  that restrict concurrent audio capture.
* Do not hide audio-focus errors or use workarounds that mask the root cause.

---

## Options

| | Porcupine (Picovoice) | openWakeWord | Vosk (keyword spotting) | Keep `SpeechRecognizer` |
|---|---|---|---|---|
| How it detects | Dedicated on-device wake-word model reading raw `AudioRecord` frames | On-device ONNX wake-word model reading raw `AudioRecord` frames | Offline STT with a restricted grammar | Cloud or on-device general STT in a restart loop |
| Takes audio focus | No | No | No | Yes, every session |
| Accuracy on "Raghvi" | High with a custom-trained keyword | Needs a custom model; weaker on unusual names | Moderate; more false triggers and misses | Low |
| Battery | Very low | Low to moderate | Moderate to high | High |
| Size added to the APK | Small (~1–2 MB plus keyword file) | Moderate (ONNX runtime + model) | Large (~50 MB Hindi/English model) | None |
| Cost and setup | Needs a Picovoice AccessKey and a keyword trained in their console; free tier has limits | Free; we train the model ourselves | Free | Free |
| Privacy | Audio stays on the device | Audio stays on the device | Audio stays on the device | Often streamed to a cloud recognizer |

**Current recommendation (not yet accepted):** Porcupine, for accuracy, battery and no
focus grab. openWakeWord is the fallback if a paid or keyed dependency is unacceptable.
Keeping `SpeechRecognizer` cannot meet the "don't interrupt media" requirement.

---

## Plan when picked up

1. **Decide the engine** and record it here (Status → Accepted). For Porcupine, the
   AccessKey must come from build config or secure storage, never hardcoded (see
   ADR-011).
2. **Split detection from recognition.**
   * The wake engine owns a single `AudioRecord` (`VOICE_RECOGNITION` source) in the
     foreground service and never requests audio focus.
   * Only after a wake hit: stop the engine, request `AUDIOFOCUS_GAIN_TRANSIENT_MAY_DUCK`,
     run one `SpeechRecognizer` session for the command, then release focus.
   * Resume the engine only after the reply has finished playing.
3. **Add an explicit state machine** (Idle → Listening → Capturing → Processing →
   Speaking → Listening) so the mic is never open during playback and sessions never
   overlap. Show each state in the foreground notification.
4. **Give reply playback a focus contract:** `USAGE_ASSISTANT` with
   `AUDIOFOCUS_GAIN_TRANSIENT_MAY_DUCK`, abandoned when playback ends.
5. **Recover cleanly:**
   * Restart the engine on errors with backoff, and log the cause.
   * Stop and update the notification if the mic permission is revoked.
   * Detect when another app is capturing (`AudioManager.getActiveRecordingConfigurations`)
     and pause rather than fail.
   * Make the setting and the service agree: start the service on app launch and after
     `BOOT_COMPLETED` when the setting is on, within Android's foreground-service start
     rules.
6. **Handle background actions:** extend the tap-to-confirm notification (now used for
   alarms in PR #89) to every action the daemon dispatches. Nothing should rely on a
   blocked background activity start.
7. **Tests:**
   * Unit tests for the state machine and wake-phrase post-processing.
   * Instrumented tests for start/stop and permission revocation.
   * A manual device matrix: YouTube or Spotify playing while idle, during a wake hit and
     during a reply; screen off; battery saver; at least one OEM with aggressive battery
     management.

---

## Decision (2026-12-20)

Porcupine 4 (`ai.picovoice:porcupine-android:4.0.2`), as recommended above.

### What was built

* `voice/wake/WakeSession` is the state machine: Off, Listening, Capturing, Processing, Speaking,
  MicBusy, Retrying and Unavailable. Only Listening and MicBusy run the engine. A wake hit while
  capturing, thinking or speaking is ignored, and so is one while Raghvi's own voice is playing.
* `PorcupineWakeWordEngine` reads the mic through Picovoice's `VoiceProcessor` (a plain
  `AudioRecord`). It requests no audio focus, so media keeps playing while it listens.
* On a wake hit the engine stops and a short tone plays. `ReplyAudioFocus` takes
  `AUDIOFOCUS_GAIN_TRANSIENT_MAY_DUCK`, and one `SpeechRecognizer` session captures the command.
  The reply plays with `USAGE_ASSISTANT` under the same focus, which is released at the end.
* Recovery: runtime errors retry with backoff (2 s doubling to 60 s). A rejected or over-limit
  AccessKey, or an incompatible keyword file, stops with the reason shown in settings. A
  silenced capture (another app on the mic) shows as MicBusy and resumes on its own.
* The on/off choice is stored on the phone. Opening the app starts listening if it's on and
  you're signed in. After a reboot or update, a "tap to resume" notification is posted,
  because Android doesn't let a microphone service start from the background. Logging out
  turns it off.
* Every action from the background is a tap-to-continue notification (PR #95).

### Setup (per machine, never committed)

1. **AccessKey:** create it in the Picovoice Console. Add `picovoice.accessKey=...` to
   `android/local.properties`, or set `PICOVOICE_ACCESS_KEY` in CI.
2. **Keyword:** train "Hey Raghvi" in the Console (English, platform **Android**, Porcupine
   v4). Put the `.ppn` file in `android/app/src/main/assets/wakeword/`. Every `.ppn` file
   there is loaded, so extra phrases can be added. The folder is git-ignored.

Without both, the app builds normally and the setting says wake word isn't available.

### Still to verify on a device

The manual matrix in step 7: media playing while idle, during a wake hit and during a reply;
screen off; battery saver; one OEM with aggressive battery management; the in-app mic while
hands-free is on.

