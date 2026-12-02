#!/usr/bin/env python3
"""Transcribe recordings with Deepgram into one speaker-labelled Markdown file.

Usage:
  python3 scripts/transcribe_deepgram.py --work-dir <WORK_DIR> \
      --output <SESSION_DIR>/transcript-<DATE>.md --title "<TITLE>" \
      --speaker 0=Alice --speaker "1=Designer" <RECORDING> [<RECORDING> ...]

Each RECORDING is a local video/audio file, or a Deepgram JSON response saved
by an earlier run (rebuilds the Markdown without calling Deepgram). For media,
the helper extracts mono 16 kHz FLAC into the work directory, sends it to
Deepgram, and saves the raw response there as deepgram-NN.json. Existing
working files and an existing output are refused, never overwritten.

The key comes from --key-file, then DEEPGRAM_API_KEY, then DEEPGRAM_KEY_FILE. There is no built-in default
key path. The key is never printed. Standard library only; ffmpeg/ffprobe are
needed for media input.
"""
import argparse
import json
import os
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

LISTEN_URL = "https://api.deepgram.com/v1/listen"
REQUEST_TIMEOUT = 900


def ts(seconds: float) -> str:
    s = int(seconds)
    return f"{s // 3600:02d}:{s % 3600 // 60:02d}:{s % 60:02d}"


def parse_speakers(pairs):
    names = {}
    for pair in pairs or []:
        index, sep, name = pair.partition("=")
        if not sep or not index.strip().isdigit() or not name.strip():
            raise ValueError(f"--speaker must look like 0=Name, got {pair!r}")
        names[int(index)] = name.strip()
    return names


def load_key(key_file=None) -> str:
    if key_file is None and os.environ.get("DEEPGRAM_API_KEY"):
        key = os.environ["DEEPGRAM_API_KEY"]
    else:
        path = key_file or os.environ.get("DEEPGRAM_KEY_FILE")
        if not path:
            raise RuntimeError(
                "Set DEEPGRAM_API_KEY, DEEPGRAM_KEY_FILE, or --key-file."
            )
        try:
            key = Path(path).read_text()
        except OSError:
            raise RuntimeError(f"Cannot read the Deepgram key file {path}.") from None
    key = key.strip()
    if not key or any(c.isspace() for c in key):
        raise RuntimeError("The Deepgram key is empty or malformed.")
    return key


def alternative(data: dict) -> dict:
    return data["results"]["channels"][0]["alternatives"][0]


def format_turns(data: dict, names: dict) -> list:
    """Merge consecutive paragraphs by the same speaker into one turn each."""
    turns, current, start, texts = [], None, 0.0, []
    for paragraph in alternative(data).get("paragraphs", {}).get("paragraphs", []):
        speaker = paragraph.get("speaker")
        text = " ".join(s["text"] for s in paragraph.get("sentences", []))
        if texts and speaker == current:
            texts.append(text)
            continue
        if texts:
            turns.append((start, current, " ".join(texts)))
        current, start, texts = speaker, paragraph.get("start", 0.0), [text]
    if texts:
        turns.append((start, current, " ".join(texts)))
    return [
        f"**[{ts(t)}] {names.get(s, f'Speaker {s}')}:** {text}" for t, s, text in turns
    ]


def media_duration(path: Path):
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "csv=p=0", str(path)],
            check=True, capture_output=True, text=True,
        ).stdout.strip()
        return float(out)
    except (OSError, subprocess.CalledProcessError, ValueError):
        return None


def extract_audio(media: Path, flac: Path) -> None:
    if flac.exists():
        raise FileExistsError(f"{flac} already exists; choose a new work directory.")
    subprocess.run(
        ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-i", str(media),
         "-vn", "-map", "0:a:0", "-ac", "1", "-ar", "16000", "-c:a", "flac", "-n", str(flac)],
        check=True,
    )


def transcribe(flac: Path, key: str, model: str, language: str) -> dict:
    query = urllib.parse.urlencode({
        "model": model, "language": language, "smart_format": "true",
        "punctuate": "true", "diarize": "true", "paragraphs": "true",
        "filler_words": "false",
    })
    request = urllib.request.Request(
        f"{LISTEN_URL}?{query}", data=flac.read_bytes(), method="POST",
        headers={"Authorization": f"Token {key}", "Content-Type": "audio/flac"},
    )
    try:
        with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        body = error.read().decode("utf-8", "replace")[:500].replace(key, "[REDACTED]")
        raise RuntimeError(f"Deepgram returned HTTP {error.code}: {body}") from None


def build_markdown(title, sources, names, model) -> str:
    lines = [f"# {title}", ""]
    if names:
        named = ", ".join(f"Speaker {i} = {n}" for i, n in sorted(names.items()))
        lines.append(f"- **Speakers:** {named}. Deepgram separated the voices; the names were supplied by the requester. Short replies near a change of speaker are sometimes credited to the wrong person.")
    lines.append(f"- **Method:** Deepgram `{model}` with speaker separation and smart formatting. Machine output, not a checked verbatim transcript.")
    lines.append("- **Timestamps:** `[hh:mm:ss]` is the position in each original recording.")
    lines += ["", "| | File | Length | Confidence |", "|---|---|---|---|"]
    for i, (path, duration, data, _) in enumerate(sources, 1):
        length = ts(duration)[3:] if duration is not None else "unknown"
        confidence = alternative(data).get("confidence")
        conf = f"{confidence:.3f}" if isinstance(confidence, (int, float)) else "—"
        lines.append(f"| Recording {i} | `{path}` | {length} | {conf} |")
    for i, (path, duration, data, turns) in enumerate(sources, 1):
        lines += ["", "---", "", f"## Recording {i} — {Path(path).name}", ""]
        lines.append("\n\n".join(turns) if turns else "_No speech recognised._")
    return "\n".join(lines) + "\n"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("recordings", nargs="+", help="media files or saved Deepgram JSON")
    parser.add_argument("--work-dir", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--title", default="Transcript")
    parser.add_argument("--speaker", action="append", metavar="N=NAME")
    parser.add_argument(
        "--model", default=os.environ.get("DEEPGRAM_MODEL", "nova-3")
    )
    parser.add_argument("--language", default="en")
    parser.add_argument("--key-file")
    args = parser.parse_args(argv)

    try:
        names = parse_speakers(args.speaker)
        if args.output.exists():
            raise FileExistsError(f"{args.output} already exists; choose a new name.")
        if not args.work_dir.is_dir():
            raise FileNotFoundError(f"Work directory {args.work_dir} does not exist.")
        needs_api = any(not r.endswith(".json") for r in args.recordings)
        key = load_key(args.key_file) if needs_api else None
        sources = []
        for i, recording in enumerate(args.recordings, 1):
            path = Path(recording)
            if recording.endswith(".json"):
                data = json.loads(path.read_text())
                duration = data.get("metadata", {}).get("duration")
            else:
                saved = args.work_dir / f"deepgram-{i:02d}.json"
                if saved.exists():
                    raise FileExistsError(f"{saved} already exists; choose a new work directory.")
                flac = args.work_dir / f"audio-{i:02d}.flac"
                extract_audio(path, flac)
                print(f"Recording {i}: sending {flac.name} to Deepgram…", file=sys.stderr)
                data = transcribe(flac, key, args.model, args.language)
                saved.write_text(json.dumps(data))
                duration = media_duration(path)
            sources.append((recording, duration, data, format_turns(data, names)))
        args.output.write_text(build_markdown(args.title, sources, names, args.model))
    except (OSError, ValueError, RuntimeError, KeyError, subprocess.CalledProcessError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    print(f"Wrote {args.output}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
