# Working with the existing checkout

Lifecycle: active
Role: runbook
Project: live-interviewer
Updated: 2026-12-21

## Baseline and runtimes

The current `feat/openai-live-interviewer` branch combines the Gemini prototype and the reporting defaults from `main`. The local server uses Python and serves browser modules directly. Run in Chromium on loopback. Install `scripts/requirements-live.txt` for OpenAI or local use, and `scripts/requirements.txt` for the full suite including Gemini.

## Existing commands

Run these from the repository root with a configured virtual environment. The context check uses a private manifest. The launch command can start a live provider session once the operator connects.

```bash
.venv/bin/python -B -m unittest tests.test_live_interviewer
.venv/bin/python -B -m unittest discover -v
./scripts/start_live.sh /path/to/live-context.json --check-context
./scripts/start_live.sh /path/to/live-context.json
```

For documentation only, run `cd specs`, then `docs index .` and `docs check . --stale 14`.

## Browser and isolation

Run `.venv/bin/python -B tests/browser_live.py -v` with Playwright, Python 3.11+ and Chromium. `LIVE_LONG=1` exercises an extended silence interval. Use synthetic documents and media, isolated profiles, unique temporary output directories and ephemeral loopback ports. Set `LIVE_SCREENSHOTS` to an external directory to inspect screenshots. The offline checks do not require API access.

## Access

Start `./scripts/start_live.sh /path/to/live-context.json` to prepare and connect, or use `--provider local` to rehearse with typed feedback. The local UI uses `127.0.0.1:8765` by default. Choose a provider and confirm the sharing scope before starting.

Set private credentials in the environment or the ignored local environment file. `OPENAI_INTERVIEW_API_KEY` overrides `OPENAI_API_KEY`. The optional `OPENAI_INTERVIEW_KEY_SUFFIX` guard rejects a mismatched key. Use Gemini credentials only for Gemini services. See the repository's `TOOLS.md` for operational details and [open checks](followup-log.md) for verification scope.
