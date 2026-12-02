# Prompt 5 — Optional screenshot timestamp extraction

Skip this prompt unless screenshot export was requested. Video ingestion
for the main report is handled earlier by [Prompt 0](00-ingest-video.md),
even for Markdown-only output. This prompt only locates still-frame candidates
for existing findings. It is not required for temporary source spot-checks
in Phase 1. Use Gemini here only with an approved upload or registration;
timestamps can also be located with an approved local viewer.
For a cloud recording, the GCS registration variant in
[WORKFLOW.md](../WORKFLOW.md) can locate frame candidates without downloading
the source; actual frame extraction still needs an authorized local copy.
Do not create that copy unless screenshot export is requested.
Any separate download for source verification also requires an authorized
purpose; retain the actual asset/timeline used for each check.

Build a moment list from the findings in `product-feedback-<DATE>.md`, using
local IDs such as `FB-001_login-error`. Include the exact page/section/control
and relevant UI state from each finding. Use timestamp hints from the video
ingestion or a supplied transcript, preserving their respective clocks.
Several moments can support one finding; give each a distinct moment name.
The model locates candidates; it does not verify the findings.

## Template

```text
This is a <DURATION>-minute screen-share recording of a product walkthrough
of the <PRODUCT> platform (<MEETING_CONTEXT>, <DATE>). The participants
navigate the platform UI while discussing improvements.

For each numbered moment below, find where the described UI is clearly
visible on screen and return ONE precise timestamp (format HH:MM:SS) at which
a single video frame best shows the described state: page fully rendered, no
mid-scroll blur, no transient menu covering the relevant area unless the menu
itself is the subject. Approximate spoken-audio anchors are given as hints;
the best on-screen moment may differ from the hint by up to a minute.
Include the relevant page heading, enclosing section, and nearby landmarks
where possible so the target control can be identified without guessing.
Use the attached asset's timeline and stay within its known duration. If
hints refer to an original, remux, audio extract, or clip with another clock,
use only a supplied verified mapping; do not infer an offset from durations.

Moments to find:

1. FB-001_login-error: The login form with the reported error message fully
   visible (hint: use an established recording-time range, or omit if unavailable).
2. ...

Output format - return ONLY a machine-readable list, one line per moment, no
prose before or after:
<id>|<HH:MM:SS>|<one-line description of exactly what is visible in that frame>

If a moment never appears clearly on screen, return:
<id>|NOT_FOUND|<brief reason>
```

Replace the example moment with the actual report findings, and omit unknown
duration/context rather than guessing. Use filename-safe moment IDs containing
only letters, digits, hyphens, and underscores. Do not include pipe characters
in descriptions, because they delimit fields in the timestamp file.

## Invocation

Use the prepared environment and
[safe key-loading function](../TOOLS.md#load-the-gemini-key-without-printing-it)
from the workflow. Save the filled template in the working directory. For GCS:

```bash
run_feedback_video "<GCS_URI>" --gcs-project "$GOOGLE_CLOUD_PROJECT" \
  --prompt-file "<WORK_DIR>/screenshot-prompt.txt" --model "${GEMINI_MODEL:-gemini-3.8-flash}" \
  --output "<WORK_DIR>/timestamp-candidates.txt"
```

For the direct temporary-upload alternative, pass `<VIDEO_PATH>` instead of
`<GCS_URI>` and omit `--gcs-project`. Do not read an arbitrary notes file as a
bare key or print credentials. `--model` can select another available model.

`--output` saves the response without progress messages. Normalize the candidate
rows into `<WORK_DIR>/timestamps.txt`; do not feed unvalidated model output
to the frame extractor. These are optional working files, not additional
Markdown reports. Choose a new output path if it already exists. The command
leaves GCS objects and registration references untouched. For direct local
uploads, default cleanup applies; add `--keep` only if retention is intended.
An accessible retained local upload can be re-prompted with
`scripts/analyze_existing.py`, which has a different CLI interface.

## Normalize and verify

- Require `HH:MM:SS` within the recording's duration. Ambiguous formats need
  confirmation against the video/transcript before conversion.
- Identify the exact local asset used by the frame extractor. If it differs
  from the analyzed GCS/remuxed asset, verify alignment or find the moment on
  the local asset directly; do not transfer timestamps blindly.
- Keep `NOT_FOUND` rows so unavailable evidence is explicit; the frame script
  skips them. Ensure the file ends with a newline.
- Remove Markdown fences, commentary, or other non-row output.
- Preserve the report ID and moment name in each row. For example,
  `FB-001_login-error|00:04:52|Error visible beneath the login form` produces
  `FB-001_login-error_00-04-52.png`.
- View every extracted frame. Re-locate loading states, blurred views, or
  incorrect moments; never treat the model's description as proof.
- Continue with [Prompt 6](06-report-evidence.md) to add verified evidence to
  the same Markdown report. If screenshot lookup is unavailable, retain
  already analyzed video/audio or text evidence and note the limitation.
  Do not confuse a missing screenshot with missing primary-source analysis.
