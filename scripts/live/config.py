"""Isolate model routing and credentials from the browser and offline tools."""

from __future__ import annotations

import asyncio
import os
import re
import subprocess
from pathlib import Path

DEFAULT_LIVE_MODEL = "gpt-live-1.2"
GEMINI_LIVE = "gemini-live-duplex-1"
TEXT_DEFAULTS = {
    "openai": "gpt-6-luna",
    "gemini": "gemini-4-carbon",
    "anthropic": "claude-sonnet-5-6",
    "local": "local",
}
ROOT = Path(__file__).resolve().parents[2]


def select_protocol(model: str, explicit_protocol: str = "auto") -> str:
    name = model.removeprefix("models/")
    if name.startswith("gpt-live-"):
        return "webrtc"
    if name == "local":
        return "local"
    if explicit_protocol in ("interactions", "bidi"):
        return explicit_protocol
    return "interactions" if name.startswith("gemini-live-") or "duplex" in name else "bidi"


def supports_discrete_text_input(model: str, protocol: str) -> bool:
    return protocol == "bidi" or (protocol == "interactions" and "duplex" not in model)


def load_env_file(path: Path) -> dict[str, str]:
    """Parse a .env file without mutating os.environ or printing secret values."""
    values: dict[str, str] = {}
    if not path.is_file():
        raise FileNotFoundError(f"Env file not found: {path}")
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].strip()
        if "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
            val = val[1:-1]
        if key:
            values[key] = val
    return values


def resolve_gemini_api_key(
    env_file: Path | None = None,
    *,
    allow_managed_key: bool = True,
) -> str:
    """Resolve Gemini API key from env, optional env file, or Cloud-managed key resource."""
    file_env = load_env_file(env_file) if env_file else {}
    for var in ("GEMINI_API_KEY", "GOOGLE_API_KEY"):
        val = (os.environ.get(var) or file_env.get(var) or "").strip()
        if val:
            return val

    resource = (
        os.environ.get("GEMINI_API_KEY_RESOURCE") or file_env.get("GEMINI_API_KEY_RESOURCE") or ""
    ).strip()
    if resource and allow_managed_key:
        env = {
            **os.environ,
            "CLOUDSDK_CORE_LOG_HTTP": "false",
            "CLOUDSDK_CORE_DISABLE_FILE_LOGGING": "true",
        }
        proc = subprocess.run(
            [
                "gcloud",
                "services",
                "api-keys",
                "get-key-string",
                resource,
                "--format=value(keyString)",
                "--quiet",
            ],
            capture_output=True,
            text=True,
            env=env,
            timeout=30,
            check=False,
        )
        key_str = proc.stdout.strip()
        if proc.returncode == 0 and key_str and "\n" not in key_str and "\r" not in key_str:
            return key_str
        raise RuntimeError(
            "Unable to retrieve GEMINI_API_KEY_RESOURCE via gcloud; check `gcloud auth login` "
            "or set GEMINI_API_KEY in the environment."
        )

    raise RuntimeError(
        "No Gemini API key found. Set GEMINI_API_KEY (or pass --env-file with "
        "GEMINI_API_KEY / GEMINI_API_KEY_RESOURCE)."
    )


def redact_secret(text: str, secret: str | None) -> str:
    if not secret:
        return text
    return text.replace(secret, "[REDACTED]")


class Settings:
    def __init__(self, args):
        self.env_file = Path(args.env_file).expanduser() if args.env_file else None
        values = {**(load_env_file(self.env_file) if self.env_file else {}), **os.environ}
        self.anthropic_key = values.get("ANTHROPIC_API_KEY", "").strip()
        key_file = values.get("ANTHROPIC_KEY_FILE", "").strip()
        if key_file and not self.anthropic_key:
            try:
                self.anthropic_key = Path(key_file).expanduser().read_text(encoding="utf-8").strip()
            except (OSError, UnicodeError, RuntimeError):
                # An unavailable optional key must not block other providers.
                self.anthropic_key = ""
        if any(c.isspace() for c in self.anthropic_key):
            self.anthropic_key = ""
        self.openai_key = (
            values.get("OPENAI_INTERVIEW_API_KEY") or values.get("OPENAI_API_KEY") or ""
        ).strip()
        expected = values.get("OPENAI_INTERVIEW_KEY_SUFFIX", "").strip()
        if expected and not re.fullmatch(r"[a-zA-Z0-9_-]{4}", expected):
            raise ValueError("OPENAI_INTERVIEW_KEY_SUFFIX must be the final four characters only.")
        self.key_mismatch = bool(
            expected and self.openai_key and not self.openai_key.endswith(expected)
        )
        if self.key_mismatch:
            self.openai_key = ""
        self.has_google = any(
            values.get(k, "").strip()
            for k in ("GEMINI_API_KEY", "GOOGLE_API_KEY", "GEMINI_API_KEY_RESOURCE")
        )
        self.provider = args.provider or (
            "gemini"
            if (args.model or "").removeprefix("models/").startswith("gemini")
            or args.protocol in ("bidi", "interactions")
            else "openai"
        )
        self.live = {
            "openai": values.get("OPENAI_LIVE_MODEL") or DEFAULT_LIVE_MODEL,
            "gemini": values.get("GEMINI_LIVE_MODEL") or GEMINI_LIVE,
            "local": "local",
        }
        if args.model:
            self.live[self.provider] = args.model
        elif args.protocol == "bidi":
            self.live["gemini"] = "gemini-4-live"
        for provider, prefix in (("gemini", "gemini-"), ("openai", "gpt-live-")):
            if not self.live[provider].removeprefix("models/").startswith(prefix):
                raise ValueError(f"Choose a {prefix} model for {provider}.")
        if args.protocol != "auto" and self.provider != "gemini":
            raise ValueError("--protocol only applies to Gemini.")
        if args.protocol == "bidi" and select_protocol(self.live["gemini"]) == "interactions":
            raise ValueError("Gemini Duplex needs Live Interactions. Omit --protocol bidi.")
        self.protocol = args.protocol
        self.voice = args.voice
        self.text_provider = args.text_provider
        self.text = {
            name: values.get(f"{name.upper()}_TEXT_MODEL") or default
            for name, default in TEXT_DEFAULTS.items()
        }
        self.text["local"] = "local"
        if args.text_model:
            self.text[args.text_provider or self.provider] = args.text_model

    def public(self):
        return {
            "live": self.live,
            "text": self.text,
            "provider": self.provider,
            "text_provider": self.text_provider or self.provider,
            "key_mismatch": self.key_mismatch,
            "available": {
                "anthropic": bool(self.anthropic_key),
                "gemini": self.has_google,
                "openai": bool(self.openai_key),
                "local": True,
            },
        }

    async def key(self, provider: str) -> str:
        if provider == "local":
            return ""
        if provider == "anthropic":
            if not self.anthropic_key:
                raise ValueError("Check ANTHROPIC_API_KEY or ANTHROPIC_KEY_FILE and restart.")
            return self.anthropic_key
        if provider == "openai":
            if self.key_mismatch:
                raise ValueError(
                    "OpenAI key does not match OPENAI_INTERVIEW_KEY_SUFFIX. Check OPENAI_INTERVIEW_API_KEY."
                )
            if not self.openai_key:
                raise ValueError("Set OPENAI_API_KEY and restart, or select a configured provider.")
            return self.openai_key
        if provider == "gemini":
            try:
                from google import genai  # noqa: F401
            except ImportError as exc:
                raise ValueError("Install scripts/requirements.txt to use Gemini.") from exc
            try:
                return await asyncio.to_thread(resolve_gemini_api_key, self.env_file)
            except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
                raise ValueError("Check GEMINI_API_KEY or your managed key and restart.") from exc
        raise ValueError("Unknown provider.")
