# Engineering follow-ups

Lifecycle: active
Role: log
Project: live-interviewer
Updated: 2026-12-25

## 2026-12-21 — Provider verification

Chromium with synthetic media completed a GPT‑Live‑1.2 walkthrough. The first call saved verbatim fallback notes after the text worker received a request error. After switching the worker to strict structured output, GPT‑6 Luna extracted a distinct issue on the next call. The interviewer stayed silent during the statement and spoke after a question. The second session saved one attached frame and reported no coverage gaps.

The live model answered a document question without issuing a delegation. The application now recognises explicit source requests independently. The [verification walkthrough](test-strategy.md) includes offline replay for that case.

- **Item** — Verify the explicit research fallback with an authorised live call and confirm Gemini behaviour with the deployed account and SDK.
- **Source** — Chromium exercises WebRTC with a local peer and simulated Gemini events. The live trials used OpenAI only.
- **Risk** — Timing, attribution and speaking behaviour can vary with language, devices and provider versions.
- **Owner** — Integration maintainer.
- **Status** — Open for provider-specific verification. Use synthetic data and account limits appropriate to the operator.

## 2026-12-21 — Held replies and phrase recognition

Offline replay and Chromium with synthetic media cover held playback, late permits, replay, grouped thoughts and the wider phrase handling. None of it has run against a live provider.

- **Item** — In a live call, confirm that a late permit plays the whole answer, that a cough or speaker leakage does not cut a reply, and that Quiet stays silent after think-aloud questions such as “where did my filters go?”.
- **Source** — The interruption detector uses a fixed level with a 90 ms hold and a higher level during playback. Ambiguous invitations may need the observer to interpret them.
- **Risk** — Laptop speakers without echo cancellation may interrupt replies. Use Listen only when the speaker wants to explicitly invite replies.
- **Owner** — Integration maintainer.
- **Status** — Open.

## 2026-12-25 — Live delegation and playback

A synthetic purchasing walkthrough exercised GPT-Live voice with Claude as the independent text worker. A spoken observation queued an investigation. A separate direct request produced a native delegation. Both used the fictional order, source code, documentation and archived decision. The first run exposed a missed compound invitation and a spoken acknowledgement that consumed playback permission.

The client now requests an 800 ms acknowledgement delay, sends the silent context update immediately and records whether the result returned as commentary or silent context. The repeat call spoke the correct selected price. The test stopped during the explanation. The transcript marked interruption and the full research result remained in the local report. This verifies the scripted interaction. Provider timing across other devices and languages remains variable.

## Entry format

Use a dated heading and record the item, source, risk, owner and status. Close with a link to the evidence.
