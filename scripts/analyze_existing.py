import argparse
import os
import sys
import time

from google import genai

DEFAULT_MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.8-flash")


def normalize_file_name(raw: str) -> str:
    """Accept full URI, 'files/abc123', or bare 'abc123' and return 'files/abc123'."""
    raw = raw.strip().rstrip("/")
    if raw.startswith("http://") or raw.startswith("https://"):
        raw = raw.split("/")[-1]
    if raw.startswith("files/"):
        return raw
    return f"files/{raw}"


def analyze_existing(
    file_name: str,
    prompt: str,
    model: str = DEFAULT_MODEL,
    poll_interval: float = 2.0,
    poll_timeout: float = 600.0,
) -> str:
    """Run a prompt against an already-uploaded Gemini file."""
    client = genai.Client()

    name = normalize_file_name(file_name)
    print(f"Fetching {name} ...", flush=True)
    uploaded = client.files.get(name=name)
    print(f"  state: {uploaded.state.name}", flush=True)

    deadline = time.time() + poll_timeout
    while uploaded.state.name == "PROCESSING":
        if time.time() > deadline:
            raise TimeoutError(
                f"File still PROCESSING after {poll_timeout:.0f}s"
            )
        time.sleep(poll_interval)
        uploaded = client.files.get(name=name)
        print(f"  state: {uploaded.state.name}", flush=True)

    if uploaded.state.name != "ACTIVE":
        raise RuntimeError(
            f"File state is {uploaded.state.name}, not ACTIVE"
        )

    print(f"Generating content with {model} ...", flush=True)
    response = client.models.generate_content(
        model=model,
        contents=[uploaded, prompt],
    )
    return response.text


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Run a Gemini prompt against an already-uploaded file."
    )
    parser.add_argument(
        "file",
        help="Existing file: full URI, 'files/abc123', or bare 'abc123'",
    )
    parser.add_argument("prompt", help="Prompt to send alongside the file")
    parser.add_argument(
        "--model",
        default=DEFAULT_MODEL,
        help=f"Gemini model name (default: {DEFAULT_MODEL})",
    )
    args = parser.parse_args()

    if not os.environ.get("GEMINI_API_KEY") and not os.environ.get("GOOGLE_API_KEY"):
        print(
            "Error: set GEMINI_API_KEY (or GOOGLE_API_KEY) in your environment.",
            file=sys.stderr,
        )
        return 1

    result = analyze_existing(args.file, args.prompt, model=args.model)
    print("\n--- Response ---")
    print(result)
    return 0


if __name__ == "__main__":
    sys.exit(main())
