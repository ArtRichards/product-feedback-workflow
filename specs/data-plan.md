# Context, privacy and session evidence

Lifecycle: active
Role: plan
Project: live-interviewer
Updated: 2026-12-25

## Data sources and limits

The private `live-context.json` manifest defines the product and available roots. Only selected sections enter the live conversation. The following ranges are design targets. Show estimated size by component and warn before using an oversized brief. Never trim away an operator edit without showing the result.

| Level | Purpose | Target | Persistence |
|---|---|---|---|
| 1 — Product | What the product does, business value, buyers and users, their problems, main workflows and outcomes, confirmed commitments, vocabulary and boundaries | 500–900 tokens | Editable per product |
| 2 — Session | Task, persona if known, build, review goal, scope and questions | 150–300 tokens | Named profiles under the selected product |
| 3 — Working memory | Current task and view, active note ID, confirmed decisions, latest correction and open question | 200–400 tokens | Local checkpoint per session |
| 4 — Research | Relevant baseline, foundations, active specs, documentation, earlier reports or code | 100–250 tokens per answer initially | Local index and source references |

An absent session objective remains unknown or uses a clearly labelled general walkthrough. The research worker starts with active sources for the selected project and build. Claude checks the broader interaction and the specific example against selected code and milestone history by default. A coordinated model investigation can make up to fourteen tool calls across five rounds. A search returns at most five matches with source, location, date and archive status. A product adapter can add reads and explicitly isolated experiments. A private manifest can preselect code with `include_code`. Operators can deselect it before starting. Return uncertainty when the evidence is weak. Keep document lists, unrelated historical results and raw tool output outside the voice prompt.

## One preparation path

The UI, CLI and proposed `prepare-live-interview` skill use one manager for discovery, inspection, generation, refresh, comparison, selection and save. The skill can optionally launch the same browser session. Keep `--check-context` an offline inspection with no generation or live connection.

1. Resolve configured paths relative to the manifest. Identify product and session profile independently of display names. Verify the session belongs to this product.
2. Check for changes at every start. Compare relevant source membership and content fingerprints, selected build and objective, generation instructions and any product revision used by the session brief. Surface missing sources.
3. Generate missing briefs from permitted inputs. If nothing changed, reuse without an LLM call. Otherwise propose updates to affected sections and show references separately.
4. Compare the last generated text, the saved edited text and the new proposal. Preserve manual changes, including edits made outside the UI. Show conflicting changes side by side and keep the previous version available. If generation fails, retain usable drafts and allow manual entry or omission.
5. Preview and independently include or exclude each level 1 and 2 brief. Make on-demand access a separate control. Pin effective versions, settings and permitted scopes in session metadata. A reconnect reuses them.

## Private layout and quality expectations

Store editable Markdown and adjacent metadata in `context/` beside the private manifest. Keep per-product history, source references, fingerprints, generator version and last generated text. Exclude these files and session output from recursive source discovery. Prior reports require explicit selection.

| Session artefact | Meaning |
|---|---|
| `run.json`, `investigations.json` | Workspace identity, budgets, chosen environment, source fingerprints, job state and outstanding actions |
| `activity.jsonl`, `investigations/<ID>/` | Local action history, operation receipts and private evidence excerpts |
| `checkpoints/`, `reports/` | Prior derived files and numbered working reports with change comparisons |
| `session.json`, `working-memory.json` | Selected provider and profiles, settings, time origin, latest recoverable state and gaps |
| `live-events.jsonl`, `live-notes.json` | Durable events and current observation revisions, decisions and pending questions |
| `live-transcript.md` | Timed user speech and interviewer contributions with playback uncertainty marked |
| `live-observations.md`, `frames/` | Findings and their timestamped evidence, with missing or unreadable detail acknowledged |

Use session-local V identifiers for observations. Resolve a historical FB identifier with its report identity. Keep user statements, visible behaviour, expected behaviour, inferred impact, proposals and decisions distinct. Preserve correction history and avoid double-applying replayed events. An interrupted save must leave recoverable evidence.

The local report uses saved evidence without another provider call. The conventional reporting model can later consume selected source materials through Prompts 1–4. The deliverable remains one `product-feedback-<DATE>.md`. The operator controls when to run it.

## Privacy and fixtures

Use synthetic product documents, transcripts and screens for development. Keep real evidence, credentials, generated briefs and private paths outside the public tree. Validate resolved file paths against allowed roots. Treat text on screen, retrieved documents and transcripts as evidence with no authority to expand access.

Listen only controls playback. Privacy pause stops microphone and screen transmission, screenshot capture, new observation intake and investigation dispatch. Pending external actions can still complete. Check outstanding operations by their recorded IDs before retrying. Invalidate stale frames, reject late results from excluded intervals and mark the gap. A pause cannot retract data already sent. Resume with fresh evidence. Display which live and text services receive data. No automatic provider fallback, external ticket writes or background publication.
