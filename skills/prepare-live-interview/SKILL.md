---
name: prepare-live-interview
description: Prepare, inspect or refresh a product brief and a named session brief before a live product feedback walkthrough. Use for interviewer setup, context previews and launching the local interview UI. For analysis of a completed session, use product-feedback-workflow.
---

# Prepare a live product interview

Use the application's brief manager. Read the live interviewer section of its README before changing profiles. The default checkout is `~/opt/product-feedback-workflow`. Respect `PRODUCT_FEEDBACK_WORKFLOW_DIR`, an explicitly selected checkout and the user's current branch. Verify `scripts/start_live.sh --help` includes `--prepare`. If unavailable, locate the checkout containing the OpenAI interviewer. Preserve local changes.

## Find the right product

Use the operator's private manifest or `LIVE_CONTEXT_MANIFEST`. Check the selected product and intended review before reusing a session profile. If missing, inspect the requested product's own charter, baseline, use cases, business documentation and relevant specs. Create a private manifest outside public repositories, following `scripts/live-context.example.json`. Use narrow paths and list only the sources the user intended. Keep private feedback and code separate from product brief inputs.

## Inspect and prepare

```bash
tool="${PRODUCT_FEEDBACK_WORKFLOW_DIR:-$HOME/opt/product-feedback-workflow}"
"$tool/scripts/start_live.sh" "$manifest" --check-context
"$tool/scripts/start_live.sh" "$manifest" --prepare --profile onboarding --objective "Review first project creation"
```

Choose the profile slug and objective for this review. Omit the objective to reuse a saved one. The second command prints private JSON including the local drafts, selected sources, proposed changes and any conflicts. Present a short preview with uncertainties and relevant changes, omitting sensitive material. A request to preview is read-only.

- The local product draft only quotes passages from the sources. Read the sources it cites and write the brief yourself in 500–900 tokens, under the draft's headings, then save it with `--product-brief-file`. State only what the sources support and leave unknowns open.
- Check the product draft for business value, users, use cases, vocabulary and confirmed promises. Keep build, persona and review questions in the session draft. Use the actual evidence. Never infer a persona or objective to fill a blank.
- Use `--prepare --save-briefs` with the same profile and inputs to persist requested drafts. For manual refinements or conflicts, prepare reviewed Markdown in a private location and pass `--product-brief-file` or `--session-brief-file` when saving. Preserve the user's edits. Recheck with `--prepare` and report the saved location.
- Prefer writing the brief yourself over remote synthesis. Only use `--refine product|session|both` with a selected text provider when the operator wants remote synthesis and the source material is appropriate to send. Never print keys or read credential files into the conversation.

## Launch when requested

Run `"$tool/scripts/start_live.sh" "$manifest" --profile onboarding` with the chosen profile. The browser lets the operator select briefs, allowed research, speech frequency and providers before Start. Keep Feedback capture and Quiet unless asked otherwise. Use `--provider local` for an offline typed walkthrough. Leave media permissions, live connection and screen selection to the operator. Use the product launcher when one exists. It can select a trusted connector and restore the correct private workspace. Check the enabled environment and source groups. For an earlier session, list `--sessions` and open `--resume ID` or `--follow-up ID` for review. Do not start a duplicate writer. The operator chooses Stop now, Stop gracefully or Continue in background. The latter two produce a versioned local report. Editorial analysis remains a separate action.
