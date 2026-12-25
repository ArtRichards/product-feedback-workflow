# Operator feedback

Lifecycle: active
Role: log
Project: live-interviewer
Updated: 2026-12-25

These entries record how operator feedback shaped the live interviewer and which ideas remain proposals.

## 2026-12-21 — Thinking aloud

**Source.** Operator review of the previous Gemini experience.

> the issue with the last model is that it filled the space with unneeded words and tried to be too proactive while I was still talking about an idea or using the product.

**Use case and response.** While exploring a product, let pauses and navigation pass without chatter. Ask about material ambiguity once the thought is complete. Capture evidence throughout. Incorporated into the design. Verify with a spoken walkthrough.

## 2026-12-21 — Context preparation

> We should generate the context for these levels 1 & 2 on-the-fly if it's not already available and provide a skill to do this as well.

**Use case and response.** Prepare from the browser or a skill, check freshness every session, preserve edits and show the selected content before starting. Incorporated into the design.

## 2026-12-25 — Research the workflow and preserve control

The operator requested automatic investigation of the workflow behind an individual field, including relevant code and prior product decisions. The live interviewer now supports [delegated research over selected local sources](architecture.md). The following requests concern extending that experience to live environments.

> Yes, these distinctions would be useful, also being explicit and clear about what actions are being taken.

> Also there should be a distinction between "stop now" (i don't care what happens to the results from this), "continue background and stop when finished" and "stop gracefully" (i.e. stop all research but produce a normal wrapup)

> Also should be able to resume from previous sessions.

The [product idea](live-investigations.md) records the proposed operating model and outstanding decisions. The [use cases](use-cases.md) describe what the operator should observe. The private conversation archive for 25 December preserves the full discussion, including the original product example. These excerpts are messages U20–U22.

## Entry format

Use a dated heading with source, verbatim feedback, example, use case, planned change, status and follow-up. Keep private customer feedback outside this repository.
