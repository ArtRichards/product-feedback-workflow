# How to verify the interview experience

Lifecycle: active
Role: outline
Project: live-interviewer
Updated: 2026-12-25

Related:
- references: scope-and-constraints.md

## Acceptance walkthrough

Use a fictional product, a synthetic screen and a scripted reviewer. Measure what reaches the speakers and what persists on disk. A model transcript alone cannot show whether the user was interrupted.

| Situation | Observable result |
|---|---|
| Start in Feedback capture and Quiet. Browse for 60 seconds and pause for ten seconds mid-idea. | No greeting, filler, screen narration or repeated prompt. The resumed thought is recorded as one note. |
| Describe three distinct problems without requesting a response. | Three attributable notes appear even with no assistant speech or note tool calls. |
| Leave a minor detail open and then clarify it. | The pending question disappears. A material unresolved ambiguity allows at most one focused question at a natural break. |
| Ask for one design opinion, then continue. | One answer. The previous mode and frequency remain in effect. A persistent verbal mode change updates the visible setting. |
| Interrupt a reply, then select Listen only. | Old audio never resumes. Silence continues until explicitly invited. Suppressed output is absent from the conversation record. |
| Interrupt a muted reply mid-replay, then play it again. | The unheard ending stays out of the transcript and events until the complete attempt. Both attempts refer to the same reply ID. |
| Select Listen only while a model is still deciding whether to speak. | The note saves. The late result cannot grant speech or change the settings. |
| Describe two screens in one thought. | Match notes to source parts even if returned in reverse order. A missing frame never shifts another note’s image. |
| Correct a note ten minutes later, then reconnect. | Same ID, updated observation, latest correction and open issue restored. No greeting or duplicated events. |
| Ask a product question and change topic before a delayed result arrives. | Only the permitted scope was searched. The old result cannot interrupt or alter the new topic. |
| Pause on a private page, resume and save with a pending still. | No new paused media leaves the browser or becomes evidence. Save settles outstanding work and marks any missing frame. |
| Hand off the result. | Another model can trace statements, corrections and evidence into one report without promoting a suggestion to a user decision. |

## Context and tool checks

- Delegate a follow-up that names no sources. Verify Claude receives the checked briefs and recent speech, can search shared behavior in code and archived milestones, and can read surrounding lines by reference. Check that unchecked sources stay unavailable and a privacy pause stops follow-up calls.

- Exercise UI and skill against the same manifest. A first run generates missing briefs. A second unchanged run makes zero generation calls. Change a source, remove another and edit the same paragraph manually. Verify the diff, preservation of edits, source warnings, independent inclusion and reconnect with the earlier revision.
- Index two historical reports with the same local finding ID. Confirm independent evidence, scoped search and excerpts containing the matching terms. Ensure archives, unselected roots and generated context cannot leak into broad results.
- Call the update tool through the live dispatcher, including malformed arguments, duplicate delivery and unknown IDs. Confirm exactly one result per call, preservation of accepted edits and clear failures.
- Replay concurrent transcript fragments, delayed screenshots, disconnection, out-of-order results and stop. Validate speaker attribution, idempotent writes and recovery. Vary ordering and wording beyond the examples.
- Run the same session contract through each provider adapter with only its own dependencies configured. Verify Gemini receives supported messages and disabled providers receive no requests.

## Investigation and recovery checks

Run `tests.test_investigations` with the live dependencies. Verify that a different manifest with the same product name cannot read the first product's sessions. Interrupt a submitted action, exercise a stop downgrade and recover without another submission. Close the UI before the background queue finishes. Confirm the earlier report is unchanged after a new revision. In the browser test the three choices, record switching, evidence inspection, consent on resume and a follow-up interview.

## Verification approach

| Area | Proposed coverage | Evidence |
|---|---|---|
| Foundation and CLI documentation | Lite | Managed document check and source snapshot comparison |
| Context, UI and observation behaviour | Standard | Unit tests, real file operations, browser replay and a walkthrough |
| Media routing, credentials, privacy and concurrent saves | Additional targeted checks | Inspect network destinations, blocked intervals, recovery after injected faults and actual playback |

The offline suite exercises the application with synthetic fixtures and provider boundaries. The [runbook](env-and-tooling.md) records current commands. Use the focused suite during edits and full discovery for the integrated change. Recheck on changes to code, dependencies, prompts, fixtures or configuration. Record timing and any unverified paths with the result.

Use real storage, indexing and policy logic. Simulate external model transports and device faults offline. Keep browser replays local with synthetic media, temporary directories and separate profiles. Save diagnostic captures outside the checkout. No existing hidden, scheduled deep or browser gate is assumed. A live provider walkthrough is a distinct check and can incur charges. Use an authorised test account and synthetic material. Escalate a proposed change that would widen data access, introduce a provider or destructively migrate evidence.
