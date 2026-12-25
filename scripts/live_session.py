#!/usr/bin/env python3
"""Local product-feedback interviewer. Preparation is offline until explicitly requested."""

from __future__ import annotations

import argparse
import asyncio
import copy
import errno
import json
import logging
import os
import signal
import sys
import webbrowser
from pathlib import Path

from live.config import (
    DEFAULT_LIVE_MODEL,
    ROOT,
    TEXT_DEFAULTS,
    Settings,
    load_env_file,
    redact_secret,
    resolve_gemini_api_key,
    select_protocol,
    supports_discrete_text_input,
)
from live.gemini import build_interactions_tools
from live.policy import FREQUENCIES, MODES
from live.profiles import LEVELS, Profiles, digest, tokens
from live.session import LiveInterviewBridge
from live.workers import ProviderError, TextModel
from live_context import SCOPE_FIELDS, ContextConfig, ProductContextIndex

__all__ = [
    "LiveInterviewBridge",
    "DEFAULT_LIVE_MODEL",
    "build_interactions_tools",
    "load_env_file",
    "redact_secret",
    "resolve_gemini_api_key",
    "select_protocol",
    "supports_discrete_text_input",
]

UI = ROOT / "scripts/live/ui"
DEFAULT_PROMPT_FILE = ROOT / "prompts/08-live-interviewer.md"


def build_context_config(args: argparse.Namespace, manifest: Path | None = None) -> ContextConfig:
    if manifest:
        cfg = ContextConfig.from_manifest(manifest)
    else:
        cfg = ContextConfig()

    if args.product:
        cfg.product = args.product.strip()
    if args.session_notes:
        extra = args.session_notes.strip()
        cfg.session_notes = (
            f"{cfg.session_notes}\n\n{extra}".strip() if cfg.session_notes else extra
        )

    for scope, attr in SCOPE_FIELDS.items():
        getattr(cfg, attr).extend(
            Path(p).expanduser().resolve() for p in getattr(args, scope) or []
        )
    return cfg


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--context-manifest",
        action="append",
        metavar="FILE",
        type=Path,
        help="Private JSON configuration. Repeat for a product picker.",
    )
    parser.add_argument("--product", help="Product name override for a single manifest.")
    for scope in SCOPE_FIELDS:
        parser.add_argument(
            f"--{scope}",
            action="append",
            metavar="PATH",
            help=f"Read-only {scope} source (repeatable).",
        )
    parser.add_argument("--session-notes", help="Additional notes for the review.")
    parser.add_argument(
        "--profile", default="general", help="Name of the reusable session profile."
    )
    parser.add_argument("--objective", help="What do you want to explore?")
    parser.add_argument("--build", help="Version or environment to review.")
    providers = ["openai", "gemini", "local"]
    parser.add_argument(
        "--provider", choices=providers, help="Defaults to OpenAI. Local is a typed walkthrough."
    )
    parser.add_argument(
        "--model", help="Live model override. Gemini names select Gemini automatically."
    )
    parser.add_argument(
        "--text-provider",
        choices=list(TEXT_DEFAULTS),
        help="Observation and research provider. Defaults to the live provider.",
    )
    parser.add_argument("--text-model", help="Override the chosen text model.")
    parser.add_argument("--protocol", choices=["auto", "interactions", "bidi"], default="auto")
    parser.add_argument("--voice", help="Optional voice for the selected provider.")
    parser.add_argument("--mode", choices=MODES, default="feedback")
    parser.add_argument("--frequency", choices=FREQUENCIES, default="quiet")
    parser.add_argument("--prompt-file", type=Path, default=DEFAULT_PROMPT_FILE)
    parser.add_argument("--output-dir", type=Path, help="New directory for a single session.")
    parser.add_argument("--allow-existing", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument(
        "--env-file", help="Private .env file. Environment variables take precedence."
    )
    parser.add_argument("--host", choices=["127.0.0.1", "localhost"], default="127.0.0.1")
    parser.add_argument(
        "--port", type=int, help="Local port. Tries 8765 by default, then a free port."
    )
    parser.add_argument("--open", action="store_true", help="Open the browser automatically.")
    group = parser.add_mutually_exclusive_group()
    parser.add_argument(
        "--connector", type=Path, help="Trusted local Python adapter for this manifest."
    )
    parser.add_argument(
        "--include-legacy",
        action="store_true",
        help="Include this product's older sessions in a dedicated manifest folder.",
    )
    parser.add_argument("--target", help="Initial record ID or URL for the selected environment.")
    parser.add_argument("--session", default="latest", help="Session to control with --stop.")
    parser.add_argument("--question", help="A specific question for --research-only.")
    group.add_argument(
        "--sessions", action="store_true", help="List session history for this product."
    )
    group.add_argument("--status", metavar="ID", help="Inspect a session or latest.")
    group.add_argument("--activity", metavar="ID", help="Print the private action journal.")
    group.add_argument(
        "--resume", metavar="ID", help="Review and continue a saved interview in the UI."
    )
    group.add_argument("--follow-up", metavar="ID", help="Prepare a new, linked interview.")
    group.add_argument(
        "--research-only", metavar="ID", help="Continue outstanding research without live media."
    )
    group.add_argument(
        "--report", metavar="ID", help="Write the next report version from saved evidence."
    )
    group.add_argument(
        "--stop", choices=["now", "graceful", "background"], help="End the selected session."
    )
    group.add_argument(
        "--check-context",
        action="store_true",
        help="Show local statistics with no writes, keys or provider calls.",
    )
    group.add_argument(
        "--prepare",
        action="store_true",
        help="Inspect both briefs as JSON without starting a live session.",
    )
    parser.add_argument(
        "--refine",
        choices=["product", "session", "both"],
        help="Explicitly use the text model for the selected draft.",
    )
    parser.add_argument(
        "--save-briefs",
        action="store_true",
        help="Save drafts and nonconflicting refreshes during --prepare.",
    )
    parser.add_argument(
        "--product-brief-file",
        type=Path,
        help="Use manually reviewed product Markdown during --prepare.",
    )
    parser.add_argument(
        "--session-brief-file",
        type=Path,
        help="Use manually reviewed session Markdown during --prepare.",
    )
    args = parser.parse_args(argv)
    if not args.prepare and (
        args.refine or args.save_briefs or args.product_brief_file or args.session_brief_file
    ):
        parser.error("Use --prepare for brief generation and editing.")
    if not args.context_manifest and os.getenv("LIVE_CONTEXT_MANIFEST"):
        args.context_manifest = [Path(os.environ["LIVE_CONTEXT_MANIFEST"])]
    if args.question and not args.research_only:
        parser.error("--question needs --research-only.")
    if args.include_legacy and len(args.context_manifest or []) != 1:
        parser.error("--include-legacy requires a dedicated private manifest.")
    if len(args.context_manifest or []) > 1 and (
        args.product
        or args.connector
        or args.sessions
        or args.status
        or args.resume
        or args.follow_up
        or args.activity
        or args.stop
        or args.report
        or args.research_only
        or args.target
        or args.prepare
        or args.check_context
        or any(getattr(args, scope) for scope in SCOPE_FIELDS)
    ):
        parser.error(
            "Use one manifest for CLI preparation, product overrides or additional source paths."
        )
    if args.provider == "local" and (
        args.model or args.text_provider not in (None, "local") or args.text_model
    ):
        parser.error("The local walkthrough processes everything on this device.")
    return args


class Workspace:
    """Only registered manifests can be selected in the browser."""

    def __init__(self, args, manifest=None):
        self.args = args
        self.manifest = manifest.expanduser().resolve() if manifest else None
        self.config = build_context_config(args, self.manifest)
        self.original = copy.deepcopy(self.config)
        # A manifest is a stable workspace even when its contents change. Without
        # one, bind edits to the exact set of declared roots, including their roles.
        # Never import old name-only profiles into an unrelated product.
        if self.manifest:
            owner = str(self.manifest)
        else:
            owner = {
                scope: sorted({str(path) for path in getattr(self.config, attr)})
                for scope, attr in SCOPE_FIELDS.items()
                if getattr(self.config, attr)
            } or {"directory": str(Path.cwd().resolve())}
        identity = digest([owner, self.config.product])[:14]
        base = self.manifest.parent if self.manifest else ROOT
        if base == ROOT or ROOT in base.parents:
            base = Path.home() / ".local/share/product-feedback-workflow"
        self.directory = base / "context" / identity
        self.output_root = base / "sessions"
        self.config.excluded.extend([self.directory.parent, self.output_root])
        if args.output_dir:
            self.config.excluded.append(args.output_dir.expanduser().resolve())
        from live.connectors import register

        self.connectors = (
            register(self) if args.connector and not (args.check_context or args.prepare) else {}
        )

    def inspect(self, profile=None, objective=None, build=None):
        # Refresh the contents of approved roots. A changed manifest must be reviewed on restart.
        if self.manifest and build_context_config(self.args, self.manifest) != self.original:
            raise ValueError("The manifest changed. Restart to load its new source selection.")
        return Profiles(
            ProductContextIndex(self.config, preparation=not self.args.check_context),
            self.directory,
            profile or self.args.profile,
            objective,
            build,
        )


async def prepare_cli(args, workspace):
    profile = workspace.inspect(args.profile, args.objective, args.build)
    if args.check_context:
        model = args.model or {"gemini": "gemini-live-duplex-1", "local": "local"}.get(
            args.provider, DEFAULT_LIVE_MODEL
        )
        reports = profile.preview()
        text = "\n\n".join(
            [args.prompt_file.expanduser().read_text(encoding="utf-8")]
            + [b.saved or b.generated for b in profile.briefs.values()]
        )
        print(
            json.dumps(
                {
                    **reports["stats"],
                    "model": model,
                    "protocol": select_protocol(model, args.protocol),
                    "warnings": reports["warnings"],
                    "estimated_startup_tokens": tokens(text),
                    "briefs": {
                        k: {"tokens": b["tokens"], "state": b["state"]}
                        for k, b in reports["briefs"].items()
                    },
                },
                indent=2,
            )
        )
        return
    worker = None
    if args.refine:
        settings = Settings(args)
        provider = args.text_provider or settings.provider
        worker = TextModel(provider, settings.text[provider], await settings.key(provider))
    texts = {}
    for level in LEVELS:
        if worker and args.refine in (level, "both"):
            await profile.refine(level, worker, texts.get("product", ""))
        path = getattr(args, f"{level}_brief_file")
        preview = profile.briefs[level].preview()
        if path:
            texts[level] = path.expanduser().read_text(encoding="utf-8").strip()
        elif args.save_briefs and preview["conflicts"]:
            raise ValueError(
                f"Review changes first, then supply --{level}-brief-file with the resolved text."
            )
        else:
            texts[level] = preview["proposal"]
    result = profile.preview()
    result.update(directory=str(profile.directory), effective=texts, saved=False)
    if args.save_briefs:
        profile.commit(workspace.inspect(profile.name, **profile.inputs), texts, list(LEVELS))
        result["saved"] = True
    print(json.dumps(result, indent=2, ensure_ascii=False))


async def run_server(args):
    spaces = [Workspace(args, path) for path in (args.context_manifest or [None])]
    if args.prepare or args.check_context:
        await prepare_cli(args, spaces[0])
        return
    from live.library_actions import archived_command

    if await archived_command(args, spaces[0]):
        return
    if args.resume or args.follow_up:
        from live.history import Library

        Library(spaces[0]).get(args.resume or args.follow_up)
    from live.server import LocalApp
    from websockets.asyncio.server import serve

    settings = Settings(args)
    app = LocalApp(args, settings, spaces, UI)

    async def listen(port):
        return await serve(
            app.handle,
            "127.0.0.1",
            port,
            process_request=app.http,
            max_size=32 * 1024 * 1024,
            compression=None,
            close_timeout=2,
        )

    try:
        server = await listen(8765 if args.port is None else args.port)
    except OSError as exc:
        if args.port is not None or exc.errno != errno.EADDRINUSE:
            raise
        server = await listen(0)
    async with server:
        app.port = server.sockets[0].getsockname()[1]
        url = f"http://{args.host}:{app.port}/"
        print(
            f"Live interviewer ready at {url}\nCtrl+C ends the server and saves the open interview.",
            flush=True,
        )
        if args.open:
            await asyncio.to_thread(webbrowser.open, url)
        shutdown = asyncio.Event()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGHUP, signal.SIGTERM, signal.SIGINT):
            loop.add_signal_handler(sig, shutdown.set)
        try:
            await shutdown.wait()
        finally:
            await app.shutdown()


def main(argv=None):
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    args = parse_args(argv)
    if not args.env_file and not args.check_context:
        private = Path(
            os.environ.get("PRODUCT_FEEDBACK_ENV_FILE") or ROOT / ".env.local"
        ).expanduser()
        if private.is_file():
            args.env_file = private
    try:
        asyncio.run(run_server(args))
    except KeyboardInterrupt:
        return 0
    except (OSError, ValueError, ProviderError, ImportError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
