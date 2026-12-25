# Tools, Authentication, and Cloud Setup

Use this guide to prepare the environment; follow [WORKFLOW.md](WORKFLOW.md)
for each feedback session. The preferred video path uploads a prepared local
recording to private GCS, registers that object, and analyzes it with Gemini.
Existing GCS objects skip the upload. Text-only and direct temporary Gemini
uploads remain alternatives. No Jira account or integration is used.

## Configuration

All project-specific values come from `.env.local`, which is ignored by git.
Copy [`.env.example`](.env.example) and fill in your own values:

```bash
cp -n .env.example .env.local
chmod 600 .env.local
set -a; source .env.local; set +a
```

| Variable | Used for |
|----------|----------|
| `GOOGLE_CLOUD_PROJECT` | Project ID for gcloud, ADC quota, and GCS registration |
| `GOOGLE_CLOUD_PROJECT_NUMBER` | Project number for service-agent and key resource names |
| `GCS_BUCKET` | Private bucket name, without the `gs://` prefix |
| `GCS_REGION` | Bucket location |
| `GCS_PREFIX` | Object prefix, normally `recordings` |
| `GEMINI_MODEL` | Default Gemini model |
| `GEMINI_API_KEY` | Gemini key value, if supplied directly |
| `GEMINI_API_KEY_RESOURCE` | Approved Cloud-managed key resource |
| `DEEPGRAM_API_KEY` | Deepgram key value, if supplied directly |
| `DEEPGRAM_KEY_FILE` | Protected file containing only the Deepgram key |
| `DEEPGRAM_MODEL` | Deepgram model, normally `nova-3` |

The recorded-video helpers do not read `.env.local` automatically. Load it in the same shell
that runs the commands, or export the needed variables through your approved
secret mechanism.

## Live interviewer settings

Use a private environment file or process environment. The launcher reads
`--env-file`, `PRODUCT_FEEDBACK_ENV_FILE` or the checkout's `.env.local`.
Set file permissions to `600`. Process variables take precedence for the same
name. Avoid shell history, screenshots, logs and commits containing credentials.

| Choice | Live media | Optional text processing |
|---|---|---|
| OpenAI (default) | `OPENAI_LIVE_MODEL` defaults to `gpt-live-1.2`. Browser WebRTC carries microphone and shared screen. A server-side connection handles transcripts and delegation. | `OPENAI_TEXT_MODEL` defaults to `gpt-6-luna` through the Responses API. |
| Gemini | `GEMINI_LIVE_MODEL` defaults to `gemini-live-duplex-1`. The Python bridge relays PCM and screen frames. `--model gemini-4-live` selects the classic Bidi path. | `GEMINI_TEXT_MODEL` defaults to `gemini-4-carbon`. |
| Anthropic | Text tasks only | `ANTHROPIC_TEXT_MODEL` defaults to `claude-sonnet-5-6` through the Messages API. |
| Local | Typed feedback and local screenshots, no microphone or cloud service | Verbatim segments and indexed excerpts, no model calls |

Use `OPENAI_API_KEY` for OpenAI. To isolate this tool from your normal account,
set `OPENAI_INTERVIEW_API_KEY` instead. Set `OPENAI_INTERVIEW_KEY_SUFFIX` to
the final four characters to reject an unintended key before use. This check
is a convenience and cannot verify billing arrangements. The app never copies
Codex authentication tokens. [GPT‑Live usage](https://developers.openai.com/api/docs/models/gpt-live-1.2)
and text requests can incur separate charges.

For [Claude Sonnet 5.6](https://platform.claude.com/docs/en/models/sonnet-5-6/overview),
set `ANTHROPIC_KEY_FILE` to a protected file containing only the key and
restart the launcher. A direct `ANTHROPIC_API_KEY` takes precedence.
Choose **Anthropic · Claude Sonnet 5.6** under **Notes and research** or pass
`--text-provider anthropic` alongside an OpenAI or Gemini live provider.
Anthropic receives the selected brief context, speech text and relevant source
excerpts for these tasks. Observation requests include stills only when enabled.
The same selection controls **Write with** for brief generation.

With GPT-Live and Claude, the server records native client delegations as
`live_delegation` in the session event file. Each completed research lookup
records search categories and match counts alongside the answer and references.
The coordinator gives a question up to fourteen tool calls across five rounds.
Sonnet uses native tools. OpenAI and Gemini text workers can select the same
tools through structured requests. Manual scope choices restrict tool access.
Local mode uses indexed excerpts and explicit offline product tools.

The defaults are 40 investigation model requests, 3 isolated experiments per
launch and a 20-minute background deadline. These counts do not include live
media, note extraction or brief generation. They are operational limits, not
a currency estimate. Per-call and external operation charges can vary.
A local wrap-up makes no new model request. The desktop notification option
uses `notify-send` when available and includes no case contents.

Use the same launcher and private manifest to inspect previous sessions.
Run `--sessions`, then `--status SESSION_ID` for the latest checkpoint or
`--activity SESSION_ID` for the journal. Both can display sensitive material.
`--include-legacy` allows matching older interviews only in the dedicated
folder of a single private manifest. Avoid it in shared folders. If a browser
disconnects, inspect **Sessions** before restarting work. The server honors
an already selected background stop across terminal hangup and ordinary
shutdown. Power loss and forced process termination require recovery.

Install a [trusted connector](specs/connectors.md) only from local code you
review. Check groups and the pinned record before starting. Python 3.11+
is required for bounded SQL. A connector may need additional browser tooling.

For Gemini use `GEMINI_API_KEY`, `GOOGLE_API_KEY` or `GEMINI_API_KEY_RESOURCE`
with local gcloud access. Install `scripts/requirements.txt` for that SDK.
`scripts/requirements-live.txt` suffices for OpenAI and Anthropic. Provider errors never
cause a switch to another service. A Gemini instruction change can require
reconnecting. The playback gate takes effect immediately.

Model switches are available through `--provider`, `--model`, `--text-provider`
and `--text-model`. Use `--mode feedback|discovery|design` and
`--frequency listen|quiet|conversational|proactive`. Choose `--voice` for the
configured live provider. Use `--help` for the complete option list.

### Offline browser verification

Use Python 3.11+ for the optional test harness, with Playwright and a local
Chromium executable. Set `CHROMIUM` if it is outside PATH. These checks use
synthetic tracks, a local WebRTC peer and simulated provider events. Set
`LIVE_SCREENSHOTS` to a private directory outside the checkout for captures.

```bash
.venv/bin/python -m pip install playwright
.venv/bin/python -B -m unittest discover
.venv/bin/python -B tests/browser_live.py -v
LIVE_LONG=1 .venv/bin/python -B tests/browser_live.py -v
```

The extended walkthrough measures a minute of suppressed output and a
ten-second pause. A real-provider test requires separate authorisation.

## Dependencies

Run commands from this workflow folder after filling the placeholders in
[README.md](README.md#configuration--placeholders-to-fill).

- Text-only input: an assistant that can read the source and write Markdown.
- HTML extraction: Python 3; `extract_transcript.py` uses only the standard library.
- Gemini helpers: Python 3 and the packages in `scripts/requirements.txt`.
- GCS operations and managed-key retrieval: gcloud with an authorized account.
- Media inspection/remuxing/temporary frames: ffprobe and ffmpeg as needed.
- Deepgram transcription: Python 3 standard library, ffmpeg/ffprobe, and a
  Deepgram key supplied through the environment or a protected key file.

```bash
python3 -m venv .venv
.venv/bin/pip install -r scripts/requirements.txt
```

The helpers use `GEMINI_MODEL` (default `gemini-4-carbon`); `--model`
overrides that choice. A model appearing in a catalog or passing a text-only
check is not proof that the complete video path works. Verify model
availability and quota for your own project.

## Authentication has separate parts

| Operation | Authentication / access |
|-----------|-------------------------|
| gcloud upload, key retrieval, or approved setup | Signed-in gcloud account with access to the specified resource |
| Register a `gs://` video | OAuth ADC with both `cloud-platform` and `devstorage.read_only`; access to the source object and selected quota project |
| Gemini reads the private GCS object | Gemini service agent's bucket-level read permission |
| Generate feedback observations | Gemini API key from the same project, supplied to the analysis process |
| Direct local Files API upload | Gemini API key; no GCS registration scopes or bucket required |

A successful `gcloud auth login`, enabled API, bucket IAM grant, and ADC
consent are not interchangeable. An API-key resource identifier also does
not automatically populate `GEMINI_API_KEY`.

### GCS OAuth consent

When setting up a machine or renewing missing consent, run:

```bash
bash scripts/authorize_google.sh
```

The helper reads `GOOGLE_CLOUD_PROJECT`, or accepts `--project <PROJECT_ID>`,
and supplies these two complete scope strings:

```text
https://www.googleapis.com/auth/cloud-platform
https://www.googleapis.com/auth/devstorage.read_only
```

It deliberately does not request `generative-language.retriever`: generation
uses the separate API key. The registration endpoint requires the storage
read scope in the token's granted scopes; `cloud-platform` alone is not enough.
Refreshing a token cannot add consent that the user has not granted.

The user completes browser consent. Standard gcloud ADC is normally saved at
`$HOME/.config/gcloud/application_default_credentials.json`; never print or
copy its contents into the report. Do not set `GOOGLE_APPLICATION_CREDENTIALS`
to a different file unless that alternate credential configuration is
intentional. The registration helper selects the configured quota project
explicitly, without changing global gcloud settings.

If Google blocks the OAuth application, do not bypass the warning. Use an
organization-approved Desktop client or ask the administrator to approve it:

```bash
bash scripts/authorize_google.sh --client-id-file /path/to/approved-client.json
```

For a remote custom-client flow, use gcloud's `--no-browser` instructions;
do not combine `--client-id-file` with `--no-launch-browser`. The latter is
available for the default-client flow. Both require user participation.
A project override is supported with `--project OTHER_PROJECT`.

## Load the Gemini key without printing it

The video helper reads `GEMINI_API_KEY` or `GOOGLE_API_KEY`; it does not fetch
the managed key itself. If the process already receives the correct key from
an approved credential mechanism, invoke the Python helper directly.

For a Cloud-managed key, copy this function into a Bash session in the
workflow folder after loading `.env.local`. Define and invoke it in the same
Bash session; a tool that starts a new shell for every call must include the
definition and invocation together. It is a documented shell function, not an
installed command. It retrieves only the named key, captures/discards
credential-command output, and passes the value only in the analysis
subprocess environment. The parent shell and files do not receive the key.
Console output is buffered until the analysis ends and any occurrence of the
key is redacted.

```bash
run_feedback_video() (
  set +x
  set -euo pipefail
  feedback_key_resource="${GEMINI_API_KEY_RESOURCE:?Set GEMINI_API_KEY_RESOURCE in .env.local}"
  feedback_project="${GOOGLE_CLOUD_PROJECT:?Set GOOGLE_CLOUD_PROJECT in .env.local}"
  if ! feedback_key_value="$(CLOUDSDK_CORE_LOG_HTTP=false \
    CLOUDSDK_CORE_DISABLE_FILE_LOGGING=true \
    gcloud services api-keys get-key-string \
    "$feedback_key_resource" --format='value(keyString)' --quiet 2>/dev/null)"; then
    printf '%s\n' 'Unable to retrieve the configured key; credential output suppressed.' >&2
    exit 1
  fi
  if [[ -z "$feedback_key_value" || "$feedback_key_value" == *$'\n'* || "$feedback_key_value" == *$'\r'* ]]; then
    printf '%s\n' 'Key retrieval did not return one nonempty value.' >&2
    exit 1
  fi
  export GEMINI_API_KEY="$feedback_key_value"
  unset GOOGLE_API_KEY
  feedback_exit_code=0
  feedback_console="$(.venv/bin/python scripts/analyze_video.py "$@" 2>&1)" || feedback_exit_code=$?
  printf '%s\n' "${feedback_console//"$feedback_key_value"/[REDACTED]}"
  exit "$feedback_exit_code"
)
```

Then run a session, with an existing working directory and unused output path:

```bash
run_feedback_video "<GCS_URI>" \
  --gcs-project "$GOOGLE_CLOUD_PROJECT" --prompt-file prompts/00-ingest-video.md \
  --model "${GEMINI_MODEL:-gemini-4-carbon}" \
  --output "<WORK_DIR>/video-01-observations.txt"
```

The signed-in gcloud account must be allowed to retrieve this key. To reuse
the workflow in another project, update `GEMINI_API_KEY_RESOURCE`,
`GOOGLE_CLOUD_PROJECT`, and the matching bucket/service agent. Do not infer
either from a bucket name or search unrelated credential stores.

Never run a bare key-printing command, enable shell tracing around credentials,
paste a value into a prompt, or commit it to a file. In particular, gcloud key
creation can print the key in its operation-progress output despite `--format`.
Any separately authorized key creation/rotation must capture both stdout and
stderr and emit only selected non-secret metadata. Do not recreate keys on
ordinary report runs.

## Deepgram transcription

`scripts/transcribe_deepgram.py` turns one or more recordings into one
speaker-labelled Markdown transcript. Use it only when a transcript is
requested or exact speech timing is needed; it sends audio to Deepgram.

**The key**

| Setting | Value |
|---------|-------|
| Preferred source | `DEEPGRAM_API_KEY` in the process environment |
| Alternate source | `DEEPGRAM_KEY_FILE`, or `--key-file`, pointing to a protected file containing only the key |
| Precedence | `--key-file`, then `DEEPGRAM_API_KEY`, then `DEEPGRAM_KEY_FILE` |
| Model | `DEEPGRAM_MODEL` or `--model`, default `nova-3` |
| Audio sent | Mono 16 kHz FLAC extracted from the original recording |

- There is no built-in key path. If no key is configured, the helper stops
  with an error instead of searching the filesystem.
- The helper reads the key itself and sends it only in the request header.
  Error output is redacted.
- Never `cat`, echo or paste the key. To prove the key isn't in a folder,
  count matches instead: `grep -r -l -F -f <KEY_FILE> <DIR> | wc -l`.
- If the key file is missing, ask the user where the key is. Searching other
  projects' `.env` files for credentials is refused by the session's safety
  checks, and that is intended.

**Usage**

```bash
python3 scripts/transcribe_deepgram.py --work-dir "<WORK_DIR>" \
  --output "<SESSION_DIR>/transcript-<DATE>.md" --title "<TITLE>" \
  --speaker "0=<NAME>" --speaker "1=<NAME>" "<VIDEO_PATH_1>" "<VIDEO_PATH_2>"
```

- **Output.** One Markdown file: a header table (file, length, confidence)
  and one section per recording. Consecutive paragraphs from one speaker are
  merged into a single `**[hh:mm:ss] Name:**` turn.
- **Working files.** `audio-NN.flac` and the raw `deepgram-NN.json` stay in
  `<WORK_DIR>`. Existing working files and an existing output are refused.
- **Rebuilding.** Pass saved `deepgram-NN.json` files instead of media to
  rename speakers or rebuild the file. That makes no API call and needs no key.
- **Speaker labels.** Deepgram's speaker split sometimes credits short
  replies to the wrong person near a change of speaker. Say so in the
  transcript header.

## Cloud infrastructure setup is separate from analysis

For a new project, or an explicitly requested repair, an authorized
administrator can enable required APIs and create its Gemini service identity.
Set these values first:

```bash
export GOOGLE_CLOUD_PROJECT="your-gcp-project-id"
export GOOGLE_CLOUD_PROJECT_NUMBER="your-project-number"
export GCS_BUCKET="your-private-bucket-name"
export GCS_REGION="europe-west3"
```

```bash
gcloud services enable generativelanguage.googleapis.com storage.googleapis.com iam.googleapis.com \
  --project="$GOOGLE_CLOUD_PROJECT"

gcloud beta services identity create --service=generativelanguage.googleapis.com \
  --project="$GOOGLE_CLOUD_PROJECT"
```

The resulting service agent normally has the form:

```text
service-${GOOGLE_CLOUD_PROJECT_NUMBER}@gcp-sa-generativelanguage.iam.gserviceaccount.com
```

Confirm the actual returned identity before granting access.

Key management through gcloud also requires the API Keys API and permission
to manage/retrieve the intended key. Key creation and IAM changes require
separate authorization; do not perform them just because an analysis fails.

Only if the intended bucket does not exist, create it with private access:

```bash
gcloud storage buckets create "gs://${GCS_BUCKET}" \
  --project="$GOOGLE_CLOUD_PROJECT" --location="$GCS_REGION" \
  --uniform-bucket-level-access --public-access-prevention
```

After resolving the actual service identity, grant read access on the intended
bucket only:

```bash
GEMINI_SERVICE_AGENT="service-${GOOGLE_CLOUD_PROJECT_NUMBER}@gcp-sa-generativelanguage.iam.gserviceaccount.com"

gcloud storage buckets add-iam-policy-binding "gs://${GCS_BUCKET}" \
  --member="serviceAccount:${GEMINI_SERVICE_AGENT}" \
  --role=roles/storage.objectViewer --project="$GOOGLE_CLOUD_PROJECT"

gcloud storage buckets describe "gs://${GCS_BUCKET}" \
  --project="$GOOGLE_CLOUD_PROJECT" --format=json

gcloud storage buckets get-iam-policy "gs://${GCS_BUCKET}" \
  --project="$GOOGLE_CLOUD_PROJECT" --format=json
```

The caller also needs the source-object and project access required for its
operations. Do not grant public access, broad project roles, or permissions on
unrelated buckets. For another project, replace the project, bucket, and
service identity together; do not reuse a sample service agent blindly.

The implementation follows Google's
[file-registration guide](https://ai.google.dev/gemini-api/docs/file-input-methods#registration)
and [generateContent registration example](https://ai.google.dev/gemini-api/docs/generate-content/file-input-methods#registration).
Registration uses an OAuth-only session to the fixed Files REST endpoint;
generation uses a separate API-key client. The helper never downloads GCS
objects, changes IAM, or deletes their source objects/registration references.
`--keep` applies only to direct local uploads.

## Helper interfaces and output

- `analyze_video.py` accepts one local file or one `gs://bucket/object` URI.
  A local path goes to temporary Gemini Files API storage, not the GCS bucket.
- `--gcs-project` overrides `GOOGLE_CLOUD_PROJECT` for a `gs://` input. One of
  the two is required; there is no built-in project default.
- Give exactly one positional prompt or `--prompt-file`. Prompt 0 can be sent
  directly from `prompts/00-ingest-video.md` without filling placeholders.
- `--output` saves only a nonempty model response, without console progress
  or the response header. Console output still exists. Parent directories
  must exist; an existing output is refused and never intentionally overwritten.
- GCS inputs require a bucket/object URI with no query/fragment. If gcloud
  metadata includes `#generation`, record that generation separately; do not
  pass the suffix to the helper or silently rewrite ambiguous object names.
- `analyze_existing.py` re-prompts an accessible retained local-upload reference.
  It takes a positional prompt and does not have the main helper's
  `--prompt-file`/`--output` flags. It is not a GCS registration helper.
- GCS references remain in place. Local uploads are cleaned up by default;
  use `--keep` only when retaining one is intended. Source video remains untouched.
- Observations are working evidence, not a final report or a verbatim transcript.
  The assistant verifies them and applies Prompts 1–4 for the one results file.

## Temporary verification and optional screenshot export

Source review is separate from delivering screenshots. Temporary frames or
an audio-only pass can check difficult labels, speech, and timing even for a
Markdown-only report. Use an already-authorized local source and `<WORK_DIR>`;
do not silently download cloud objects or attach working files to the report.

For example, inspect a frame at a measured position in a local source:

```bash
ffmpeg -nostdin -hide_banner -loglevel error -ss 00:00:14 -i "<VIDEO_PATH>" \
  -frames:v 1 -n "<WORK_DIR>/check-00-00-14.png"
```

View the image before making an observation. A sampled still cannot establish
an entire interaction. If speech needs checking, use
[the Deepgram helper](#deepgram-transcription) on the original recording.
Its times follow the original's clock. Unless the user asked for the
transcript as a deliverable, keep it in the working directory.

For a long recording, sample frames every few minutes plus at each moment
the transcript points to. Record original/remux/clip relationships, measured
durations/start times, known clip offsets, and remaining uncertainty. Do not
infer an offset from differing container durations or cite MKV frame times as
verified MP4 times without alignment evidence.

Only when screenshot delivery is requested, use
[Prompt 5](prompts/05-video-timestamps.md), `scripts/extract_frames.sh`, and
[Prompt 6](prompts/06-report-evidence.md). The extractor needs a local recording,
not a GCS URI or Gemini reference. Use local feedback IDs in filenames and
relative links from the report; preserve detailed textual locations as well.

## Troubleshooting

| Symptom | Check / action |
|---------|----------------|
| `ACCESS_TOKEN_SCOPE_INSUFFICIENT` at registration | Grant `devstorage.read_only` using the consent helper; refreshing old ADC or adding bucket roles does not add consent |
| Invalid scope ending in bare `/auth/` | Use `bash scripts/authorize_google.sh` instead of copying a truncated scope URL |
| Google blocks the OAuth application | Stop; use an approved client or administrator approval, not a warning bypass; the retriever scope is unnecessary here |
| Missing API key / key retrieval failure | Check the named active key and gcloud account's access; never print the value to diagnose it |
| Missing project for a GCS video | Set `GOOGLE_CLOUD_PROJECT` or pass `--gcs-project`; there is no built-in default |
| Registration access denied | Check caller access, selected quota project, Gemini service identity, and bucket-level read grant; do not make the bucket public |
| Bad/missing video MIME type | Inspect the actual container/codecs and object metadata; renaming an MKV to `.mp4` does not convert it |
| Wrong UI text or timestamps in observations | Check original frames/audio and measured duration; correct the report and disclose unresolved uncertainty |
| Model request unavailable or rejected | Verify an available video-capable model with `--model`; do not blindly retry historical defaults |
| Existing output refused | Choose a new working filename; preserve previous evidence and completed reports |
| gcloud: "Reauthentication failed … cannot prompt during non-interactive execution" | The sign-in expired; the user runs `! gcloud auth login` in the session, then retry the upload |
| Deepgram HTTP 401/403 | The key is wrong or revoked; ask the user for the current key location; never print the key to diagnose it |
| Gemini timestamps far from the transcript | Expected on long recordings; cite Deepgram times for speech and checked frames for screen state |

If the sole video source cannot be analyzed, request a usable path instead
of claiming there was no feedback. With other sources available, partial
results must state which video coverage is missing. Follow the supplied
writing style guide when present; otherwise use plain, fact-first prose.
