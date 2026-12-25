# Live interview risks and controls

Lifecycle: active
Role: log
Project: live-interviewer
Updated: 2026-12-25

## 2026-12-21 — Unwanted speech

**Trigger.** The model treats a pause, tool result or reconnect as a turn. A late answer may arrive after the user has moved on.

**Mitigation.** Use restrained instructions and provider settings. Let the browser suppress playback in Listen only. Expire one-off replies on interruption or topic change. Measure audible interruptions separately from generated text.

**Owner.** Conversation and browser maintainers.

## 2026-12-21 — Missing or misleading evidence

**Trigger.** A retry duplicates a note, a correction races a screenshot, or an immediate stop cancels a pending write. An old screenshot can misrepresent the current page.

**Mitigation.** Reserve IDs before capture, correlate timestamps, deduplicate writes and drain accepted observations on stop. Record missing evidence explicitly. Match prior findings by report and ID.

**Owner.** Session storage maintainer.

## 2026-12-21 — Disclosure across boundaries

**Trigger.** Private files enter the wrong product index, an unselected model receives context, or a stale frame survives Privacy pause.

**Mitigation.** Validate product and allowed source roots, display selected processors and scopes before transfer, keep credentials server-side and discard content from paused intervals. Never switch providers on failure. Surface a failed pause immediately and stop capture if necessary.

**Owner.** Provider and context maintainers.

## 2026-12-21 — Context drift

**Trigger.** Large startup catalogues, outdated product claims or a slow lookup influence the next question.

**Mitigation.** Compare brief versions, keep retrieval scoped, reject superseded answers, and restore the active observation and last correction on reconnect. Show uncertainty when references disagree.

**Owner.** Context and research maintainers.
