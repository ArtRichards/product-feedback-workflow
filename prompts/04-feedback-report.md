# Prompt 4 — Write the product feedback report

This is the final output step for the default workflow. Consolidate Prompts
1–2 and any explicitly requested demo planning into one Markdown file. Do not
create tickets, epics, external comments, separate analysis docs, or a log.

## Template

```text
Consolidate the feedback analysis for <PRODUCT> into
<SESSION_DIR>/product-feedback-<DATE>.md.

This Markdown report is the only required deliverable. Include the results:
context, summary, prioritized findings, a page/section index, detailed change
specifications, use cases and user impact, recommended next steps and
dependencies, confirmed non-items, and open questions.

Reuse the local feedback IDs assigned during analysis. Every actionable
finding must have a source reference, proposed priority and rationale, user
impact, recommended change, and a verifiable outcome. Attribute reported
problems; distinguish them from observations and analyst suggestions.

For every UI fix or feature recommendation, be very specific about the page,
tab, section, component/control, visible labels or landmarks, and state.
Describe the current behavior, requested outcome, exact proposed change,
placement/scope, and verification at that location. Clearly separate existing
UI facts from proposed new elements. A short task title or "improve this page"
is not sufficient. If a location is unknown, say what must be confirmed;
do not invent routes, selectors, labels, source files, or interaction details.

Include demo planning only if requested. Include screenshot evidence only
if requested and actually verified. Use recording timestamps and detailed
textual locators for video-backed findings even when no images are exported.
Video is a primary source: include the ingested speech and visual findings,
with original recording references, review method, modalities, and coverage.
For cloud video, cite the original gs:// URI rather than only the temporary
Gemini file reference. Preserve distinct source identities and timelines when
combining several recordings, including any failed or unreviewed sources.
Identify original and derivative assets separately, such as an original MKV,
its cloud MP4, extracted audio, or clips. Name the asset actually checked for
each timestamp; preserve its relationship to the original source without
inventing alignment or a fixed offset from differing durations.
Use accompanying transcript/note citations when supplied; do not require them
for video-only input. Label model-derived evidence and incomplete coverage
honestly. Text-only sessions do not require video analysis.

Keep unknowns explicit. Do not invent owners, deadlines, implementation
estimates, agreed decisions, evidence, or findings to fill the structure.
Exclude command logs, prompt history, credential details, and ticket metadata.
Do not create or update any external work items.
```

## Report structure

Use the structure below. Text in square brackets is guidance to replace, not
literal report content. Repeat the finding detail for each real item; remove
sample rows and optional sections that do not apply. If a required section
has no supported content, briefly say so. If no actionable findings exist,
omit the empty table/details and state that clearly.

```markdown
# Product Feedback — <PRODUCT>

## Context and sources

- Session date: [known date, or unknown; label the report date separately]
- Context and scope: [what was reviewed and any explicit constraints]
- Sources: [original paths/URIs, identified remux/audio/clip derivatives and their relationships, speakers if known, and citation convention]
- Evidence coverage: [video/audio, text, or both; method, analyzed video ranges, sampling/coverage limits, and independently checked segments if any]
- Source alignment: [asset-specific clocks and measured durations/start times, verified offsets only, and unresolved alignment/disagreements]

## Summary

[The key findings, user impact, and recommended focus. Distinguish reported
concerns from observed behavior and recommendations.]

## Expected flow

[Optional. Include when the session agreed how users should move through the
product, or the user asked for the flow. Use a table with the columns Step,
Who, What the user does, Finished when, and What exists today, with each step
citing its source time and finding IDs. Below it, note how going back works
and any disagreement between participants.]

## Decisions for [owner]

[Optional. Include when choices are left to the product owner. Five plain-
language questions at most, each answerable yes/no or in a few words, each
with a recommendation and `Answer: ____`. No jargon or finding-ID shorthand
in the question itself.]

## Prioritized findings

Priorities are proposed: P0 blocks a core workflow or explicit session goal;
P1 is significant friction/high value with a workaround; P2 is lower-impact
or deferred work; Untriaged needs more information.

| ID | Finding | Page / section | Category | Evidence status | Priority | Impact / rationale |
|----|---------|----------------|----------|-----------------|----------|--------------------|
| FB-001 | [concise finding] | [specific location / not established / non-UI] | [bug / usability / feature / other] | [observed / reported / requested / model-derived / suggestion] | [P0 / P1 / P2 / Untriaged] | [why it matters] |

## Page and section index

| Page / view | Section and component | Findings | Changes in this location |
|-------------|-----------------------|----------|--------------------------|
| [evidenced page title] | [tab → section → control/landmark] | [FB-001] | [specific change; mark proposed new placement] |

[Include every affected UI location, including downstream views. Group
non-UI findings and unresolved locations separately instead of guessing.]

## Detailed findings and change specifications

### FB-001 — [Finding title]

- Evidence and source: [specific checked asset and its source path/URI + spoken/visual times, or text heading/line/excerpt; original/derivative relationship, review method, and uncertainty]
- Affected user/workflow: [who is affected and where]
- Priority rationale: [impact, any uncertainty, and why this proposed rank]

#### Existing page, section, and state

- Page/view and navigation: [product area, visible title, evidenced path/breadcrumb/route; unknown if not established]
- Precise section/component: [enclosing tab, section/panel/card, table/row/column or modal, and exact control label where readable]
- Location landmarks: [containment and nearby headings/controls that distinguish this instance; not just "top right"]
- Relevant state: [active tab/filter, selected item, expanded panel, modal, scroll position, role/viewport if evidenced]
- Trigger and affected destination: [where the action starts and where its effect appears, if different]
- Location evidence/confidence: [source/time that establishes this locator; unreadable/ambiguous details to confirm]

#### Current behavior and requested outcome

- Current behavior: [specific action/state and actual result; separate observed behavior from a speaker's report]
- Problem and impact: [why that behavior or missing capability matters in this section]
- Requested outcome: [what the source asks to happen; label inferred expectations]

#### Detailed fix or feature change

- Target and placement: [existing component to change, or explicitly proposed new element and its location relative to observed anchors]
- Exact change: [what changes in layout, content, controls, interaction, or data display; distinguish source requirements from analyst proposals]
- Interaction and state behavior: [relevant trigger, inputs, outcome, and success/error/empty/loading states; unsupported requirements remain questions or labeled proposals]
- Scope: [other affected locations with their changes; boundaries or unchanged areas if established]
- Workaround: [known workaround, or none established]
- Dependencies: [existing FB-... IDs or a named prerequisite; distinguish proposed sequencing]
- Ownership/timing: [only what was stated; otherwise not assigned / not specified]

#### Location-specific verification

1. [Setup and navigation to the exact page/section; label proposed steps.]
2. [State or action on the named component/control.]
3. [Observable expected outcome at the affected location.]
4. [Relevant alternate state/regression checks, if justified; label proposals.]

- Open details before implementation: [missing locator, behavior, requirement, or evidence and how to confirm it]

## Use cases and user impact

[Supported user goals, workflow steps, value points, and examples. Connect
them to finding IDs and cite the source for material claims.]

## Recommended next steps and dependencies

[An ordered action list using finding IDs. Explain prerequisites, validation
needed for Untriaged items, and which actions are proposed versus agreed.]

## Confirmed non-items and deferred scope

[What was explicitly excluded, by whom/where, and why. Distinguish rejected
items from deferred actionable findings that retain their IDs above.]

## Open questions and source limitations

[Unanswered questions, conflicting feedback, uncertain terms, unverified
claims, missing page/section details, and any audio/visual or source-coverage
limitations affecting the conclusions.]
```

If requested, append `## Demo script` and `## Demo improvements map` using
[Prompt 3](03-demo-script-and-map.md), or `## Screenshot evidence` using
[Prompt 6](06-report-evidence.md). They remain sections of this same report.
Omit `## Expected flow` and `## Decisions for [owner]` when they don't apply.
If a wireframe was made ([Prompt 7](07-ux-wireframe.md)), link it from the
Summary.

For non-UI findings, replace the UI-specific detail headings with the
affected workflow/system context and its proposed behavioral change; do not
invent a page. For unresolved UI locations, retain `Location not established`
and the necessary follow-up rather than implying the fix is implementation-ready.
Omit inapplicable state/check fields, not relevant detail. The report should
be detailed enough to locate and evaluate each change without a screenshot.

## Completion checks

- The report stands alone as product feedback; there is no tracker setup or
  ticket key needed to understand or act on it.
- Summary/detail IDs and priorities agree; all dependency references resolve.
- The page/section index and per-finding locations agree. Each UI change has
  a reproducible locator, current-versus-desired behavior, exact change scope,
  and location-specific verification, or explicit missing details to resolve.
- New feature placement and analyst-added behavior are labeled proposals;
  exact UI labels and observed facts are not invented. Repeated controls and
  cross-page effects are distinguished.
- Each finding is supported and actionable, with uncertainty made explicit.
- Video-backed findings include original recording times and review method,
  whether or not screenshots exist. Missing screenshots do not imply text-only
  evidence. Failed or partial video ingestion is not presented as full coverage.
- Every timestamp identifies the asset/timeline actually checked. Original
  frame times are not mislabeled as cloud-remux times; measured durations and
  known offsets are distinguished from assumptions. Correct confirmed model
  transcription/OCR errors and keep remaining uncertainty explicit.
- The report preserves confirmed exclusions and does not invent missing data.
- Only requested optional sections/assets are present. All links resolve and
  no template placeholders or example findings remain.
- Deliver the Markdown file path. Do not produce a separate execution log,
  create additional results files, or publish external updates.
