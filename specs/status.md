# Live interviewer — project overview

Lifecycle: active
Role: status
Project: live-interviewer
Updated: 2026-12-25

Related:
- references: architecture.md

The interviewer records feedback, investigates the workflow behind each observation and saves versioned reports. A product can provide live reads and isolated experiments through a trusted adapter. The browser, CLI and companion skill share private briefs. The live conversation defaults to GPT‑Live‑1.2 with Feedback capture and Quiet. Gemini remains selectable. The recorded-video helpers retain their existing model default.

Start with `./scripts/start_live.sh --provider local` for an offline walkthrough or supply a private manifest for a product review. See the [runbook](env-and-tooling.md) for the operator and test commands.

## Read first

The [original design response](live-interviewer-proposal.md) is a verbatim record. Its suggested delivery stages are historical. The operator subsequently chose a single implementation without a tracker. The foundation documents capture that decision and the behaviour to preserve.

The central constraint is that a silent interviewer must still capture useful evidence. The application owns the record, the conversational model follows the walkthrough, and a separate model can analyse the results later.

## Investigations and session history

The [25 December product idea](live-investigations.md) and [five use cases](use-cases.md) record the requirements. The [connector guide](connectors.md) covers the private adapter boundary and [runbook](env-and-tooling.md) covers stop, recovery, previous sessions and reporting. See the [operator feedback](feedback-log.md) for the original requests.

## Implementation handoff

| For this question | Start here |
|---|---|
| What must the operator experience? | [Charter](charter.md) and [interview controls](scope-and-constraints.md) |
| What does the application own? | [Architecture](architecture.md) and [interfaces](stakeholders.md) |
| How are the briefs, research and evidence handled? | [Context and evidence](data-plan.md) |
| Which choices were intentional? | [Decisions](decision-log.md) and [alternatives](options-comparison.md) |
| How do I run it? | [Readiness](definition-of-ready.md) and [existing checkout](env-and-tooling.md) |
| How will we know it works? | [Acceptance walkthrough](test-strategy.md), [risks](risks.md) and [open checks](followup-log.md) |

Use the [full index](INDEX.md) for all foundation documents. See [open checks](followup-log.md) for the boundary between synthetic tests and live verification.
