# Prompt 1 — Extract feedback and proposed priorities

Use the available source evidence from Phase 1: ingested video (audio and
visual observations), supplied transcript/notes, or both. Video-only input
does not require a separate transcript. This is an analysis pass for one
report, not a separate to-do document.

## Template

```text
Analyze the product feedback for <PRODUCT> using <SOURCE_MATERIALS>.
Identify the specific problems, improvement requests, user impact, and
recommended next steps supported by the source.

Assign each distinct actionable finding a stable local ID: FB-001, FB-002,
and so on. Merge duplicate mentions, retaining their evidence and any
conflicting viewpoints. Distinguish observed behavior, speaker-reported
problems, requests, and analyst suggestions.

Propose P0/P1/P2 priorities with reasons, or mark Untriaged where impact is
unclear. Capture dependencies, workarounds, explicitly excluded items, and
questions that need answers. Keep unknown owners and deadlines unknown.

Use timestamps and speaker attribution where present. If the source has no
timestamps, cite a heading, line reference, or short excerpt instead.

For video, reference the source path/URI and the specific asset/timeline
actually checked. Distinguish spoken reports from visible behavior and label
model-derived observations unless independently checked. Preserve source
discrepancies and coverage gaps.
For several recordings, retain each source identity and its own timestamps;
V001 from one recording is not the same evidence as V001 from another.
For originals and remuxed/cloud/audio/clip derivatives, retain their relationship
but do not assume identical clocks or infer an offset from duration differences.

For every UI fix or feature change, locate the exact page/view, tab, section,
component/control, labels/landmarks, and relevant UI state. Describe current
behavior, the requested outcome, and exactly what should change at that
location. Distinguish an existing UI target from a proposed new placement.
Include location-specific verification steps, and mark missing details as
open questions rather than inventing routes, selectors, labels, or behavior.

Keep this analysis for <SESSION_DIR>/product-feedback-<DATE>.md, to be
consolidated using prompt 4. Do not create a separate document, tickets,
external comments, or an execution log.
```

## Expected report content

- Context: who provided feedback, what was reviewed, and any explicit scope
  or timing constraints. Mark missing context as unknown.
- Findings: ID, concise title, category (bug, usability, feature, content,
  configuration, or another source-appropriate category), evidence status,
  affected user/workflow, proposed change, and source reference.
- Detailed location and change specification: existing page/view, evidenced
  navigation, enclosing tab/section/panel/card/dialog, exact control or table
  column/row, nearby landmarks, UI state, trigger, and observed/reported
  outcome. Then specify the desired behavior and exact proposed change.
  Identify the location of a trigger separately from where its effect occurs.
- Feature placement: distinguish observed anchors from proposed elements;
  specify the proposed section, placement relative to known controls, and
  interaction/outcome. Do not describe a requested feature as already present.
- Page/section index: map each UI location to its finding IDs. One finding
  may affect multiple locations; list each with its specific change. Keep
  non-UI and unresolved locations explicit rather than forcing a page mapping.
- Priorities: P0 blocks a core workflow or explicit session goal; P1 causes
  significant friction or offers high value with a workaround; P2 is a
  lower-impact enhancement or explicitly deferred work. Use `Untriaged` when
  the source cannot support an impact assessment.
- Verification: an observable outcome for checking each recommendation,
  with setup, actions, and expected results at the named page section;
  clearly label it as proposed unless the source explicitly agreed to it.
- Dependencies and next steps: refer to other findings by ID; distinguish
  stated dependencies from analyst-proposed sequencing.
- Confirmed non-items and open questions: preserve exclusions and uncertainty
  instead of converting them into actionable work.

## Quality bar

- Every source-based finding must be traceable. Analyst suggestions must be
  explicitly labeled and tied to the evidence that motivated them.
- Do not call a problem visually confirmed unless the relevant recording or
  screenshot was actually inspected; otherwise attribute it as reported.
  Model-generated notes alone must not be described as independent visual
  verification, and missing screenshot files do not mean video was not used.
- Use the source checks from Phase 1 to correct uncertain OCR, speech, and
  time ranges. Temporary verification files are not additional deliverables.
  Leave unresolved details explicit instead of presenting them as confirmed.
- Precise location matters more than a generic fix title. Use containing
  sections and visible labels to distinguish repeated controls; "top right"
  alone is insufficient. Capture location uncertainty and what would resolve it.
- Label current location, requested change, and analyst-proposed design
  separately. Do not invent code filenames or selectors from a recording.
- A feature affecting several pages needs per-page changes, not a vague
  global instruction. A non-UI finding should name the workflow/system scope.
- Priority is not effort, certainty, or a delivery commitment. Do not infer
  implementation cost, ownership, or deadlines from silence.
- Keep IDs stable through later analysis, even when the ranking changes.
- If the source contains no actionable feedback, report that honestly rather
  than inventing a list.
