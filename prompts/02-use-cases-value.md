# Prompt 2 — Use cases, workflows, and user value

Second pass over the same source, using the findings and local IDs from
Prompt 1. Contribute to the same report; do not create a companion document.

## Template

```text
Using the feedback for <PRODUCT> in <SOURCE_MATERIALS> and the findings from
prompt 1, identify the users' goals, workflows, value points, rationale, and
examples that the source actually supports.

Connect the findings to the workflow steps and outcomes they affect, using
the existing FB-... IDs. Explain why the proposed changes matter. Preserve
attribution for significant claims and numbers, and label inferred benefits
as proposals rather than facts or agreed commitments.

Use both recorded speech and visual workflow evidence when video is supplied,
and any accompanying text. Preserve the specific page/section/control and
state for each affected step. Do not turn a visible action into an unsupported
claim about user intent; retain source times and any audio/visual disagreement.
Keep each timestamp tied to the original or derivative asset actually checked;
do not silently merge the clocks of a transcript, remux, audio extract, or clip.

Do not assume this is a sales demo. Include buyer roles, an anchor story, or
demo-specific detail only when relevant and present in the source. If goals
or value points were not discussed, say so and record useful open questions.

Keep this analysis for the Use cases and user impact section of
<SESSION_DIR>/product-feedback-<DATE>.md. Do not create separate documents,
tickets, or external updates.
```

## Expected report content

- Primary goals and use cases: who needs to accomplish what, plus any
  explicitly excluded scenarios.
- Workflows: the relevant steps or click paths actually described or seen,
  with page/section/control locations, state transitions, affected finding
  IDs, and current workarounds. Distinguish demonstrated steps from reported ones.
- User value and impact: the observed or reported consequences of the
  problems, and proposed benefits of addressing them.
- Supporting rationale/examples: preserve concrete examples and quantities
  from the source, with attribution and source references.
- Source limitations: transcription uncertainty, conflicting accounts, or
  facts that need confirmation, as well as unclear video locations, unreadable
  UI text, missing audio, or incomplete video coverage. Record these in the
  report's open questions.

## Quality bar

- Normalize obvious transcription errors only when the correction is
  defensible, and disclose the normalization. Flag uncertain terms.
- Do not silently correct substantive claims (including legal/regulatory
  claims). Mark them as unverified unless checked against an authoritative
  source; cite that source if verification was performed.
- Do not invent personas, savings, market size, urgency, or a narrative to
  fill sections the meeting did not cover.
- Keep speaker attribution and distinguish what was said from analysis.
