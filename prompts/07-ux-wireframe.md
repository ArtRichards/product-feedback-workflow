# Prompt 7 — Example UX wireframe (optional)

Use this only when the user asks for an example UX or a wireframe based on
the session. It turns the finished report into a clickable wireframe for the
designer and product owner to react to. It is not a design specification and
doesn't replace the designer's own work.

## Template

```text
Using <SESSION_DIR>/product-feedback-<DATE>.md for <PRODUCT>, build an example
wireframe of the expected flow as a Claude Design canvas.

Start with the Artifact quickstart (intent "design"), then create the canvas
from the Design type. Make one flow-overview artboard plus one artboard per
step of the report's Expected flow, in order. Link the step list and the
Continue buttons between artboards so the flow can be clicked through in Play.

Put on each screen only what the report supports: the step's task, the
existing controls it reuses (labels as verified in the report), and the
findings that change it, marked with their FB IDs on the overview. Show the
states the findings call for (missing, not blocking, come back later,
chosen route, and so on). Where the report leaves a decision open, show a
labelled placeholder rather than picking an answer.

Replace every name, document number, date, address or amount read from a real
document with a placeholder such as [Surname] or [amount]. Use counts and
labels from the product only where they are not personal.

Follow any design constraints from the session (typeface, density, screen
size). Otherwise use a plain greyscale wireframe style with one accent colour,
real form controls and 44 px touch targets.

Copy the canvas source into <SESSION_DIR>/wireframe/ and link the canvas from
the report. Do not create tickets or share the canvas.
```

## Expected content

- **Flow overview artboard.** The steps in order, with who does each step
  and when it's finished. Include a note on going back, the controls present
  on every screen, and the decisions still open.
- **Step artboards.** Laptop width (1280 px) unless the session said
  otherwise. The shared top bar and step list on every screen, the current
  step highlighted, and statuses on the others.
- **Interactivity.** Only where it shows a decision: choosing a route,
  switching between two example checks, or opening a panel.

## Quality bar

- Every element traces to the report: a finding, a verified existing
  control, or the expected flow. No invented features or statistics.
- Placeholders are used for all personal values, and open decisions stay
  visibly open.
- Rationale goes in the reply or the report, not on the artboards. One
  short canvas note may say what the wireframe is and how to use Play.
- Tell the user the canvas is private until they share it.
