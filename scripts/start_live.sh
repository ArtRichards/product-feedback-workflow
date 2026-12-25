#!/usr/bin/env bash
# Launch a local interview or prepare private context. See --help for model options.
# A positional manifest is equivalent to --context-manifest. Repeat the flag for a picker.
# --check-context always stays offline. --prepare uses local sources unless --refine is set.
set -euo pipefail

script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo_dir="$(cd "$script_dir/.." && pwd)"
python_bin="${PRODUCT_FEEDBACK_PYTHON:-$repo_dir/.venv/bin/python}"
if [[ ! -x "$python_bin" && -z "${PRODUCT_FEEDBACK_PYTHON:-}" ]]; then
  python_bin="$(command -v python3)"
fi
args=()
if [[ $# -gt 0 && "$1" != -* ]]; then
  args+=(--context-manifest "$1")
  shift
fi
open=1
use_env=1
for arg in "$@"; do
  case "$arg" in
    --no-open) open=0; continue ;;
    --check-context|--sessions|--status|--status=*|--activity|--activity=*|--stop|--stop=*|--report|--report=*|-h|--help) open=0; use_env=0 ;;
    --prepare|--research-only|--research-only=*) open=0 ;;
    --env-file|--env-file=*) use_env=0 ;;
  esac
  args+=("$arg")
done
file="${PRODUCT_FEEDBACK_ENV_FILE:-$repo_dir/.env.local}"
if [[ $use_env == 1 && -f "$file" ]]; then args+=(--env-file "$file"); fi
if [[ $open == 1 ]]; then args+=(--open); fi
exec "$python_bin" "$script_dir/live_session.py" "${args[@]}"
