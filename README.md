# Product Feedback Workflow

Turn a product-feedback video, transcript, or meeting notes into one results
file: `<SESSION_DIR>/product-feedback-<DATE>.md`. Include prioritized findings,
exact page/section/control locations, proposed changes, evidence, and
verification steps. Video-only sessions do not require a separate transcript.

For a live walkthrough, [start the interviewer](#live-interviewer-mode). It can capture evidence silently while you use the product.

For an existing recording, follow this path.

Local recording → prepare a compatible video if needed → upload to a private
GCS bucket → register the GCS object → analyze audio and visuals with Gemini →
check the evidence → write one detailed Markdown report.

An existing `gs://bucket/object` starts at registration. Direct temporary
upload to Gemini and text-only analysis remain alternatives; they are not
required steps in the GCS path.

Markdown-only describes the output, not the input. Analyze the recording's
spoken feedback and visible product behavior before writing findings, even
when no screenshots are requested.

Do not create Jira tickets, epics, comments, or other external work items.
No Atlassian connection, project key, or tracker credentials are required.
The default deliverable is just the report, not separate analysis documents,
screenshots, or an execution log.

## Configuration

For recorded video, configure your Google Cloud project. For live interviews, see the [provider settings](TOOLS.md#live-interviewer-settings). To initialise a new local file without overwriting existing credentials, run

```bash
cp -n .env.example .env.local
chmod 600 .env.local
$EDITOR .env.local
set -a; source .env.local; set +a
```

`.env.local` is ignored by git. Never commit API keys, OAuth credentials,
private bucket names, or customer data.

| Variable | Purpose |
|----------|---------|
| `GOOGLE_CLOUD_PROJECT` | Google Cloud project that owns the Gemini key and bucket |
| `GOOGLE_CLOUD_PROJECT_NUMBER` | Project number used in service-agent and key resource names |
| `GCS_BUCKET` | Private Cloud Storage bucket for recordings |
| `GCS_REGION` | Bucket region, for example `europe-west3` |
| `GCS_PREFIX` | Object prefix, normally `recordings` |
| `GEMINI_MODEL` | Model default, for example `gemini-4-carbon` |
| `GEMINI_API_KEY` | Gemini API key value, if used directly |
| `GEMINI_API_KEY_RESOURCE` | Cloud-managed key resource for runtime retrieval |
| `DEEPGRAM_API_KEY` | Deepgram key value, if used directly |
| `DEEPGRAM_KEY_FILE` | Path to a protected file containing only the Deepgram key |
| `DEEPGRAM_MODEL` | Deepgram model default, normally `nova-3` |

Keep secrets in `.env.local`, a password manager, or an approved secret store.
Do not put them in the repository, a prompt, a report, or a shell command line.

## Requirements

- Python 3.10+ for the helpers and tests.
- `ffmpeg` and `ffprobe` for media inspection, remuxing, frame extraction,
  and audio extraction.
- The Google Cloud CLI (`gcloud`) for uploads, ADC consent, and managed-key
  retrieval.
- An approved Gemini API key and, for GCS registration, OAuth ADC with the
  scopes described in [TOOLS.md](TOOLS.md).
- A Deepgram key only if transcription is requested.

Install the Python dependencies:

```bash
python3 -m venv .venv
.venv/bin/pip install -r scripts/requirements.txt
```

Run the offline tests with:

```bash
python3 -B -m unittest discover -v
```

The tests use local stubs. They do not read real credentials or call Google,
Gemini, or Deepgram services.

## Quick start

1. Provide a local recording or exact GCS object URI, plus any optional text,
   the product name, and the session date. Google Drive links must first be
   resolved to an authorized local copy; the video CLI does not accept them.
2. Choose a unique `<SESSION_ID>` and `<SESSION_DIR>` for the report. Keep
   temporary video copies, observations, and verification files in a separate
   `<WORK_DIR>`, such as a directory created with `mktemp -d`.
3. For video, follow [TOOLS.md](TOOLS.md) to install dependencies, confirm GCS
   consent with `bash scripts/authorize_google.sh` when needed, and define the
   safe `run_feedback_video` Bash function. The key's resource ID alone does
   not set an API-key environment variable.
4. Give your assistant this request, with the placeholders filled:

   ```text
   Follow WORKFLOW.md to analyze the feedback for <PRODUCT>.
   Sources: <SOURCE_MATERIALS>. The session date is <DATE>.
   Analyze any supplied video for both spoken feedback and visible UI
   behavior; do not require a separate transcript. For every fix or feature
   change, identify the exact page, section, component, and relevant state,
   then describe the current behavior and proposed change in detail.
   Save the results in <SESSION_DIR>/product-feedback-<DATE>.md only.
   Use the configured private GCS bucket for supplied local videos, preserving
   the originals and using new object names. Register supplied gs:// objects
   directly. Do not create tickets, publish updates, or change cloud permissions
   or credentials without further authorization.
   Check important labels, timestamps, and speech; keep temporary verification
   files separate from the deliverable and label original/derivative timelines.
   Skip demo scripting and screenshot export unless I request them.
   ```

The Python helper produces source observations, not the final report. The
assistant reviews those observations and applies Prompts 1–4 to write the
results file. Plain-text input only needs source-reading and Markdown-writing
capabilities; it does not require Google credentials or video tools.

For several videos, process each supplied location into a distinct working
observations file, then combine the findings in the one session report. The
CLI takes one video per invocation. Ordinary Google Drive share links and
bucket-only locations are not accepted as GCS object inputs; provide the
exact `gs://bucket/object` URI or a local file instead.

## Choose the input route

| Input / chosen path | How it reaches analysis |
|---------------------|-------------------------|
| Local recording → GCS (preferred) | Inspect/remux if needed, upload with `gcloud storage cp`, then pass the resulting `gs://` URI to the video helper |
| Existing GCS object | Pass the exact `gs://bucket/object` URI to the helper; no local download/re-upload |
| Local → temporary Gemini upload (alternative) | Pass a local path to the helper; this uses the Files API, not the GCS bucket |
| Live interactive walkthrough (screen + voice) | Run `scripts/live_session.py` with a product context manifest; converse with Gemini Live in Chromium to log `live-observations.md`, `live-transcript.md`, and full-res `frames/*.png` |
| Transcript/notes only | Read text directly, or extract HTML, then use the analysis/report prompts |

Passing a local path to `analyze_video.py` does **not** upload it to GCS.
The GCS path includes an explicit upload step before calling the helper.

## Workflow at a glance

| Stage | What it does | Prompt or tool |
|-------|--------------|----------------|
| Prepare video input | Inspect a local recording, remux a copy if appropriate, upload to a new private GCS object; skip upload for existing GCS input | [WORKFLOW.md](WORKFLOW.md), ffprobe/ffmpeg, gcloud |
| Ingest video | Register the GCS object and extract speech, visible behavior, UI locations, and timestamps | [Prompt 0](prompts/00-ingest-video.md), `scripts/analyze_video.py` |
| Live interviewer (alternative to video ingest) | Review compact briefs, share a Chromium tab or window, capture feedback silently and look up details on demand | [Prompt 8](prompts/08-live-interviewer.md), `scripts/live_session.py` |
| Prepare text, when supplied | Read notes/text directly; extract HTML only if needed; reconcile with video evidence | `scripts/extract_transcript.py` |
| Check source evidence | Correct uncertain labels, timing, or speech using authorized source review and temporary frame/audio checks as needed | [WORKFLOW.md](WORKFLOW.md), [TOOLS.md](TOOLS.md#temporary-verification-and-optional-screenshot-export) |
| Analyze feedback | Identify findings, priorities, evidence, and dependencies | [Prompt 1](prompts/01-extract-todos.md) |
| Explain impact | Identify supported use cases, workflows, and value | [Prompt 2](prompts/02-use-cases-value.md) |
| Optional demo planning | Add a demo script and improvement-to-scene map if requested | [Prompt 3](prompts/03-demo-script-and-map.md) |
| Write results | Consolidate the analysis into one Markdown report | [Prompt 4](prompts/04-feedback-report.md) |
| Optional screenshot export | Locate and verify still frames, then add them to the same report; not the video-ingestion step | [Prompt 5](prompts/05-video-timestamps.md), [Prompt 6](prompts/06-report-evidence.md) |
| Optional transcript | Deepgram transcript of each recording, speakers named, saved beside the report; its timings also anchor speech citations | [WORKFLOW.md](WORKFLOW.md) Phase 1F, `scripts/transcribe_deepgram.py` |
| Optional UX wireframe | Clickable wireframe canvas built from the report's expected flow and findings | [Prompt 7](prompts/07-ux-wireframe.md), WORKFLOW Phase 4b |
| Optional private archive | Everything, private material included, on a disposable git branch for a named collaborator | WORKFLOW Phase 6 |

Prompts 1–3 are analysis passes for the same report, not instructions to
create additional documents. Use stable local IDs (`FB-001`, `FB-002`, …)
to connect findings, dependencies, and any optional evidence. These IDs are
scoped to the report; they are not ticket keys.

## Configuration — placeholders to fill

Fill only the values needed for the chosen path. Include source context in
the report, but not credentials or a command-by-command log.

| Placeholder | Meaning |
|-------------|---------|
| `<PRODUCT>` | Product or project being reviewed |
| `<SOURCE_MATERIALS>` | Original paths/URIs plus any derivatives, text, and observations; identify which asset and clock supports each citation |
| `<TRANSCRIPT_PATH>` | Optional path to a supplied transcript or feedback notes |
| `<SOURCE_TEXT_PATH>` | Text input only: original text/Markdown or extracted HTML text; not required for video-only sessions |
| `<SESSION_ID>` | Unique session identifier, including a date and a distinguishing name/time; also used in new GCS object names |
| `<SESSION_DIR>` | Output folder, normally `sessions/<SESSION_ID>`; only one results Markdown file is required |
| `<WORK_DIR>` | Separate temporary working directory for prepared media, extracts, and verification samples |
| `<DATE>` | Session date, `YYYY-MM-DD`; if unknown, use the report date and label it as such |
| `<MEETING_CONTEXT>` | Optional context, such as a customer call or usability review |
| `<STYLE_GUIDE_PATH>` | Optional writing style guide |
| `<VIDEO_PATH>` | Local recording path; also needed by the local-only frame extractor if screenshot export is requested |
| `<PREPARED_VIDEO_PATH>` | Verified MP4 to upload: the original compatible MP4 or a working remux/conversion such as `<WORK_DIR>/video-01.mp4` |
| `<GCS_URI>` | Exact `gs://bucket/object` video URI, without query/fragment or a `#generation` suffix; record object generation separately |
| `<GCS_PROJECT>` | Project from `GOOGLE_CLOUD_PROJECT`; override with `--gcs-project` when needed. Use an API key from the same project; never infer it from the bucket name |
| `<DURATION>` | Recording length in minutes, if known |
| `<GEMINI_MODEL>` | Model from `GEMINI_MODEL`, default `gemini-4-carbon`; override with another available video-capable model if needed |

## Output contract

- One results file: `product-feedback-<DATE>.md`, following
  [Prompt 4](prompts/04-feedback-report.md). Requested extras sit beside it,
  and only when asked for:
  - `transcript-<DATE>.md`
  - a `wireframe/` folder plus its canvas link
  - screenshots
- Each actionable finding has a local ID, proposed priority and rationale,
  user impact, source reference, recommended change, and a way to verify it.
- For fixes and feature changes, identify the exact page/view, navigation
  context, section, component/control, visible labels or landmarks, and
  relevant UI state. Separate the existing location from any proposed new
  placement. Include detailed current-versus-desired behavior and
  location-specific verification steps, not just a generic task title.
- Include a page/section index so readers can find all feedback for a given
  part of the product. Mark unknown locations explicitly; do not invent page
  names, routes, selectors, or code files. Non-UI feedback stays non-UI.
- Distinguish observations, reported problems, requests, and analyst
  suggestions. Keep unknowns and conflicting feedback explicit.
- Include dependencies, confirmed non-items, and open questions. Do not
  invent owners, deadlines, commitments, or facts missing from the source.
- No mandatory `ANALYSIS_LOG.md`, standalone to-do/use-case/demo documents,
  external publication, or ticket creation.
- Only if requested, add demo sections or screenshot evidence to the report.
  Screenshots create supporting image files; omit them when a single-file
  deliverable is required. Recording timestamps and detailed textual location
  descriptions can support findings without exporting images.
- Temporary frames or audio checks can verify the source without becoming
  delivered screenshots or separate analysis documents. Keep them in the
  working directory; do not silently download cloud sources for this purpose.
- State which sources/modalities were actually analyzed, recording time ranges,
  review method, and limitations. Video-derived model observations are not a
  supplied transcript or independent visual verification. If the only source
  is an inaccessible video, request a usable analysis path rather than claim
  there was no feedback.
- For cloud video, cite the original `gs://` URI and recording times, not just
  a temporary Gemini reference. Account for each supplied object independently;
  an inaccessible source is a coverage gap, not evidence that no feedback exists.
- Label original recordings, remuxed/cloud copies, extracted audio, and clips
  separately. Cite the timeline actually checked; different durations do not
  establish a fixed timestamp offset between two assets.

## Directory contents

- [WORKFLOW.md](WORKFLOW.md) — the step-by-step playbook and completion checks.
- [TOOLS.md](TOOLS.md) — dependencies, scoped authentication, permissions,
  secure key loading, and troubleshooting.
- [GOOGLE_AUTH_SETUP.md](GOOGLE_AUTH_SETUP.md) — a generic engineer guide for
  Gemini API keys, ADC, and private bucket access.
- `prompts/` — video ingestion, detailed feedback analysis, report-writing,
  optional screenshot and UX-wireframe prompts.
- `scripts/` — GCS consent helper, HTML extraction, video analysis, frame
  extraction, Deepgram transcription, and the live interviewer server/UI
  (`live_session.py`, `live_context.py`, `live_store.py`, `live/`).

- `tests/` — offline helper tests; run `python3 -B -m unittest discover -v`.
  These do not read real credentials or call Google or Deepgram services.
- `sessions/` — local session outputs. Ignored by git by default because they
  can contain confidential product information and personal data.
- `reference/` — optional synthetic worked examples. Do not add real customer
  data, credentials, or meeting recordings.

## Live interviewer mode

Start a quiet, product-aware walkthrough in Chromium. The app serves one tab on
`http://127.0.0.1:8765/`. Opening the setup screen uses no microphone or model.
For a first run with typed feedback, local screen capture and no account, use

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r scripts/requirements-live.txt
./scripts/start_live.sh --provider local --product "Sample product"
```

### Prepare your product

Copy [the fictional manifest](scripts/live-context.example.json) to a private
folder and replace its example paths. Paths are relative to the manifest.
Use focused product documents for `baseline`, `foundations` and `docs`.
Specifications, earlier reports and code belong under `milestones`, `tickets`
and `code` respectively. Supply multiple `--context-manifest` flags for a product picker.

```bash
manifest="$HOME/private/my-product/live-context.json"
./scripts/start_live.sh "$manifest" --check-context
./scripts/start_live.sh "$manifest" --prepare --profile onboarding --objective "Review the first invitation"
./scripts/start_live.sh "$manifest" --profile onboarding --objective "Review the first invitation"
```

The first command reports counts and estimated size. The second prints private
drafts and changes without saving. The last opens setup. Use `--no-open` for a
headless launcher. The [prepare-live-interview skill](skills/prepare-live-interview/SKILL.md)
uses this same interface.

With a manifest, the product name and manifest path identify the workspace.
For command-line sources without a manifest, the app uses the product name
and the resolved paths in each source category. With no source paths it uses
the working directory. Reordering the same paths preserves the workspace.
Older name-only briefs remain in the private context folder. To reuse one,
review its ownership and pass the Markdown file to `--product-brief-file`
or `--session-brief-file` during preparation.

- **Product brief** covers business value, users, workflows and promises.
  **Session brief** covers the objective, project and build. The local generator
  selects whole sentences from the configured sources, budgeting space across
  sections before adding more quotes. The local product draft targets at most
  900 estimated tokens. **Write a summary** is available with a text model.
  Inspect and edit both, check source changes, load earlier versions or uncheck
  either brief. Token counts are estimates. Oversized edits require review.
- **Save briefs** persists selected text. **Start** also saves the checked
  versions and pins them for that interview. Changed sources produce a proposal
  alongside the saved text. Existing manual changes take precedence on conflict.
  Check for changes if another editor has modified a file.
- **Write a summary** opens the editor's **Write with** action, which sends the
  displayed category of material to the chosen text service after you confirm.
  The result replaces an untouched draft and is shown beside edited text for
  review. Use `--prepare --refine product` for
  the equivalent explicit CLI call. `--prepare --save-briefs` saves local
  proposals. Supply reviewed Markdown via `--product-brief-file` or
  `--session-brief-file` to resolve conflicts or persist custom text.
- Research permissions are separate from brief inclusion. Select the local
  sources to search during a call. Prior feedback and code start unchecked by
  default. Set `"include_code": true` in a trusted private manifest to preselect
  **Source code**. Review the selection before starting each interview.
  Matching excerpts can be sent to a selected text model. Unchecking a search
  source does not remove material already quoted in a brief.

### Run a review

Use [provider settings](TOOLS.md#live-interviewer-settings) to configure credentials.
Choose OpenAI GPT‑Live‑1.2, Gemini or a local walkthrough. The notes and research
model is independently selectable. The local option stores transcript segments
as notes and searches locally. A text model can separate issues, record decisions
and update earlier observations. Sending stills to this worker is opt-in.

When you describe a particular field, the interviewer treats it as an example
of the surrounding workflow. You can ask “Why can’t I pick one?” without naming
the sources. With GPT-Live and Claude Sonnet, the live model delegates the
question and Sonnet uses the selected briefs, short recent speech fragments
and active note to search the enabled sources. Its default guidance is to check
the shared behavior and the specific example in current code and past milestones.
Under **Context**, expand **Sources checked** to see which searches ran.
The citations identify the excerpts used in the answer.

**Feedback capture** and **Quiet** are the defaults. Change the role or how
much the interviewer speaks in your own words, such as “let's do a design
review”, “just listen for a bit” or “you can talk again”. Resuming restores
the previous speaking frequency even after a role change. **Listen only**
requires an explicit invitation or **Ask**. Clear English cues work immediately.
A selected notes model can recognise other wording a few seconds later.
Your newer settings always take priority over a delayed suggestion.

**Play reply** or **Play again** (Alt + R, also in the mini panel) plays the
latest buffered reply. The control expires after 45 seconds or when another
reply replaces it. The browser reports playback progress. An interruption
records only the timed caption fragments covered by that progress. Without
usable timing, the transcript marks the wording unverified. A complete replay
can supply the full wording later.

A finished sentence normally settles after about three seconds of silence.
An unfinished one gets about eleven seconds. Resuming speech cancels the
pending timeout on the first new transcript fragment. Separate parts of a
thought can have different screen captures. The observer identifies which
part supports each finding. Uncertain matches are left without an attachment.

Click **Share screen** to select a tab, window or display. Only share surfaces
you are authorised to send. **Mini panel** keeps controls over the product in
supported Chromium browsers. **Mute** affects microphone input only. **Privacy
pause** stops capture and closes the live connection. Resume reconnects with
the same brief versions, issue and decisions. Choose the surface again.
A pause cannot retract previously transmitted material.

## Investigate a walkthrough

On the setup page, review the checked sources, environment, providers and
**Investigation limits**. An ordinary screen share supplies pixels. To follow
a saved record, enter its ID or URL, or choose **Investigations → Open linked
demo** when the product adapter offers it. Drive that separate window yourself
and share it if you want the interviewer to see it. Each job keeps its own
record even when you move to another page.

By default, the observer starts research on new feedback. **Listen only**
controls speech, including when a result arrives late. **Pause research**
suspends investigations while you talk. **Privacy pause** also disconnects
media and stops new work. Neither control can retract a request already sent.
Turn off **Investigate feedback automatically** for manual research. Open
**Investigations** to ask a new question, inspect evidence, redirect a job,
cancel a planned change or check pending actions. Use **Preliminary report**
without interrupting the interview.

An installed connector can offer named reads, scoped database queries or
experiments. Experiment plans identify the intended effect and target before
submission. Isolated tests require an adapter that provides isolation. Set
the experiment limit to zero for read-only access. The model never chooses
a server address, credential, shell command or database file.

### Try an offline connector

```bash
./scripts/start_live.sh examples/purchasing/manifest.json \
  --connector examples/purchasing/connector.py --provider local --target 104
```

Start the walkthrough, select **Investigations → Product tools**, and inspect
the quotes. Switch to order 205 with **Follow record**. The two training
orders have different suppliers. The example uses no account, contains no
real data and cannot change an order. See [the connector guide](specs/connectors.md)
to add a product.

### End, continue or return

**End interview** explains three choices. Each stops media immediately.

| Choice | What happens next |
|---|---|
| Stop now | Cancel pending work and skip the new report. Earlier files remain. Check outstanding operations before retrying. |
| Stop gracefully | End research, preserve partial findings, reconcile and clean up where safe, then write a local report. |
| Continue in background | Finish the existing queue within the selected budget, clean up, write a report and stop its workers. You can close the tab or terminal. Keep the computer running. |

Closing the tab during an ordinary interview requests a graceful stop.
Selecting background work first lets you check progress later under
**Sessions** and change to either other stop choice. Optional desktop
notifications use the local notification service. Reports are versioned in
`reports/report-v001.md`, `report-v002.md`, and so on. They are assembled
locally from the evidence saved so far.

**Sessions** lists this product's earlier interviews, decisions, activity,
open questions and reports. Resume reuses the saved observation IDs and
timeline. A follow-up starts fresh with a link to the earlier discussion.
Research only continues outstanding questions using the saved provider and
permissions. It never reconnects media. Recheck the selected sources and
permissions each time. If an experiment's outcome is unknown, the application
records that uncertainty and blocks repeating it automatically.

```bash
./scripts/start_live.sh "$manifest" --sessions
./scripts/start_live.sh "$manifest" --resume latest
./scripts/start_live.sh "$manifest" --follow-up "$session_id"
./scripts/start_live.sh "$manifest" --research-only latest
./scripts/start_live.sh "$manifest" --status latest
./scripts/start_live.sh "$manifest" --activity latest
./scripts/start_live.sh "$manifest" --stop graceful --session "$session_id"
./scripts/start_live.sh "$manifest" --report latest
```

Set `session_id` to the full directory name from `--sessions`.
Use the product launcher when one exists. Supply the original trusted
`--connector` when resuming an environment. Add `--question "…"` to
`--research-only` for one specific investigation. Use `--stop now` for
immediate cancellation or `--stop background` to drain a live queue.
`--report` writes another version from saved evidence without model calls.
`--port 0` always requests a free loopback port. By default the launcher tries 8765 and falls back to a free port when it is occupied.

### Evidence and later analysis

Local files are written in `sessions/live-<timestamp>/` beside a private
manifest. Profiles live in `context/<product-id>/` there. Without a manifest,
or when the manifest is inside this checkout, the base is
`~/.local/share/product-feedback-workflow/`. A new explicit `--output-dir`
must contain no prior evidence. When using that option, specify the same
directory to inspect or resume it. A session can have only one writer.

The local report is a private working record. Use **Copy analysis prompt**
to [analyse the saved interview](WORKFLOW.md#live-interview-evidence) for
the full editorial report. Check evidence, private information and coverage
gaps before sharing anything. No tracker or publication action runs at close.

## Publishing checklist

Before publishing or sharing this repository:

1. Confirm `.env.local` is not tracked: `git check-ignore -v .env.local`.
2. Search for private identifiers and secrets:
   ```bash
   grep -rInE 'AIza[0-9A-Za-z_-]{20,}|sk-[A-Za-z0-9]{20,}|BEGIN [A-Z ]*PRIVATE KEY|@[A-Za-z0-9.-]+\.[A-Za-z]{2,}' . \
     --exclude-dir=.git --exclude-dir=.venv --exclude='.env.local'
   ```
3. Remove or sanitize `sessions/`, screenshots, transcripts, and reference
   material before committing.
4. Never commit recordings or extracted audio.
