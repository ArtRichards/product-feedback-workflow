#!/usr/bin/env bash
# Extract one PNG frame per line of timestamps.txt from a meeting recording.
#
# Usage: ./extract_frames.sh <timestamps_file> <video.mp4> [out_dir]
#
# timestamps.txt line format (pipe-separated):
#   <id>|<HH:MM:SS>|<description>
# Lines starting with # are comments; NOT_FOUND timestamps are skipped.
# Put the report's local feedback ID in <id> (e.g. FB-001_login-error)
# so filenames map to findings without an issue tracker. End with a newline.
set -euo pipefail

TS_FILE="${1:-$(dirname "$0")/timestamps.txt}"
VIDEO="${2:?path to recording .mp4 required as 2nd arg (or edit default)}"
OUT_DIR="${3:-$(dirname "$0")/screenshots}"

mkdir -p "$OUT_DIR"

while IFS='|' read -r id ts desc; do
  [[ -z "$id" || "$id" == \#* ]] && continue
  if [[ "$ts" == "NOT_FOUND" ]]; then
    echo "SKIP  $id (not found in video: $desc)"
    continue
  fi
  safe_ts="${ts//:/-}"
  out="$OUT_DIR/${id}_${safe_ts}.png"
  # -ss before -i = fast seek; -nostdin is REQUIRED — without it ffmpeg
  # consumes the while-loop's stdin and truncates subsequent line IDs.
  ffmpeg -nostdin -hide_banner -loglevel error -ss "$ts" -i "$VIDEO" -frames:v 1 -q:v 2 -y "$out"
  echo "WROTE $out ($desc)"
done < "$TS_FILE"
