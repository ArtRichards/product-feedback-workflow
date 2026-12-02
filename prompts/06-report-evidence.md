# Prompt 6 — Optional evidence in the Markdown report

Use only after requested screenshots have been extracted and visually
verified. For strictly single-file delivery, skip this prompt and retain the
recording and/or text citations already in the report, including original
`gs://` locations when cloud objects were analyzed. Video-only input can
produce a detailed report without any exported screenshot files.
Temporary frame/audio checks used to validate findings are not automatically
report assets; they remain in the working directory unless export is requested.

Re-read the report before editing so any user changes are preserved. Reuse
its existing feedback IDs and add evidence to that file, not a separate
document or external comment.

## Template

```text
Add the verified screenshot evidence to the existing
<SESSION_DIR>/product-feedback-<DATE>.md.

Use the report's FB-... IDs and filenames from <WORK_DIR>/timestamps.txt. For each
frame, record the precise checked asset and its timestamp, page/view, specific
section/component/control, relevant state, what is actually visible, and how
it relates to the finding. Use relative links from the
report to the local screenshots. Distinguish a demonstrated problem from
a baseline image that only provides context for a requested improvement.
Keep original/cloud/remux/clip relationships explicit. A timestamp from an
original MKV frame is not automatically a verified timestamp on its MP4
derivative. If evidence uses several assets, identify the source for each row
or group rows by asset.

Preserve user edits, finding IDs, and source citations. Do not silently
change conclusions or priorities; explain discrepancies exposed by the
visual evidence. Keep findings with no usable frame, noting that their
evidence comes from analyzed video/audio or supplied text, as applicable,
or that the requested frame was not found. Preserve detailed textual
locators and change specifications; an image is not a substitute for them.

Do not create tickets, post comments, upload attachments, create another
Markdown document, or require an execution log.
```

## Evidence section example

This illustrates structure only. Replace it with the actual verified results;
do not copy the example finding, time, filename, or observation into a report.

```markdown
## Screenshot evidence

Source asset: [specific filename/path or URI, session date, and relationship
to the original/cloud recording]. Every image below was visually inspected;
timestamps refer to this checked asset's timeline.

| Finding | Timestamp | Page / section / control | Evidence | What it shows / limitation |
|---------|-----------|--------------------------|----------|----------------------------|
| FB-001 | 00:04:52 | Sign in → login form → error beneath password field | [Login error](screenshots/FB-001_login-error_00-04-52.png) | The error is visible; this frame alone does not establish its cause. |
| FB-002 | Frame not found | Location as established in the finding | Original video/audio or text citation | No clear frame exported; retain the actual source evidence and its limitations. |
```

## Quality bar

- Link only to files that exist and were inspected. Resolve paths relative
  to the report so the session folder can be moved as a unit.
- For behavioral bugs, use working/broken states if available, but do not
  claim a still image proves an interaction or root cause it cannot show.
- For feature requests, label the image as the current baseline, not an
  implemented improvement.
- Captions identify the precise page section/control and match the report's
  location index. Keep surrounding labels/landmarks where possible so a
  cropped frame does not make the target ambiguous.
- Keep filenames and corrected times synchronized with `timestamps.txt`.
- Preserve the checked asset's source alias and timeline alongside its
  original/GCS provenance; do not infer alignment from differing durations.
- If a frame supports multiple findings, reference the same file from each
  applicable ID; there is no need to duplicate it.
- Missing screenshots do not invalidate source-backed feedback. Record the
  limitation and finish the report.
