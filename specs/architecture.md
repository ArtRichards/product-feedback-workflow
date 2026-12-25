# Live interviewer architecture

Lifecycle: active
Role: sketch
Project: live-interviewer
Updated: 2026-12-25

Related:
- implements: charter.md
- pairs-with: options-comparison.md
- references: data-plan.md

## Shape

The local application owns a session with one selected live provider. The browser controls media and playback. Text workers can share an LLM but have different inputs, permissions and outputs. Neither worker can open the speaker by itself.

```mermaid
flowchart LR
    UI[Browser] <-->|Media| Live[Selected live provider]
    UI <-->|Controls and playback status| Core[Local session controller]
    Live <-->|Provider events| Adapter[Provider adapter]
    Adapter <--> Core
    Prep[UI, CLI or skill] --> Profiles[Brief manager]
    Profiles -->|Pinned briefs| Core
    Core -->|Speech and evidence references| Observer[Observer]
    Observer -->|Proposed changes| Core
    Core <-->|Focused request and short result| Research[Research worker]
    Research --> Index[Allowed local sources]
    Core --> Store[Private session files]
    Store -->|On request| Report[Product feedback workflow]
```

This shows logical connections. The Gemini WebSocket implementation relays media through the local server. The OpenAI path can send browser media directly.

## Data flow

1. **Prepare.** Resolve the private manifest, inspect freshness, review generated changes, and pin the selected brief versions and allowed scopes at Start. Show live and text processors. Keep preparation independent of live credentials and microphone access.
2. **Connect.** Initialise a provider with concise behaviour instructions, selected context and the current mode. Begin listening without a spoken greeting. Attach speaker and screen state to the UI.
3. **Observe.** Assemble overlapping speech by speaker and segment ID. Keep interim captions separate from committed evidence. Align transcript times, screenshots and decisions to one session clock across provider connections. Dispatch complete thoughts to the observer without blocking media.
4. **Record.** A single writer assigns stable observation IDs and applies each accepted change once. Reserve the ID before requesting a still. Capture asynchronously, link by ID and timestamp, and mark unavailable evidence. A clarification updates the same note, retains the original event and closes any settled question.
5. **Research.** Ask only if the answer could change a useful question or satisfy a direct request. Tag work with the active issue, topic revision and connection. Keep delayed results with their original observation. Mark superseded work and withhold a stale voice response. A direct question may leave one answer pending until research completes. Deliver it only while the invitation remains valid and the operator has yielded. Cancellation or a topic change revokes it. A lookup alone cannot grant permission to speak.
6. **Respond.** Apply the [speaking policy](scope-and-constraints.md) at generation and playback. Track the difference between generated, interrupted, suppressed and played audio. Never treat a suppressed question as an answered exchange. Do not replay old output after unmuting.
7. **Recover.** Restore the pinned brief versions, current goal and view, active observation, latest correction and open question. Preserve the session clock and durable IDs. Clear any pending playback permission. Mark gaps instead of inventing missing speech.
8. **Finish.** Stop new media and playback immediately, close the provider, settle accepted writes, record incomplete items and flush the [evidence bundle](data-plan.md). The stop choice determines whether the coordinator abandons work, wraps up immediately or drains its queue. Each normal wrap-up writes a local versioned report. A separate model can later analyse the full evidence.

## Integration points

### OpenAI primary path

Use `gpt-live-1.2` with a browser WebRTC microphone and a negotiated screen video sender. The local server creates the session and attaches a sideband WebSocket. Use the data channel for captions and UI, with a single authoritative ingestion path for storage. The browser controls actual speaker output. Start with low speech eagerness and instructions to wait through pauses.

| Live signal | Application treatment |
|---|---|
| `session.input_transcript.delta` and `session.output_transcript.delta` | Assemble separate timed speaker streams. Account for playback before attributing speech. |
| `session.delegation.created` | In client mode, construct the task from transcript and local state. Link results to the delegation ID. Supply any needed, authorised still explicitly. |
| `session.thinking.append` | Supply a short factual correction or lookup silently. |
| `session.instructions.append` | Send a deliberate, trusted behaviour change. Avoid unnecessary updates during speech. |
| `session.commentary.append` | Offer a requested spoken result when the current policy permits it. |

Client delegation supplies neither a complete task description nor an automatic copy of the live screen. The observer consumes the application transcript independently of delegation. Only the application can perform a durable write.

Consult the [WebRTC guide](https://developers.openai.com/api/docs/guides/voice-webrtc?api=live), [server controls](https://developers.openai.com/api/docs/guides/voice-server-controls?api=live), [client delegation](https://developers.openai.com/api/docs/guides/live-delegation) and [session events](https://developers.openai.com/api/docs/guides/live-conversations) when binding SDK versions.

### Gemini compatibility

Retain `gemini-live-duplex-1` through Live Interactions and the existing selectable Bidi path. Keep transport framing, authentication, startup history, transcript semantics, tool result scheduling and limits inside their adapters. For Duplex, seed context at creation, respond to a matching function call when appropriate and retain other updates locally. Do not send unsupported discrete text turns or assume mid-session instruction replacement. Apply controls locally and explain any need to reconnect before changing the provider session.

Use the [Duplex guide](https://aistudio.google.com/docs/live-api/duplex) and [Live Interactions reference](https://aistudio.google.com/docs/live-api/live-interactions) for supported operations. Provider behaviour must be checked against the selected versions at implementation.

### Existing source boundaries

The entry points remain `scripts/start_live.sh` and `scripts/live_session.py`. The `scripts/live/` package owns profiles, local serving, session control, evidence coordination, workers and the two independent provider adapters. Its `ui/` directory contains the browser client and audio worklet. `scripts/live_context.py` indexes scoped sources and `scripts/live_store.py` writes the evidence. Prompts 8–12 cover voice, preparation, observation and research.

With a text worker, GPT-Live delegates spoken product questions. The application assembles the selected briefs, active note and recent speech. Claude uses native tools. OpenAI and Gemini text models select operations through structured requests. Local walkthroughs can use indexed excerpts and explicit offline tools.

The coordinator in `live/investigations.py` owns the work queue, budget, cancellation and action journal. `live/inquiry.py` binds each question to the record and permitted tools. A [trusted product adapter](connectors.md) implements reads, isolated actions and recovery by operation ID. The session library enforces workspace identity and a single writer. The UI can close without owning or ending the background queue.

 File names in the [original sketch](live-interviewer-proposal.md) are illustrative.
