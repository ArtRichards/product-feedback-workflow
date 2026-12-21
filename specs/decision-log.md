# Live interviewer design decisions

Lifecycle: active
Role: log
Project: live-interviewer
Updated: 2026-12-21

The operator chose a quiet interviewer and separate analysis. The technical design below records how the application can support that experience.

## 2026-12-21 — Operator direction

- Put a quiet product researcher alongside the operator. Allow a temporary opinion or persistent design review. Keep routine research silent.
- Generate missing product and session briefs, review freshness on every start, retain manual changes and make the briefs visible and selectable.
- Prefer OpenAI live audio and video while keeping Gemini usable. Hand the saved session to a conventional model later.
- Retain the previous response verbatim. Keep foundation documents for a future single implementation pass. The original delivery table is historical.

## 2026-12-21 — Design defaults

The [selected approach](options-comparison.md) uses one application-owned record. An independent observer extracts evidence during silence. Provider adapters expose capabilities and the local controller enforces playback and tool permissions. Use a private file tree alongside the manifest and preserve existing session exports.

The choice of worker models, exact token thresholds and module names can change with evidence. Provider selection, operator edits and the separation between feedback and interviewer opinion must survive those changes.
