# Prompt 3 — Optional demo script and improvements map

Skip this prompt unless the user requested demo planning. General product
feedback does not require a demo narrative. When requested, use the source
and analysis from Prompts 1–2 and add sections to the same results report.

## Template

```text
Using the supported use cases/workflows and feedback for <PRODUCT>, propose
a demo script and show where the findings affect it. Reuse the existing
FB-... IDs. Keep both the script and the improvements map inside
<SESSION_DIR>/product-feedback-<DATE>.md; do not create separate documents
or tickets.

Separate current capabilities from proposed improvements. Label assumptions
and suggested scene timings, and leave unknown click paths or functionality
as questions instead of inventing them. Follow <STYLE_GUIDE_PATH> if provided.
Reuse the detailed page/section/control locations and UI states from the
findings so each proposed scene points to the actual affected product area.
```

## Optional report sections

### Demo script

- Audience, goal, proposed duration, and a coherent example or product entity
  supported by the source.
- Pre-demo checklist, including checks for known problems and workarounds.
- Per scene: goal, supported click path, proposed talk track, and relevant
  finding IDs. Clearly mark steps that require an unimplemented change.

### Demo improvements map

- A scene summary and a mapping from finding IDs to affected scenes.
- Impact: Blocked (the scene cannot be demonstrated), Degraded (friction with
  a workaround), or Future (an enhancement outside the current demo).
- For each mapping: the proposed change, interim workaround, and dependencies.
- Explain any proposed priority change based on demo impact, but do not
  silently replace broader product priorities with presentation preferences.

## Quality bar

- Do not assume every finding belongs in a demo. Mark non-demo findings as
  not applicable and retain them in the main report.
- Keep local IDs, priorities, and recommendations consistent with the report.
- A suggested script is not evidence that its proposed features already exist.
