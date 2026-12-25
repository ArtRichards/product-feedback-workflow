# Investigate product feedback during and after a walkthrough

Lifecycle: draft
Role: idea
Project: live-interviewer
Updated: 2026-12-25

Related:
- references: use-cases.md

A product owner points to two values on a screen and asks, “Why can’t I pick one?” The interviewer should connect that field to the shared selection rule, check what the running application actually used, and investigate a possible discrepancy without interrupting the walkthrough.

## Why this matters

A field can illustrate a problem that affects a whole workflow. An earlier interview lost that distinction. The review objective identified the workflow and the active note identified the field. The research worker received the last fragment of a question and two excerpts selected without the objective. A search across general documents excluded code and missed past decisions. The interviewer inferred too much from a poor search.

A useful answer distinguishes what the reviewer saw, what the application did, what the team intended and what remains uncertain. The operator should be able to ask in ordinary language, keep talking, and return to the evidence later.

## Current baseline and proposed extension

At the 25 December 2026 discussion, [the live interviewer](status.md) already supported selected briefs, a separate observer, delegated research with Claude Sonnet, a local index and saved interview evidence. For delegated questions, the researcher can choose searches, follow references, and inspect current code and archived milestones. The operator can review searches and citations in Context.

This document preserves the original product direction. The implementation that followed adds [connectors](connectors.md), isolated experiments, background work, versioned reports and resume. See the [current operating limits](scope-and-constraints.md) and [runbook](env-and-tooling.md) for the implemented defaults.

## Direction agreed in the discussion

**Keep the review objective in view.** Treat a specific feature as an example of a wider task by default. Give the researcher the selected briefs, active observation, recent speech and relevant screen state. Check both the shared behavior and the example. Respect an explicit narrower question. Only extend a finding to other screens when evidence supports it.

**Separate research from speech.** Maintain lightweight awareness of the active environment, record, screen and changes. Investigate meaningful feedback automatically. Go deeper when asked, when sources disagree, or when the evidence cannot explain an important observation. Quiet and Listen only still govern speech. A result that arrives after a topic change belongs with the original observation and must not interrupt the new topic.

**Let the research model choose its next question.** The live model delegates the investigation. The application assembles the context and enforces permissions. The researcher can follow evidence across sources, test alternative explanations and report uncertainty. A failed search is evidence about the search. It cannot establish that the team never made a decision.

**Make independent experiments visible.** Within an authorized staging environment, the investigator may reproduce a problem in a separate browser, create isolated test data, change it, run processing and compare outcomes. Preserve the demonstrated record and unrelated records. A connector that cannot establish isolation must report the block and continue with permitted inspection.

## A connector contract for more than one product

Each product declares the environments it supports and the operations available in each. A new product can supply a domain-specific adapter or replace a data source while keeping the same interview, investigation and reporting behavior. The first integration must retain access to the full chain from original evidence through processing to the displayed result.

| Research question | Connector capability | Evidence to return |
|---|---|---|
| What is the operator looking at? | Browser state and application API | Environment, current record, view, unsaved state if observable, time |
| Why does this result appear? | Domain operations and constrained, model-generated read-only queries | Relevant readings, dependencies, selected inputs and result version |
| What ran on this environment? | Restricted server diagnostics and optional model traces | Deployed revision, effective rules, execution status and available trace references |
| Was this intended? | Code, product documentation, milestone history and decision logs | Source, lines, date, archive status and any revision mismatch |
| Can we reproduce it? | Isolated browser and application actions | Test resource, controlled change, before and after results, cleanup status |

Combine named operations for common questions with bounded read-only queries for unforeseen ones. Keep credentials inside connectors. Limit each operation to the selected product, environment, sources, model permissions and resource scope. A staging grant belongs to that environment. Another product or production deployment requires its own policy.

## What the operator sees

Before a state change, show its purpose, target, planned effect, likely costs when known and protection of the original. During work, show the observation ID, action, affected resource, time and state. Afterward, show the outcome, evidence, remaining work and cleanup. Make reads distinguishable from writes. Give the operator a way to pause, cancel or inspect one investigation while the interview continues.

The proposed coordinator owns checkpoints, limits and stop requests. A privacy pause stops capture, new model requests and new actions. Operations already submitted to external systems may still finish. Identify them explicitly and reconcile their outcomes before retrying.

## Three ways to end a session

All three end live media and conversation immediately. The answer to “What may still run?” must be visible before the operator chooses.

| Choice | Research and experiments | Report and shutdown |
|---|---|---|
| **Stop now** | Cancel running work immediately and discard the queue. Do not wait for results. | Skip the report. Keep existing evidence and the action record. Attempt cleanup where possible and flag any external work or resources left behind. |
| **Stop gracefully** | Stop research, cancel outstanding experiments and preserve partial findings. Start no further investigation. | Complete normal cleanup and write a report from collected evidence. Mark unfinished items and shut down. |
| **Continue in background and stop when finished** | Finish queued and active investigations, including relevant follow-ups within their scope and budgets. Start no unrelated investigations. | Continue after the UI closes. Clean up, produce the report, notify the operator and stop the workers. Allow either stop choice while work continues. |

## Resume and handoff

The operator requested resumption of previous sessions. Restore the objective, evidence, decisions, action history, pending questions and investigation state. Reconcile outstanding operations before repeating an action. Show what changed in the environment, code and decisions since the last checkpoint. Reconnect media only on a fresh operator action.

Proposed options include a linked follow-up interview, research-only resume, versioned reports and searchable product memory across interviews. Preserve the original evidence and its date. Keep operator statements, observations, hypotheses, reproductions, verified findings and unresolved questions distinct.

## Questions at the time of the proposal

- Which connector hosts, isolation strategy and resource limits should each product use?
- Which stop choice should be the default, and how should a closed browser or lost connection affect a running session?
- How should the operator control cross-session memory, retention, notifications and report revisions?
- Should investigators get isolated source worktrees, instrumentation, reproduction tests or candidate fixes? The discussion did not grant permission to commit, deploy or publish experimental changes.

See the [walkthrough and acceptance scenarios](use-cases.md) and [operator feedback](feedback-log.md). The private discussion record is dated 25 December 2026.
