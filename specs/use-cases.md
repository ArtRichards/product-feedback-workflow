# Live product research use cases

Lifecycle: active
Role: spec
Project: live-interviewer
Updated: 2026-12-25

Related:
- references: live-investigations.md

A reviewer wants to understand a surprising result during a demo, continue presenting while the researcher checks it, and later see what was learned and what changed. These acceptance scenarios accompany the [live investigation proposal](live-investigations.md). The purchasing application and all example records are fictional.

## UC-01 · Understand one field in the wider workflow

**Starting point.** A reviewer is approving a purchase. The session brief names the approval step. Two prices appear on a line item. The reviewer asks, “Why can’t I pick one?” They give no search instructions.

1. The interviewer preserves the review objective, current view, line item and preceding speech. It delegates the question with this context.
2. The researcher checks how the shared approval row handles several values. It searches current code, previous milestones and decisions, then follows references to price-specific behavior.
3. With the staging connector enabled, it checks the displayed values against the stored inputs, processing version and result. It distinguishes unsaved screen changes from saved data.
4. It explains the general selection rule, where this field follows or departs from it, and what the evidence cannot establish. It links the observation to dated sources and the staging snapshot.

**Pass condition.** The answer addresses both the example and the workflow without requiring the reviewer to say “for example”, “search code” or “check old milestones”. A missing field match prompts a search for the underlying behavior. If live data is unavailable, the answer identifies that gap instead of presenting local code as proof of the deployed state.

## UC-02 · Reproduce a discrepancy without disrupting the demo

**Starting point.** The reviewer has selected Listen only and moved to another screen. Two approved prices appear to have produced different totals. The product allows isolated staging tests.

1. The researcher opens an investigation linked to the original observation. The activity panel shows why it is investigating, the target environment, planned actions and expected processing costs when known.
2. It inspects the original record using a named operation and, if needed, a bounded read-only query. It records the baseline and checks whether it can reproduce the relevant inputs and rules.
3. In a separate browser it creates a test copy or equivalent fixture. It changes one selection on that copy, runs the calculation and compares inputs and outputs.
4. It records the outcome and cleanup. A delayed result goes to the originating observation. Listen only remains in effect.

**Pass condition.** The original and other users’ records are unchanged. The activity record identifies the test resource, every attempted change, result and remaining cost or cleanup. If isolation is unavailable, the investigator stops before the write and records what it could verify by reading.

## UC-03 · End a walkthrough while work is outstanding

**Starting point.** One investigation has finished, another has submitted an external job, and a third is queued. A temporary record still exists. Exercise each choice from this same state.

| The operator chooses | Observable outcome |
|---|---|
| Stop now | Media ends, pending work is discarded and cancellation is attempted immediately. No report starts. Any unconfirmed job or leftover record remains visible. |
| Stop gracefully | Media and investigation stop. The report preserves the completed finding and partial evidence, marks unfinished work, and records cleanup. No new research request is sent. |
| Continue in background and stop when finished | Media ends. Close the browser. The existing queue finishes within its limits, cleanup and reporting run, the operator is notified and workers exit. |

**Interruption test.** Switch from background work to graceful stop while a job is running. The system must stop dispatching research, preserve available findings, and report any external operation whose cancellation it cannot confirm. A privacy pause during a live session must also prevent new actions.

## UC-04 · Return after a deployment or interruption

**Starting point.** The reviewer returns the next day. A new build is deployed. The previous checkpoint records a submitted experiment whose completion was never acknowledged.

1. Open session history and select the earlier walkthrough. Show saved findings, questions, test resources and outstanding actions before resuming.
2. Reconcile the external job by its recorded identity. Reattach to a running job or collect a completed result. If the outcome is unknown, prevent a duplicate submission.
3. Compare the saved build, rules, case version and relevant decisions with the current environment. Show what needs revalidation.
4. Resume the discussion with a concise brief and fresh media consent. Preserve the original record when adding new evidence.

**Pass condition.** The reviewer can distinguish the earlier finding from current behavior. No action is replayed solely because the client disconnected. An immediate stop restores only what was durably saved. A completed report remains available.

## UC-05 · Adapt the workflow to another product

A maintainer connects a second product with a different data store and no experiment permission. It supplies its own terms, record identifiers and read operations. The same interview can investigate a field, cite evidence and resume a session without access to the first product’s cases, credentials or history.

**Pass condition.** An unavailable capability is shown as unavailable. The researcher never inherits another environment’s permission. The original product can still inspect evidence dependencies, compare versions and run its authorized isolated tests.
