# Choosing how to capture feedback during silence

Lifecycle: active
Role: decision
Project: live-interviewer
Updated: 2026-12-21

## Context

The operator may spend minutes thinking aloud without inviting a reply. The implementation must preserve evidence through that interval, retain corrections and support two live providers with different capabilities.

## Options considered

### Keep all work in the live model

The existing Gemini tool loop is the shortest path to a working prototype. Capturing observations depends on timely tool calls from the same model that handles speech, visual attention and research. A reconnect can lose the current thread. Restrained speech alone cannot establish recording completeness.

### Analyse only after the call

This minimises live workload and makes retrospective checks easy to change. Missing UI details can be impossible to reconstruct once the window changes. The operator cannot review an evolving record or answer a useful pending question during the walkthrough.

### Keep the live conversation, observer and research independent

A shared local controller can record evidence during silence, discard stale research and restore a compact checkpoint. It adds event correlation, worker cost and stop-time coordination. One backend can run the two text tasks independently without introducing a separate service per task.

## Selected approach

Use the third option as the design baseline. Start with one local application, a browser and file storage. Keep the existing reporting workflow separate. See the [architecture](architecture.md).

## Rationale

The direct success test is a walkthrough with three recorded issues and no need for the model to speak. Keeping the record outside the conversational model makes that test possible on both providers. It also lets the operator inspect what was remembered and correct errors before ending.
