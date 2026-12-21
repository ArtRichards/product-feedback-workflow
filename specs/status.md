# Live interviewer — project overview

Lifecycle: active
Role: status
Project: live-interviewer
Updated: 2026-12-21

Related:
- references: architecture.md

The project is at the design stage. The operator wants one implementation pass after a separate request. The starting point is the Gemini browser interviewer on `feat/live-interviewer` at `508b86f`. The current `main` branch contains the reporting workflow. Preserve its newer video analysis defaults when bringing the work together.

## Read first

The [original design response](live-interviewer-proposal.md) is a verbatim record. Its suggested delivery stages are historical. The operator subsequently chose a single implementation without a tracker. The foundation documents capture that decision and the behaviour to preserve.

The central constraint is that a silent interviewer must still capture useful evidence. The application owns the record, the conversational model follows the walkthrough, and a separate model can analyse the results later.

## Implementation handoff

| For this question | Start here |
|---|---|
| What must the operator experience? | [Charter](charter.md) and [interview controls](scope-and-constraints.md) |
| What does the application own? | [Architecture](architecture.md) and [interfaces](stakeholders.md) |
| How are the briefs, research and evidence handled? | [Context and evidence](data-plan.md) |
| Which choices were intentional? | [Decisions](decision-log.md) and [alternatives](options-comparison.md) |
| Where does implementation begin? | [Readiness](definition-of-ready.md) and [existing checkout](env-and-tooling.md) |
| How will we know it works? | [Acceptance walkthrough](test-strategy.md), [risks](risks.md) and [open checks](followup-log.md) |

Use the [full index](INDEX.md) for all foundation documents. The design is recorded. Implementation awaits the operator’s request.
