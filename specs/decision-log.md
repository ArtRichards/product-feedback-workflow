# Live interviewer design decisions

Lifecycle: active
Role: log
Project: live-interviewer
Updated: 2026-12-25

The operator chose a quiet interviewer and separate analysis. The technical design below records how the application can support that experience.

## 2026-12-21 — Operator direction

- Put a quiet product researcher alongside the operator. Allow a temporary opinion or persistent design review. Keep routine research silent.
- Generate missing product and session briefs, review freshness on every start, retain manual changes and make the briefs visible and selectable.
- Prefer OpenAI live audio and video while keeping Gemini usable. Hand the saved session to a conventional model later.
- Retain the previous response verbatim. Keep foundation documents for a future single implementation pass. The original delivery table is historical.

## 2026-12-21 — Design defaults

The [selected approach](options-comparison.md) uses one application-owned record. An independent observer extracts evidence during silence. Provider adapters expose capabilities and the local controller enforces playback and tool permissions. Use a private file tree alongside the manifest and preserve existing session exports.

## 2026-12-21 — Review fixes

Operator review found that the speaker depended on a short phrase list, the offline product brief was unreadable, spoken setting changes had to be a whole utterance and a thought was cut at each pause. The operator asked for usable behaviour without over-limiting phrases.

- The browser holds provider speech instead of discarding it. A late permit plays a reply from its first word, and the operator can play a muted or interrupted reply. Operator speech during or after a reply makes it ineligible for automatic release.
- Quiet opens the speaker after any direct question or request. Listen only requires a request addressed to the interviewer. The observer returns `addressed`, `mode` and `frequency` so other wording still works a few seconds later.
- A continuation within six seconds of a question keeps the invitation. Speaking over a reply still ends it.
- The recorder groups transcript fragments into one thought before extraction and passes the preceding speech as context. Privacy pause keeps a buffered thought verbatim.
- The offline product draft quotes whole passages filed by their source heading. Summarising stays an explicit action and is offered on the brief card.
- Gemini cannot be given a line to say mid-session, so a clarification is shown on screen and kept under Questions.

The choice of worker models, exact token thresholds and module names can change with evidence. Provider selection, operator edits and the separation between feedback and interviewer opinion must survive those changes.

## 2026-12-21 — Verified corrections

- An operator control change supersedes older speech decisions. Preserve the earlier speaking frequency across mode changes during Listen only. Keep explicit typed feedback even if its wording resembles a command.
- Each buffered reply has a stable ID. A separate playback record tracks the duration of each attempt. An interruption with no reliable caption timing marks the wording unverified. Unheard words stay out of subsequent observer context.
- Cancel the draft timer as soon as the user continues speaking. Keep up to four numbered speech parts with their own timestamps and optional stills. Attach a frame only to the matching part. A verbatim note covers the whole group.
- Keep manifest-backed profile ownership stable. For direct CLI use, bind the workspace to its product and resolved sources. Leave earlier unscoped files in place for deliberate import.
- Give each section a chance to contribute before adding more quotes. Include headings and separators in the local draft budget. Preserve literal identifiers and omit claims too long to quote intact.

## 2026-12-25 — Investigation ownership and stopping

- The researcher treats a concrete field as an example of a wider task. The live model delegates user questions. An independent queue investigates feedback silently.
- The operator chose named operations and constrained read-only queries, plus experiments isolated from the demonstrated record. The local coordinator enforces tool groups and limits. New products supply their own [adapter](connectors.md).
- Stop now skips report generation. Graceful stop uses existing evidence. Background completion drains the current queue. Closing a tab before choosing a mode requests graceful stop.
- Use session-local observation IDs across resume, preserve earlier reports, and reconcile interrupted experiments by their recorded identity. A linked follow-up has its own IDs. Previous session search is a separate choice.
