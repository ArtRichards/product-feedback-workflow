#!/usr/bin/env bash
# Authorize GCS video registration only. Gemini generation uses an API key;
# this helper intentionally does not request generative-language.retriever.
# Usage: bash scripts/authorize_google.sh [--project PROJECT_ID] [gcloud login flags]
set -euo pipefail

gcs_auth_project="${GOOGLE_CLOUD_PROJECT:-}"
gcs_auth_args=()
while (($#)); do
  case "$1" in
    --project)
      if (($# < 2)) || [[ -z "$2" || "$2" == --* ]]; then
        printf '%s\n' 'Error: --project requires a project ID.' >&2
        exit 2
      fi
      gcs_auth_project="$2"
      shift 2
      ;;
    --project=*)
      gcs_auth_project="${1#*=}"
      if [[ -z "$gcs_auth_project" ]]; then
        printf '%s\n' 'Error: --project requires a project ID.' >&2
        exit 2
      fi
      shift
      ;;
    --scopes|--scopes=*)
      printf '%s\n' 'Error: this helper supplies the complete GCS scopes; omit --scopes.' >&2
      exit 2
      ;;
    *)
      gcs_auth_args+=("$1")
      shift
      ;;
  esac
done

if [[ -z "$gcs_auth_project" ]]; then
  printf '%s\n' 'Error: set GOOGLE_CLOUD_PROJECT or pass --project PROJECT_ID.' >&2
  exit 2
fi

gcs_auth_scopes=(
  'https://www.googleapis.com/auth/cloud-platform'
  'https://www.googleapis.com/auth/devstorage.read_only'
)
printf -v gcs_auth_scope_list '%s,' "${gcs_auth_scopes[@]}"

exec gcloud auth application-default login \
  "--project=$gcs_auth_project" \
  "--scopes=${gcs_auth_scope_list%,}" \
  "${gcs_auth_args[@]}"
