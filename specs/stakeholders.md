# People, systems and responsibilities

Lifecycle: active
Role: reference
Project: live-interviewer
Updated: 2026-12-21

Related:
- pairs-with: charter.md

## People

The operator controls the walkthrough, shared surface, selected briefs, provider and pause state. A product maintainer can refine the product brief. The person reviewing feedback later needs source evidence and a clear distinction between an observation, a request and an interviewer suggestion. One person may fill all three roles.

## Interfaces and ownership

| Interface | Consumes | Produces | Responsible component |
|---|---|---|---|
| Browser | Operator controls and media grants | Microphone, chosen screen track, local stills and playback state | Browser client |
| Preparation UI, CLI and companion skill | Private manifest, selected documents and objective | Editable brief revisions and selection | Shared context manager |
| Live service | Selected media and small starting context | Audio, speaker events and research requests | Selected provider adapter |
| Observer | Finalised speech, current note and relevant visual evidence | Observation changes, decisions and pending questions | Application worker and local store |
| Research | A narrow question and permitted sources | Short answer with references or uncertainty | Research worker |
| Reporting workflow | Saved evidence, selected context and relevant product sources | One product feedback report | Existing feedback workflow |

## Data flow

The browser owns media permission. The local service owns long-lived credentials and the durable record. Only selected inputs cross each model boundary. The session remains useful if a background service is unavailable. The UI shows incomplete work so the reviewer can return to it later.
