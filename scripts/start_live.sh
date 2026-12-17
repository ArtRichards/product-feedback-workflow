#!/usr/bin/env bash
# Launch the Gemini Live product-feedback interviewer with automatic venv,
# .env.local, and output-directory discovery (generic, product-agnostic).
#
# Defaults:
#   - Model/protocol: gemini-live-duplex-1 via Live Interactions API (true
#     full-duplex parallel audio/video/speech + overlapping dialogue).
#     Pass `--model gemini-4-live` for classic BidiGenerateContent.
#   - Python venv:    $PRODUCT_FEEDBACK_PYTHON, then <repo>/.venv, then
#                     ~/opt/product-feedback-workflow/.venv, then python3.
#   - Credentials:    $PRODUCT_FEEDBACK_ENV_FILE or <repo>/.env.local
#                     (passed via --env-file; secrets are never printed).
#   - Output dir:     <manifest_dir>/live-YYYY-MM-DD_HHMMSS/ when a manifest
#                     is given (else <repo>/sessions/live-YYYY-MM-DD_HHMMSS/),
#                     writing live-observations.md, live-transcript.md,
#                     live-notes.json, live-events.jsonl, and frames/*.png.
#   - Browser UI:     Opens http://127.0.0.1:8765/ unless --no-open is passed.
#
# Context manifest scopes (see scripts/live-context.example.json):
#   baseline, foundations, milestones (active specs prioritized by mtime and
#   project subfolder), tickets, code (read-only), docs, session_notes.
#
# Usage:
#   ./scripts/start_live.sh /path/to/live-context.json [extra live_session.py args...]
#   ./scripts/start_live.sh --context-manifest /path/to/live-context.json --output-dir /path/to/out
#   ./scripts/start_live.sh /path/to/live-context.json --check-context
#   LIVE_CONTEXT_MANIFEST=/path/to/live-context.json ./scripts/start_live.sh
#
# Environment variables:
#   PRODUCT_FEEDBACK_PYTHON   Override Python interpreter path.
#   PRODUCT_FEEDBACK_ENV_FILE Override .env.local path.
#   LIVE_CONTEXT_MANIFEST     Default manifest path if none is passed.
#   GEMINI_LIVE_MODEL         Override default Live model ID.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"

find_python() {
  local cand
  for cand in \
    "${PRODUCT_FEEDBACK_PYTHON:-}" \
    "$REPO_DIR/.venv/bin/python" \
    "$HOME/opt/product-feedback-workflow/.venv/bin/python" \
    "$(command -v python3 2>/dev/null || true)"; do
    if [[ -n "$cand" && -x "$cand" ]]; then
      if "$cand" -c "import google.genai, websockets" >/dev/null 2>&1; then
        printf '%s\n' "$cand"
        return 0
      fi
    fi
  done
  return 1
}

manifest_arg=""
has_manifest=0
has_env_file=0
has_output_dir=0
want_open=1
is_dry_or_help=0
passthrough=()

# Optional positional first argument: path to a JSON context manifest
if [[ $# -gt 0 && "$1" != -* && -f "$1" ]]; then
  manifest_arg="$1"
  has_manifest=1
  shift
fi

while [[ $# -gt 0 ]]; do
  case "$1" in
    --no-open)
      want_open=0
      shift
      ;;
    --open)
      want_open=1
      shift
      ;;
    --context-manifest)
      has_manifest=1
      if [[ $# -ge 2 ]]; then
        manifest_arg="$2"
        passthrough+=("$1" "$2")
        shift 2
      else
        passthrough+=("$1")
        shift
      fi
      ;;
    --context-manifest=*)
      has_manifest=1
      manifest_arg="${1#*=}"
      passthrough+=("$1")
      shift
      ;;
    --env-file)
      has_env_file=1
      if [[ $# -ge 2 ]]; then
        passthrough+=("$1" "$2")
        shift 2
      else
        passthrough+=("$1")
        shift
      fi
      ;;
    --env-file=*)
      has_env_file=1
      passthrough+=("$1")
      shift
      ;;
    --output-dir)
      has_output_dir=1
      if [[ $# -ge 2 ]]; then
        passthrough+=("$1" "$2")
        shift 2
      else
        passthrough+=("$1")
        shift
      fi
      ;;
    --output-dir=*)
      has_output_dir=1
      passthrough+=("$1")
      shift
      ;;
    --check-context|-h|--help)
      is_dry_or_help=1
      want_open=0
      passthrough+=("$1")
      shift
      ;;
    *)
      passthrough+=("$1")
      shift
      ;;
  esac
done

# Fall back to LIVE_CONTEXT_MANIFEST env var when no manifest flag/arg was supplied
if [[ $has_manifest -eq 0 && -n "${LIVE_CONTEXT_MANIFEST:-}" ]]; then
  manifest_arg="$LIVE_CONTEXT_MANIFEST"
  has_manifest=1
fi

if ! PYTHON_BIN="$(find_python)"; then
  printf '%s\n' "Error: No Python environment with google-genai and websockets found." >&2
  printf '%s\n' "Install dependencies with:" >&2
  printf '%s\n' "  cd \"$REPO_DIR\" && python3 -m venv .venv && .venv/bin/pip install -r scripts/requirements.txt" >&2
  exit 1
fi

cmd=("$PYTHON_BIN" "$SCRIPT_DIR/live_session.py")

if [[ -n "$manifest_arg" ]]; then
  # Only add --context-manifest if it came from positional arg or env var
  already_in_passthrough=0
  for arg in "${passthrough[@]}"; do
    if [[ "$arg" == "--context-manifest" || "$arg" == --context-manifest=* ]]; then
      already_in_passthrough=1
      break
    fi
  done
  if [[ $already_in_passthrough -eq 0 ]]; then
    cmd+=(--context-manifest "$manifest_arg")
  fi
fi

if [[ $has_env_file -eq 0 && $is_dry_or_help -eq 0 ]]; then
  env_candidate="${PRODUCT_FEEDBACK_ENV_FILE:-$REPO_DIR/.env.local}"
  if [[ -f "$env_candidate" ]]; then
    cmd+=(--env-file "$env_candidate")
  fi
fi

if [[ $has_output_dir -eq 0 && $is_dry_or_help -eq 0 && -n "$manifest_arg" ]]; then
  manifest_dir="$(cd "$(dirname "$manifest_arg")" && pwd)"
  stamp="$(date +%Y-%m-%d_%H%M%S)"
  cmd+=(--output-dir "$manifest_dir/live-$stamp")
fi

if [[ $want_open -eq 1 && $is_dry_or_help -eq 0 ]]; then
  cmd+=(--open)
fi

if [[ ${#passthrough[@]} -gt 0 ]]; then
  cmd+=("${passthrough[@]}")
fi

exec "${cmd[@]}"
