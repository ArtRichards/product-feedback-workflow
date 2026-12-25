# Scope and interview behaviour

Lifecycle: active
Role: spec
Project: live-interviewer
Updated: 2026-12-25

Related:
- pairs-with: charter.md

## In scope

The operator selects a product, review objective, live provider, knowledge sources, interview mode and speaking frequency. The application opens a preparation screen before the call. The same preparation works through a CLI and the proposed `prepare-live-interview` skill. The operator can inspect context and sources, edit a brief, review changes and omit either brief.

During the session, show connection and sharing state, elapsed time, current focus, latest observation, notes, pending questions and retrieval history. Keep Ask, Listen only, Capture still, Privacy pause and End interview accessible while another window is in use.

## Speaking and research controls

| Interview mode | What the interviewer pays attention to |
|---|---|
| Feedback capture (default) | Friction, expected outcomes, workarounds and decisions |
| Product discovery | Who is doing the work, why it matters and what success means |
| Design review | Alternatives, trade-offs and assumptions the operator wants challenged |

| Speaking frequency | When a contribution is appropriate |
|---|---|
| Listen only | An explicit invitation permits one answer. Block all other playback. |
| Quiet (default) | Answer direct questions. Ask one short clarification after a completed thought if the missing detail materially changes the observation. |
| Conversational | Follow up naturally and wait for an answer. |
| Proactive | Offer useful questions or critiques at natural breaks. Yield to the operator. |

Recognise invitations and setting changes in the operator's own words. Phrase matching is a fast path, never the only route. In Quiet any direct question may be answered and the live model leaves think-aloud questions alone. Listen only needs a request addressed to the interviewer. The observer can recognise wording the fast path missed. A newer operator choice invalidates pending changes to speaking behaviour while allowing notes to finish. The latest muted or interrupted reply can be replayed. Each playback attempt contributes only the wording supported by playback evidence.

UI and spoken changes update the same visible settings. “What do you think?” invites one opinion. “Switch to design review” persists until changed and preserves frequency. Interrupting a reply ends that contribution. In Quiet, suppress greetings, routine acknowledgements and screen narration even during long pauses. A screen change, a completed save or an unsolicited lookup result never opens a turn.

Research is independent of speaking frequency. Automatic investigations follow new feedback and preserve results with their originating notes. A correction supersedes the earlier question. Changing the topic revokes an invitation to speak about the earlier question. The evidence remains available.

The operator controls live capabilities and budgets. Stop now cancels and skips the report. Stop gracefully stops research, reconciles existing work and writes from saved evidence. Continue in background lets the existing queue finish within its time and request limits. See the [acceptance scenarios](use-cases.md).

## Example walkthrough

The operator opens a customer and returns to a list. “It lost everything” could mean filters, position or selection. Wait while the operator explores. If they add “my filters stayed, my selected rows disappeared”, save that distinction silently. If they move on with the target still unclear, keep a pending question. When invited, ask “Which part of the list did you expect to stay the same?” Remove the question if later speech settles it.

## Constraints and assumptions

Start with local Python and Chromium. Use GPT‑Live‑1.2 as the primary integration, retain the Gemini path and support independently selected text processing. Provider availability and browser permissions are deployment conditions. Keep the existing Markdown report contract and make post-session analysis explicit.

## Out of scope

No automatic tracker updates, unrestricted shell access, production experiments, writes to the demonstrated record, continuous recording outside a session or simultaneous forwarding to both live providers. Gemini WebRTC and an in-browser report launcher remain optional extensions.

## Open choices

The text model, live voice and fine timing thresholds are configurable implementation choices. The selection must disclose which services receive data. No product-specific personas, build names or promises are assumed.
