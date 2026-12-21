# Working with the existing checkout

Lifecycle: active
Role: runbook
Project: live-interviewer
Updated: 2026-12-21

## Baseline and runtimes

The browser prototype lives on `feat/live-interviewer` at `508b86f`. The reporting branch `main` at `c88f484` carries a newer video analysis default. Inspect both before building on the prototype. The proposed branch name is `feat/openai-live-interviewer`. Keep the foundation available on that branch.

On 2026-12-21 the checkout had Python 3.12.3, a local `.venv`, Bash, Chromium, ChromeDriver, docs-cli 2.1.0 and 16 available CPU cores. The original interface is served locally by Python. No frontend build is required for the existing prototype.

## Existing commands

Run these from the repository root with the live prototype present. The context check uses a private manifest. The launch command can start a live provider session once the operator connects.

```bash
.venv/bin/python -B -m unittest tests.test_live_interviewer
.venv/bin/python -B -m unittest discover -v
./scripts/start_live.sh /path/to/live-context.json --check-context
./scripts/start_live.sh /path/to/live-context.json
```

For documentation only, run `cd specs`, then `docs index .` and `docs check . --stale 14`.

## Timing and isolation

An earlier offline baseline on 2026-12-21 reported 90 tests in 0.243 seconds on the Gemini branch and 78 tests in 0.189 seconds on main. Those are unittest timings before the proposed changes. This foundation pass ran documentation checks only. Targeted, browser, deep and new implementation timings remain unmeasured.

Use one checkout and isolated temporary output directories. Give browser checks separate profiles and ports. Serialise access to physical capture devices. No background snapshot runner is configured.

## Browser and access

The current launcher serves the local UI at `127.0.0.1:8765` by default. The operator chooses the shared surface and grants microphone permission. A browser acceptance harness for the new controls remains to be built.

The existing launcher checks Google dependencies. The new design needs separate provider loading and server-side credentials for selected services only. Never print keys or read private configuration into docs. Availability of live models, account permissions and paid calls was not verified. Offline development can proceed using recorded synthetic provider events.
