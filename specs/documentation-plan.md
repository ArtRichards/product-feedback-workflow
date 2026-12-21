# Documentation and implementation handoff

Lifecycle: active
Role: plan
Project: live-interviewer
Updated: 2026-12-21

## Reading guide

Start at the [project overview](status.md). Use the [charter](charter.md) for intent, [scope](scope-and-constraints.md) for interview behaviour, [architecture](architecture.md) for component boundaries and [data plan](data-plan.md) for the private session contract. The [verification walkthrough](test-strategy.md) describes the desired result of the single implementation pass.

## Documents to maintain with the implementation

| Location | Reader and responsibility | Update when |
|---|---|---|
| `README.md` and `scripts/start_live.sh` help | Application maintainer explains startup, provider selection, costs, privacy controls and saving | Launch options or defaults change |
| `TOOLS.md` and `WORKFLOW.md` | Workflow maintainer explains local research and how to analyse a saved interview | Inputs, evidence fields or report handoff change |
| `scripts/live-context.example.json` | Context maintainer supplies a fictional, minimal manifest | Source scopes, brief selection or profile storage change |
| `prompts/08-live-interviewer.md` and worker prompts | Prompt maintainer separates voice, observation and research behaviour | Responsibilities or allowed tools change |
| Personal marketplace companion skill | Skill maintainer wraps the same preparation commands as the UI | Preparation interface or compatibility changes |
| `specs/` | Project owner records dated decisions, updates risks and checks links | A design choice changes or is verified |

## Boundaries

Keep the original [response](live-interviewer-proposal.md) unchanged, including its illustrative UI, historical delivery suggestion and closing statement. Record revisions in the [decision log](decision-log.md). Use only fictional examples in public documentation.

The project overview supplies the coding handoff. This documentation pass is confined to the foundation tree. No repository-wide agent instructions, launcher changes, companion skill installation or reporting changes are part of it.
