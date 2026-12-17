#!/usr/bin/env python3
"""Local Gemini Live interviewer server for interactive product-feedback sessions.

Defaults to `gemini-live-duplex-1` over the Live Interactions API for true
full-duplex parallel audio/video/speech and overlapping dialogue, and also
supports classic `BidiGenerateContent` Live models (such as `gemini-4-live`)
via `--model`.

Serves a single-file Chromium UI over HTTP and bridges mic audio (16 kHz PCM),
screen frames (1 FPS JPEG + on-demand full-res PNG stills), product context
tools, and structured feedback note recording over WebSockets on 127.0.0.1.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import datetime as dt
import json
import logging
import os
import subprocess
import sys
import uuid
import webbrowser
from dataclasses import asdict
from pathlib import Path
from typing import Any, Optional

# Ensure sibling modules in scripts/ are importable when run as `python scripts/live_session.py`
SCRIPT_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPT_DIR.parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from live_context import ContextConfig, ProductContextIndex
from live_store import LiveSessionStore

DEFAULT_LIVE_MODEL = os.environ.get("GEMINI_LIVE_MODEL", "gemini-live-duplex-1")
DEFAULT_PROMPT_FILE = REPO_ROOT / "prompts" / "08-live-interviewer.md"
UI_HTML_FILE = SCRIPT_DIR / "live_ui.html"
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8765
MAX_WS_MESSAGE_BYTES = 16 * 1024 * 1024  # 16 MB for full-res 4K PNG stills

INTERACTIONS_MODELS = frozenset({"gemini-live-duplex-1", "gemini-live-1"})

logger = logging.getLogger("live_session")


def select_protocol(model: str, explicit_protocol: str = "auto") -> str:
    """Choose 'interactions' (Live Interactions API) or 'bidi' (BidiGenerateContent)."""
    choice = (explicit_protocol or "auto").strip().lower()
    if choice in ("interactions", "bidi"):
        return choice
    norm = (model or "").strip().lower().removeprefix("models/")
    if norm in INTERACTIONS_MODELS or "duplex" in norm or norm.startswith("gemini-live-"):
        return "interactions"
    return "bidi"


def supports_discrete_text_input(model: str, protocol: str) -> bool:
    """gemini-live-duplex-1 only accepts continuous audio/video streams, not discrete text."""
    norm = (model or "").strip().lower().removeprefix("models/")
    if protocol == "interactions" and "duplex" in norm:
        return False
    return True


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
    env_file: Optional[Path] = None,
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
        os.environ.get("GEMINI_API_KEY_RESOURCE")
        or file_env.get("GEMINI_API_KEY_RESOURCE")
        or ""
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


def redact_secret(text: str, secret: Optional[str]) -> str:
    if not secret:
        return text
    return text.replace(secret, "[REDACTED]")


def build_context_config(args: argparse.Namespace) -> ContextConfig:
    if args.context_manifest:
        cfg = ContextConfig.from_manifest(Path(args.context_manifest))
    else:
        cfg = ContextConfig()

    if args.product:
        cfg.product = args.product.strip()
    if args.session_notes:
        extra = args.session_notes.strip()
        cfg.session_notes = f"{cfg.session_notes}\n\n{extra}".strip() if cfg.session_notes else extra

    for p in args.baseline or []:
        cfg.baseline_paths.append(Path(p).expanduser().resolve())
    for p in args.foundations or []:
        cfg.foundation_paths.append(Path(p).expanduser().resolve())
    for p in args.milestones or []:
        cfg.milestone_paths.append(Path(p).expanduser().resolve())
    for p in args.tickets or []:
        cfg.ticket_paths.append(Path(p).expanduser().resolve())
    for p in args.docs or []:
        cfg.doc_paths.append(Path(p).expanduser().resolve())
    for p in args.code or []:
        cfg.code_paths.append(Path(p).expanduser().resolve())

    return cfg


def tool_specs() -> list[dict[str, Any]]:
    """Canonical tool definitions shared by Live Interactions and Bidi Live APIs."""
    return [
        {
            "name": "search_context",
            "description": (
                "Search the loaded product baseline, milestones, prior tickets, and docs "
                "for relevant details. Use this whenever a feature, issue, or spec comes up."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Search terms or ticket/feature name."},
                    "scope": {
                        "type": "string",
                        "enum": ["all", "baseline", "foundations", "milestones", "tickets", "docs", "code"],
                        "description": "Optional scope filter (default: all).",
                    },
                    "limit": {
                        "type": "integer",
                        "description": "Max snippets to return (1-10, default 5).",
                    },
                },
                "required": ["query"],
            },
        },
        {
            "name": "get_ticket",
            "description": (
                "Retrieve full details, priority, and prior session notes for an existing "
                "ticket ID (for example FB-033 or an external tracker ID)."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "ticket_id": {"type": "string", "description": "Ticket identifier such as FB-033."}
                },
                "required": ["ticket_id"],
            },
        },
        {
            "name": "get_milestone",
            "description": (
                "Retrieve the contract, scope, and acceptance criteria for a product milestone "
                "or spec by slug or title."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "Milestone slug or partial title."}
                },
                "required": ["name"],
            },
        },
        {
            "name": "list_recent_specs",
            "description": (
                "List active (or archived) specs and milestones ordered by date modified "
                "(newest first), optionally filtered by project subfolder name."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "project": {
                        "type": "string",
                        "description": "Optional spec project subfolder filter (e.g. feedback-review, root).",
                    },
                    "limit": {
                        "type": "integer",
                        "description": "Max specs to return (1-50, default 20).",
                    },
                    "include_archived": {
                        "type": "boolean",
                        "description": "Include archived specs (default false).",
                    },
                },
            },
        },
        {
            "name": "search_code",
            "description": (
                "Search the read-only application source code (routes, components, prompts, "
                "backend handlers, UI labels) to verify what the product currently does or can do."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Code symbol, UI label, route, or string to find."},
                    "path_prefix": {
                        "type": "string",
                        "description": "Optional path filter (e.g. 'src/', 'app/', 'prompts/').",
                    },
                    "limit": {
                        "type": "integer",
                        "description": "Max matching snippets (1-20, default 10).",
                    },
                },
                "required": ["query"],
            },
        },
        {
            "name": "read_context_file",
            "description": "Read a specific line range of an indexed context document.",
            "parameters": {
                "type": "object",
                "properties": {
                    "source": {"type": "string", "description": "Display path from search_context."},
                    "start_line": {"type": "integer", "description": "1-based start line."},
                    "end_line": {"type": "integer", "description": "1-based end line (max 200 lines)."},
                },
                "required": ["source"],
            },
        },
        {
            "name": "log_feedback_note",
            "description": (
                "Record a structured product-feedback observation (V001, V002, ...) and "
                "automatically capture a full-resolution screenshot of the user's current screen. "
                "Call this proactively as soon as a concrete issue, request, or bug is discussed."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "Concise finding title."},
                    "ui_location": {
                        "type": "string",
                        "description": "Exact hierarchy: page/view -> tab -> section -> control/label + state.",
                    },
                    "observed_evidence": {
                        "type": "string",
                        "description": "What is directly visible on screen (mark uncertain text explicitly).",
                    },
                    "spoken_feedback": {
                        "type": "string",
                        "description": "What the user said, reported, or requested.",
                    },
                    "current_behavior": {
                        "type": "string",
                        "description": "Current behavior (distinguish observed vs reported).",
                    },
                    "requested_change": {
                        "type": "string",
                        "description": "Desired behavior/fix (mark interviewer suggestions explicitly).",
                    },
                    "target_placement": {
                        "type": "string",
                        "description": "Existing control to change or proposed new placement.",
                    },
                    "category": {
                        "type": "string",
                        "enum": ["bug", "usability", "feature", "performance", "copy", "other"],
                    },
                    "priority_hint": {
                        "type": "string",
                        "enum": ["P0", "P1", "P2", "Untriaged"],
                    },
                    "related_ticket_id": {
                        "type": "string",
                        "description": "Existing ticket ID if this adds evidence to an earlier issue.",
                    },
                    "milestone_status": {
                        "type": "string",
                        "description": "e.g. 'in current build', 'planned in milestone X', or 'not scoped'.",
                    },
                    "promise_touched": {
                        "type": "string",
                        "description": "Confirmed product baseline promise impacted, if any.",
                    },
                    "open_questions": {
                        "type": "string",
                        "description": "Remaining unknowns or choices to confirm.",
                    },
                },
                "required": ["title", "spoken_feedback"],
            },
        },
        {
            "name": "update_feedback_note",
            "description": (
                "Update an existing logged note (e.g. V001) after follow-up Q&A clarifies "
                "location, priority, desired change, or related ticket."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "note_id": {"type": "string", "description": "Existing note ID like V001."},
                    "title": {"type": "string"},
                    "ui_location": {"type": "string"},
                    "observed_evidence": {"type": "string"},
                    "spoken_feedback": {"type": "string"},
                    "current_behavior": {"type": "string"},
                    "requested_change": {"type": "string"},
                    "target_placement": {"type": "string"},
                    "category": {"type": "string"},
                    "priority_hint": {"type": "string"},
                    "related_ticket_id": {"type": "string"},
                    "milestone_status": {"type": "string"},
                    "promise_touched": {"type": "string"},
                    "open_questions": {"type": "string"},
                    "capture_new_still": {
                        "type": "boolean",
                        "description": "Set true to attach a fresh full-res screenshot.",
                    },
                },
                "required": ["note_id"],
            },
        },
        {
            "name": "record_decision",
            "description": (
                "Record an explicit owner decision settled during the conversation "
                "(e.g. priority override, UX choice, or scope exclusion)."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "topic": {"type": "string"},
                    "decision": {"type": "string"},
                    "rationale": {"type": "string"},
                    "related_note_id": {"type": "string"},
                    "related_ticket_id": {"type": "string"},
                },
                "required": ["topic", "decision"],
            },
        },
        {
            "name": "record_excluded_segment",
            "description": (
                "Mark a time segment as off-product or private (e.g. terminal, email, "
                "or personal window) so downstream analysis excludes it."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "reason": {"type": "string"},
                    "time_range": {"type": "string"},
                },
                "required": ["reason"],
            },
        },
    ]


def build_interactions_tools() -> list[dict[str, Any]]:
    """Build tool list for the Live Interactions API (`gemini-live-duplex-1`)."""
    return [
        {
            "type": "function",
            "name": spec["name"],
            "description": spec["description"],
            "parameters": spec["parameters"],
        }
        for spec in tool_specs()
    ]


def build_bidi_tool_declarations(types_mod: Any) -> list[Any]:
    """Build Gemini Live Tool declarations for classic `BidiGenerateContent` models."""
    non_blocking = types_mod.Behavior.NON_BLOCKING
    declarations = [
        types_mod.FunctionDeclaration(
            name=spec["name"],
            description=spec["description"],
            behavior=non_blocking,
            parameters_json_schema=spec["parameters"],
        )
        for spec in tool_specs()
    ]
    return [types_mod.Tool(function_declarations=declarations)]


class LiveInterviewBridge:
    """Manages one browser WebSocket client and its Gemini Live session."""

    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        protocol: str = "auto",
        voice: Optional[str] = None,
        system_instruction: str,
        context_index: ProductContextIndex,
        store: LiveSessionStore,
    ) -> None:
        self.api_key = api_key
        self.model = model
        self.protocol = select_protocol(model, protocol)
        self.allows_text_input = supports_discrete_text_input(model, self.protocol)
        self.voice = voice
        self.system_instruction = system_instruction
        self.context = context_index
        self.store = store

        self.browser_ws: Any = None
        self.live_session: Any = None  # AsyncSession (bidi) or InteractionWebSocketConnection (interactions)
        self.interaction_id: Optional[str] = None
        self.live_task: Optional[asyncio.Task[Any]] = None
        self.bg_tasks: set[asyncio.Task[Any]] = set()
        self.stop_live_event = asyncio.Event()
        self.paused = False
        self.resumption_handle: Optional[str] = None
        self.latest_jpeg: Optional[bytes] = None
        self._pending_stills: dict[str, asyncio.Future[tuple[bytes, str]]] = {}
        self._transcript_speakers: dict[str, str] = {}

    async def send_json(self, payload: dict[str, Any]) -> None:
        if self.browser_ws is None:
            return
        try:
            await self.browser_ws.send(json.dumps(payload, ensure_ascii=False))
        except Exception:
            pass

    async def send_audio(self, pcm_bytes: bytes) -> None:
        if self.browser_ws is None or not pcm_bytes:
            return
        try:
            await self.browser_ws.send(pcm_bytes)
        except Exception:
            pass

    async def request_full_still(self, label: str) -> Optional[str]:
        """Ask the browser for a full-res PNG; fall back to latest JPEG frame."""
        if self.browser_ws is not None and not self.paused:
            req_id = uuid.uuid4().hex[:10]
            loop = asyncio.get_running_loop()
            fut: asyncio.Future[tuple[bytes, str]] = loop.create_future()
            self._pending_stills[req_id] = fut
            await self.send_json({"type": "capture_still", "request_id": req_id})
            try:
                img_bytes, ext = await asyncio.wait_for(fut, timeout=2.5)
                if img_bytes:
                    return self.store.save_still(img_bytes, label=label, ext=ext)
            except asyncio.TimeoutError:
                pass
            finally:
                self._pending_stills.pop(req_id, None)

        if self.latest_jpeg and not self.paused:
            return self.store.save_still(self.latest_jpeg, label=label, ext="jpg")
        return None

    async def execute_tool(self, name: str, args: dict[str, Any]) -> tuple[dict[str, Any], str]:
        """Execute a Gemini Live tool call locally; returns (response_dict, scheduling)."""
        args = args or {}

        if name == "search_context":
            res = self.context.search_context(
                query=str(args.get("query", "")),
                scope=str(args.get("scope", "all")),
                limit=int(args.get("limit", 5) or 5),
            )
            await self.send_json(
                {
                    "type": "tool_activity",
                    "tool": name,
                    "summary": f"Searched {res.get('scope', 'all')} for {res.get('query', '')!r} ({res.get('count', 0)} hits)",
                }
            )
            return res, "WHEN_IDLE"

        if name == "get_ticket":
            tid = str(args.get("ticket_id", ""))
            res = self.context.get_ticket(tid)
            await self.send_json(
                {
                    "type": "tool_activity",
                    "tool": name,
                    "summary": f"Looked up ticket {tid} ({'found' if res.get('found') else 'not found'})",
                }
            )
            return res, "WHEN_IDLE"

        if name == "get_milestone":
            mname = str(args.get("name", ""))
            res = self.context.get_milestone(mname)
            await self.send_json(
                {
                    "type": "tool_activity",
                    "tool": name,
                    "summary": f"Looked up milestone {mname} ({'found' if res.get('found') else 'not found'})",
                }
            )
            return res, "WHEN_IDLE"

        if name == "list_recent_specs":
            proj = str(args.get("project", ""))
            res = self.context.list_recent_specs(
                project=proj,
                limit=int(args.get("limit", 20) or 20),
                include_archived=bool(args.get("include_archived", False)),
            )
            await self.send_json(
                {
                    "type": "tool_activity",
                    "tool": name,
                    "summary": f"Listed {res.get('count', 0)} recent specs (project={proj or 'all'})",
                }
            )
            return res, "WHEN_IDLE"

        if name == "search_code":
            q = str(args.get("query", ""))
            pref = str(args.get("path_prefix", ""))
            res = self.context.search_code(
                query=q,
                path_prefix=pref,
                limit=int(args.get("limit", 10) or 10),
            )
            await self.send_json(
                {
                    "type": "tool_activity",
                    "tool": name,
                    "summary": f"Searched code for {q!r} ({res.get('count', 0)} matches)",
                }
            )
            return res, "WHEN_IDLE"

        if name == "read_context_file":
            src = str(args.get("source", ""))
            res = self.context.read_context_file(
                source=src,
                start_line=int(args.get("start_line", 1) or 1),
                end_line=int(args.get("end_line", 120) or 120),
            )
            await self.send_json(
                {
                    "type": "tool_activity",
                    "tool": name,
                    "summary": f"Read context file {src}",
                }
            )
            return res, "WHEN_IDLE"

        if name == "log_feedback_note":
            next_id = f"V{len(self.store.note_order) + 1:03d}"
            still_fn = await self.request_full_still(label=next_id)
            note = self.store.log_feedback_note(
                title=str(args.get("title", "Untitled observation")),
                ui_location=str(args.get("ui_location", "")),
                observed_evidence=str(args.get("observed_evidence", "")),
                spoken_feedback=str(args.get("spoken_feedback", "")),
                current_behavior=str(args.get("current_behavior", "")),
                requested_change=str(args.get("requested_change", "")),
                target_placement=str(args.get("target_placement", "")),
                category=str(args.get("category", "")),
                priority_hint=str(args.get("priority_hint", "")),
                related_ticket_id=str(args.get("related_ticket_id", "")),
                milestone_status=str(args.get("milestone_status", "")),
                promise_touched=str(args.get("promise_touched", "")),
                open_questions=str(args.get("open_questions", "")),
                still_filename=still_fn,
            )
            await self.send_json({"type": "note_logged", "note": asdict(note)})
            return {
                "ok": True,
                "note_id": note.note_id,
                "session_time": note.session_time,
                "still_captured": still_fn or "",
            }, "SILENT"

        if name == "update_feedback_note":
            nid = str(args.get("note_id", "")).strip().upper()
            still_fn = None
            if args.get("capture_new_still"):
                still_fn = await self.request_full_still(label=nid or "still")
            note = self.store.update_feedback_note(nid, still_filename=still_fn, **args)
            if note is None:
                return {"ok": False, "error": f"Unknown note_id: {nid}"}, "WHEN_IDLE"
            await self.send_json({"type": "note_updated", "note": asdict(note)})
            return {"ok": True, "note_id": note.note_id, "updated_at": note.updated_at}, "SILENT"

        if name == "record_decision":
            dec = self.store.record_decision(
                topic=str(args.get("topic", "")),
                decision=str(args.get("decision", "")),
                rationale=str(args.get("rationale", "")),
                related_note_id=str(args.get("related_note_id", "")),
                related_ticket_id=str(args.get("related_ticket_id", "")),
            )
            await self.send_json({"type": "decision_recorded", "decision": asdict(dec)})
            return {"ok": True, "decision_id": dec.decision_id}, "SILENT"

        if name == "record_excluded_segment":
            seg = self.store.record_excluded_segment(
                reason=str(args.get("reason", "")),
                time_range=str(args.get("time_range", "")),
            )
            await self.send_json(
                {
                    "type": "tool_activity",
                    "tool": name,
                    "summary": f"Excluded segment at {seg.time_range}: {seg.reason}",
                }
            )
            return {"ok": True, "time_range": seg.time_range}, "SILENT"

        return {"error": f"Unknown tool: {name}"}, "WHEN_IDLE"

    def _spawn_bg(self, coro: Any) -> None:
        task = asyncio.create_task(coro)
        self.bg_tasks.add(task)
        task.add_done_callback(self.bg_tasks.discard)

    async def start_live(self) -> None:
        if self.live_task and not self.live_task.done():
            await self.send_json({"type": "status", "status": "connected", "message": "Already connected."})
            return
        self.stop_live_event.clear()
        if self.protocol == "interactions":
            self.live_task = asyncio.create_task(self._run_interactions_loop())
        else:
            self.live_task = asyncio.create_task(self._run_bidi_loop())

    async def stop_live(self, *, finalize: bool = False) -> None:
        self.stop_live_event.set()
        for task in list(self.bg_tasks):
            task.cancel()
        if self.live_task and not self.live_task.done():
            self.live_task.cancel()
            try:
                await self.live_task
            except (asyncio.CancelledError, Exception):
                pass
        self.live_session = None
        self.live_task = None
        if finalize:
            files = self.store.finish_session()
            await self.send_json({"type": "session_finished", "files": files})
        await self.send_json({"type": "status", "status": "disconnected", "message": "Live session stopped."})

    # ------------------------------------------------------------------
    # Live Interactions backend (`gemini-live-duplex-1` / `gemini-live-1`)
    # ------------------------------------------------------------------

    async def _run_interactions_loop(self) -> None:
        from google import genai
        from google.genai import types

        client = genai.Client(
            api_key=self.api_key,
            http_options=types.HttpOptions(api_version="v1beta"),
        )
        tools = build_interactions_tools()
        attempt = 0

        try:
            while not self.stop_live_event.is_set():
                attempt += 1
                await self.send_json(
                    {
                        "type": "status",
                        "status": "connecting" if attempt == 1 else "reconnecting",
                        "message": f"{'Connecting' if attempt == 1 else 'Reconnecting'} to {self.model} (Full-Duplex Live Interactions)...",
                    }
                )
                try:
                    if not self.interaction_id:
                        create_kwargs: dict[str, Any] = {
                            "model": self.model,
                            "store": False,
                            "system_instruction": self.system_instruction,
                            "response_modalities": ["audio"],
                            "tools": tools,
                        }
                        if self.voice:
                            create_kwargs["generation_config"] = {
                                "speech_config": {"voice": self.voice}
                            }
                        interaction = await client.aio.interactions.create(**create_kwargs)
                        self.interaction_id = interaction.id

                    async with client.aio.interactions.connect(self.interaction_id) as conn:
                        self.live_session = conn
                        await self.send_json(
                            {
                                "type": "status",
                                "status": "connected",
                                "message": (
                                    f"Connected to {self.model} (Full-Duplex). "
                                    "Parallel audio, screen video, and overlapping speech are active."
                                ),
                            }
                        )

                        async for event in conn.receive():
                            await self._handle_interactions_event(conn, event)
                            if self.stop_live_event.is_set():
                                break
                except asyncio.CancelledError:
                    break
                except Exception as exc:
                    safe_err = redact_secret(f"{type(exc).__name__}: {exc}", self.api_key)
                    logger.warning("Live Interactions error: %s", safe_err)
                    self.live_session = None
                    if self.stop_live_event.is_set():
                        break
                    if attempt <= 3:
                        # Create a fresh interaction if the old one closed/errored
                        self.interaction_id = None
                        await self.send_json(
                            {
                                "type": "status",
                                "status": "reconnecting",
                                "message": f"Connection interrupted ({safe_err}); reconnecting...",
                            }
                        )
                        await asyncio.sleep(1.5)
                        continue
                    await self.send_json(
                        {
                            "type": "status",
                            "status": "error",
                            "message": f"Live connection failed: {safe_err}",
                        }
                    )
                    break
                finally:
                    self.live_session = None
        finally:
            try:
                await client.aio.aclose()
            except Exception:
                pass

    async def _handle_interactions_event(self, conn: Any, event: Any) -> None:
        et = getattr(event, "event_type", "") or ""

        if et == "output.audio.append":
            b64 = getattr(event, "data", "") or ""
            if b64:
                try:
                    await self.send_audio(base64.b64decode(b64))
                except Exception:
                    pass
            return

        if et == "output.audio.interrupt" or et == "output.audio.interrupted":
            await self.send_json({"type": "interrupted"})
            return

        if et == "output.transcript.start":
            tid = str(getattr(event, "transcript_id", "") or "")
            source = str(getattr(event, "source", "") or "").lower()
            speaker = "User" if source == "user" else "Interviewer"
            if tid:
                self._transcript_speakers[tid] = speaker
            return

        if et == "output.transcript.delta":
            tid = str(getattr(event, "transcript_id", "") or "")
            text = getattr(event, "text", "") or ""
            ttype = str(getattr(event, "transcription_type", "final") or "final").lower()
            if text and ttype != "interim":
                speaker = self._transcript_speakers.get(tid, "Interviewer")
                turn = self.store.append_transcript(speaker, text)
                if turn:
                    await self.send_json(
                        {
                            "type": "transcript",
                            "speaker": speaker,
                            "transcript_id": tid,
                            "text": text,
                            "session_time": turn.session_time,
                        }
                    )
            return

        if et == "output.transcript.stop":
            tid = str(getattr(event, "transcript_id", "") or "")
            speaker = self._transcript_speakers.pop(tid, None)
            if speaker == "Interviewer":
                await self.send_json({"type": "turn_complete"})
            return

        if et == "function_call":
            call_id = str(getattr(event, "call_id", "") or getattr(event, "id", "") or "")
            name = str(getattr(event, "name", "") or "")
            raw_args = getattr(event, "arguments", None) or {}
            args = dict(raw_args) if isinstance(raw_args, dict) else {}

            async def _run_and_reply() -> None:
                try:
                    result_dict, _ = await self.execute_tool(name, args)
                    await conn.send(
                        {
                            "event_type": "function_result",
                            "call_id": call_id,
                            "name": name,
                            "result": result_dict,
                        }
                    )
                except Exception as exc:
                    safe_err = redact_secret(str(exc), self.api_key)
                    logger.warning("Function call %s failed: %s", name, safe_err)

            # Run asynchronously so full-duplex audio/video never stalls while capturing stills
            self._spawn_bg(_run_and_reply())
            return

        if et == "error":
            err_obj = getattr(event, "error", None)
            msg = getattr(err_obj, "message", None) or repr(event)
            safe_msg = redact_secret(str(msg), self.api_key)
            logger.warning("Live Interactions server error: %s", safe_msg)
            await self.send_json(
                {"type": "tool_activity", "tool": "live_api", "summary": f"Server notice: {safe_msg}"}
            )

    # ------------------------------------------------------------------
    # Classic BidiGenerateContent backend (`gemini-4-live`, `gemini-3.8-live`)
    # ------------------------------------------------------------------

    async def _run_bidi_loop(self) -> None:
        from google import genai
        from google.genai import types

        client = genai.Client(
            api_key=self.api_key,
            http_options=types.HttpOptions(api_version="v1beta"),
        )
        tools = build_bidi_tool_declarations(types)
        attempt = 0

        while not self.stop_live_event.is_set():
            attempt += 1
            status_kind = "connecting" if attempt == 1 else "reconnecting"
            await self.send_json(
                {
                    "type": "status",
                    "status": status_kind,
                    "message": f"{'Connecting' if attempt == 1 else 'Reconnecting'} to {self.model}...",
                }
            )

            speech_cfg = None
            if self.voice:
                speech_cfg = types.SpeechConfig(
                    voice_config=types.VoiceConfig(
                        prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=self.voice)
                    )
                )

            config = types.LiveConnectConfig(
                response_modalities=[types.Modality.AUDIO],
                speech_config=speech_cfg,
                system_instruction=self.system_instruction,
                tools=tools,
                input_audio_transcription=types.AudioTranscriptionConfig(),
                output_audio_transcription=types.AudioTranscriptionConfig(),
                context_window_compression=types.ContextWindowCompressionConfig(
                    sliding_window=types.SlidingWindow(),
                ),
                session_resumption=types.SessionResumptionConfig(
                    handle=self.resumption_handle,
                ),
            )

            try:
                async with client.aio.live.connect(model=self.model, config=config) as session:
                    self.live_session = session
                    await self.send_json(
                        {
                            "type": "status",
                            "status": "connected",
                            "message": f"Connected to {self.model}. Start speaking or share your screen.",
                        }
                    )

                    if attempt == 1 and not self.resumption_handle:
                        await session.send_client_content(
                            turns=types.Content(
                                role="user",
                                parts=[
                                    types.Part(
                                        text=(
                                            "Session connected. Give a brief one-sentence greeting "
                                            "and ask what flow or build we are reviewing today."
                                        )
                                    )
                                ],
                            ),
                            turn_complete=True,
                        )

                    while not self.stop_live_event.is_set():
                        got_any = False
                        async for msg in session.receive():
                            got_any = True
                            await self._handle_bidi_message(session, msg, types)
                            if self.stop_live_event.is_set():
                                break
                        if not got_any:
                            break
            except asyncio.CancelledError:
                break
            except Exception as exc:
                safe_err = redact_secret(f"{type(exc).__name__}: {exc}", self.api_key)
                logger.warning("Gemini Live session error: %s", safe_err)
                self.live_session = None
                if self.stop_live_event.is_set():
                    break
                if self.resumption_handle and attempt <= 5:
                    await self.send_json(
                        {
                            "type": "status",
                            "status": "reconnecting",
                            "message": f"Connection interrupted ({safe_err}); resuming session...",
                        }
                    )
                    await asyncio.sleep(1.5)
                    continue
                await self.send_json(
                    {
                        "type": "status",
                        "status": "error",
                        "message": f"Live connection failed: {safe_err}",
                    }
                )
                break
            finally:
                self.live_session = None

    async def _handle_bidi_message(self, session: Any, msg: Any, types_mod: Any) -> None:
        if msg.session_resumption_update and msg.session_resumption_update.new_handle:
            self.resumption_handle = msg.session_resumption_update.new_handle

        if msg.go_away:
            time_left = getattr(msg.go_away, "time_left", None)
            await self.send_json(
                {
                    "type": "status",
                    "status": "reconnecting",
                    "message": f"Server requested reconnect (time_left={time_left}); handle saved.",
                }
            )

        if msg.tool_call and msg.tool_call.function_calls:
            responses = []
            for call in msg.tool_call.function_calls:
                result_dict, sched_name = await self.execute_tool(
                    call.name or "", dict(call.args or {})
                )
                sched_enum = getattr(types_mod.FunctionResponseScheduling, sched_name, None)
                responses.append(
                    types_mod.FunctionResponse(
                        id=call.id,
                        name=call.name,
                        response=result_dict,
                        scheduling=sched_enum,
                    )
                )
            if responses:
                await session.send_tool_response(function_responses=responses)

        sc = msg.server_content
        if sc:
            if sc.interrupted:
                await self.send_json({"type": "interrupted"})

            if sc.input_transcription and sc.input_transcription.text:
                turn = self.store.append_transcript("User", sc.input_transcription.text)
                if turn:
                    await self.send_json(
                        {
                            "type": "transcript",
                            "speaker": "User",
                            "text": sc.input_transcription.text,
                            "session_time": turn.session_time,
                        }
                    )

            if sc.output_transcription and sc.output_transcription.text:
                turn = self.store.append_transcript("Interviewer", sc.output_transcription.text)
                if turn:
                    await self.send_json(
                        {
                            "type": "transcript",
                            "speaker": "Interviewer",
                            "text": sc.output_transcription.text,
                            "session_time": turn.session_time,
                        }
                    )

            if sc.model_turn and sc.model_turn.parts:
                for part in sc.model_turn.parts:
                    if part.inline_data and part.inline_data.data:
                        mime = (part.inline_data.mime_type or "").lower()
                        if "audio" in mime or mime == "":
                            await self.send_audio(part.inline_data.data)

            if sc.turn_complete:
                await self.send_json({"type": "turn_complete"})

    # ------------------------------------------------------------------
    # Unified forwarding from browser -> active Gemini Live backend
    # ------------------------------------------------------------------

    async def _forward_audio_pcm(self, pcm_bytes: bytes) -> None:
        if self.live_session is None or self.paused or not pcm_bytes:
            return
        try:
            if self.protocol == "interactions":
                await self.live_session.send(
                    {
                        "event_type": "input.audio.append",
                        "data": base64.b64encode(pcm_bytes).decode("ascii"),
                    }
                )
            else:
                from google.genai import types

                await self.live_session.send_realtime_input(
                    audio=types.Blob(data=pcm_bytes, mime_type="audio/pcm;rate=16000")
                )
        except Exception:
            pass

    async def _forward_video_jpeg(self, jpg_bytes: bytes, b64_str: str) -> None:
        if self.live_session is None or self.paused or not jpg_bytes:
            return
        try:
            if self.protocol == "interactions":
                await self.live_session.send(
                    {
                        "event_type": "input.video.append",
                        "data": b64_str,
                    }
                )
            else:
                from google.genai import types

                await self.live_session.send_realtime_input(
                    video=types.Blob(data=jpg_bytes, mime_type="image/jpeg")
                )
        except Exception:
            pass

    async def _forward_audio_stop(self) -> None:
        if self.live_session is None:
            return
        try:
            if self.protocol == "interactions":
                await self.live_session.send({"event_type": "input.audio.stop"})
            else:
                await self.live_session.send_realtime_input(audio_stream_end=True)
        except Exception:
            pass

    async def handle_browser_connection(self, websocket: Any) -> None:
        self.browser_ws = websocket
        await self.send_json(
            {
                "type": "hello",
                "state": self.store.snapshot_state(),
                "protocol": self.protocol,
                "allows_text_input": self.allows_text_input,
                "live_connected": self.live_session is not None,
            }
        )

        try:
            async for message in websocket:
                if isinstance(message, (bytes, bytearray)):
                    await self._forward_audio_pcm(bytes(message))
                    continue

                try:
                    data = json.loads(message)
                except json.JSONDecodeError:
                    continue
                if not isinstance(data, dict):
                    continue
                mtype = data.get("type")

                if mtype == "start_live":
                    await self.start_live()
                elif mtype == "stop_live":
                    await self.stop_live(finalize=bool(data.get("finalize", True)))
                elif mtype == "video_frame":
                    b64 = data.get("data")
                    if isinstance(b64, str) and b64 and not self.paused:
                        try:
                            jpg = base64.b64decode(b64)
                        except Exception:
                            continue
                        self.latest_jpeg = jpg
                        await self._forward_video_jpeg(jpg, b64)
                elif mtype == "still_response":
                    req_id = str(data.get("request_id", ""))
                    fut = self._pending_stills.get(req_id)
                    if fut and not fut.done():
                        b64 = data.get("data") or ""
                        mime = str(data.get("mime_type") or "image/png").lower()
                        ext = "jpg" if "jpeg" in mime or "jpg" in mime else "png"
                        try:
                            raw = base64.b64decode(b64) if b64 else b""
                        except Exception:
                            raw = b""
                        fut.set_result((raw, ext))
                elif mtype == "manual_still":
                    b64 = data.get("data") or ""
                    note_id = str(data.get("note_id") or "").strip().upper()
                    if isinstance(b64, str) and b64:
                        try:
                            raw = base64.b64decode(b64)
                        except Exception:
                            continue
                        target_id = note_id or (self.store.note_order[-1] if self.store.note_order else "")
                        fn = self.store.save_still(raw, label=target_id or "manual", ext="png")
                        if fn and target_id and target_id in self.store.notes:
                            note = self.store.update_feedback_note(target_id, still_filename=fn)
                            if note:
                                await self.send_json({"type": "note_updated", "note": asdict(note)})
                        elif fn:
                            await self.send_json(
                                {
                                    "type": "tool_activity",
                                    "tool": "manual_still",
                                    "summary": f"Saved still frames/{fn}",
                                }
                            )
                elif mtype == "manual_note":
                    title = str(data.get("title") or "").strip()
                    text = str(data.get("text") or "").strip()
                    if title or text:
                        next_id = f"V{len(self.store.note_order) + 1:03d}"
                        still_fn = await self.request_full_still(label=next_id)
                        note = self.store.log_feedback_note(
                            title=title or text[:80],
                            spoken_feedback=text or title,
                            still_filename=still_fn,
                        )
                        await self.send_json({"type": "note_logged", "note": asdict(note)})
                elif mtype == "text_message":
                    text = str(data.get("text") or "").strip()
                    if not text:
                        continue
                    if not self.allows_text_input:
                        # gemini-live-duplex-1 does not accept discrete text; save as a quick note with still
                        next_id = f"V{len(self.store.note_order) + 1:03d}"
                        still_fn = await self.request_full_still(label=next_id)
                        note = self.store.log_feedback_note(
                            title=text[:80],
                            spoken_feedback=text,
                            still_filename=still_fn,
                        )
                        await self.send_json({"type": "note_logged", "note": asdict(note)})
                        await self.send_json(
                            {
                                "type": "tool_activity",
                                "tool": "note",
                                "summary": f"Saved typed note as {note.note_id} (speak aloud for {self.model} full-duplex voice).",
                            }
                        )
                        continue

                    turn = self.store.append_transcript("User", text)
                    if turn:
                        await self.send_json(
                            {
                                "type": "transcript",
                                "speaker": "User",
                                "text": text,
                                "session_time": turn.session_time,
                            }
                        )
                    if self.live_session is not None:
                        if self.protocol == "interactions":
                            await self.live_session.send(
                                {
                                    "event_type": "input",
                                    "content": [{"type": "text", "text": text}],
                                }
                            )
                        else:
                            from google.genai import types

                            await self.live_session.send_client_content(
                                turns=types.Content(role="user", parts=[types.Part(text=text)]),
                                turn_complete=True,
                            )
                elif mtype == "audio_end":
                    await self._forward_audio_stop()
                elif mtype == "pause":
                    self.paused = bool(data.get("paused"))
                    reason = str(data.get("reason") or "").strip()
                    if self.paused:
                        await self._forward_audio_stop()
                        if reason:
                            self.store.record_excluded_segment(reason=reason)
                    await self.send_json(
                        {
                            "type": "tool_activity",
                            "tool": "privacy_pause",
                            "summary": "Capture paused (privacy)" if self.paused else "Capture resumed",
                        }
                    )
        finally:
            if self.browser_ws is websocket:
                self.browser_ws = None


def parse_args(argv: Optional[list[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run a local Gemini Live product-feedback interviewer session."
    )
    parser.add_argument("--product", help="Product name (overrides manifest product).")
    parser.add_argument(
        "--context-manifest",
        help="Path to a local JSON manifest defining baseline, milestones, tickets, and docs.",
    )
    parser.add_argument("--baseline", action="append", help="Product baseline/promise file or dir (repeatable).")
    parser.add_argument("--foundations", action="append", help="Product foundation / charter / design-principles file or dir (repeatable).")
    parser.add_argument("--milestones", action="append", help="Agent-playbook specs / milestones file or dir (repeatable).")
    parser.add_argument("--tickets", action="append", help="Prior feedback reports/triage/tickets file or dir (repeatable).")
    parser.add_argument("--docs", action="append", help="Additional read-only docs dir (repeatable).")
    parser.add_argument("--code", action="append", help="Read-only source code dir/files for code verification (repeatable).")
    parser.add_argument("--session-notes", help="Short context note for today's build/focus.")
    parser.add_argument(
        "--model",
        default=DEFAULT_LIVE_MODEL,
        help=f"Gemini Live model ID (default: {DEFAULT_LIVE_MODEL}).",
    )
    parser.add_argument(
        "--protocol",
        choices=["auto", "interactions", "bidi"],
        default="auto",
        help="Live API transport protocol (default: auto; uses 'interactions' for gemini-live-duplex-1 / gemini-live-1).",
    )
    parser.add_argument(
        "--voice",
        default="",
        help="Optional prebuilt voice name (e.g. Kore, Puck, Aoede, Charon).",
    )
    parser.add_argument(
        "--prompt-file",
        default=str(DEFAULT_PROMPT_FILE),
        help="Interviewer system prompt Markdown file.",
    )
    parser.add_argument(
        "--output-dir",
        help="Directory for live-observations.md, live-transcript.md, and frames/.",
    )
    parser.add_argument(
        "--allow-existing",
        action="store_true",
        help="Allow writing into an output directory that already has session artifacts.",
    )
    parser.add_argument("--env-file", help="Optional .env.local file (never printed).")
    parser.add_argument("--host", default=DEFAULT_HOST, help=f"Bind host (default: {DEFAULT_HOST}).")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"Bind port (default: {DEFAULT_PORT}).")
    parser.add_argument("--open", action="store_true", help="Open the local UI URL in the default browser.")
    parser.add_argument(
        "--check-context",
        action="store_true",
        help="Load and summarize product context, then exit without connecting to Gemini.",
    )
    return parser.parse_args(argv)


async def run_server(args: argparse.Namespace) -> None:
    from websockets.asyncio.server import serve
    from websockets.datastructures import Headers
    from websockets.http11 import Response

    context_cfg = build_context_config(args)
    context_index = ProductContextIndex(context_cfg)
    stats = context_index.summary_stats()

    prompt_path = Path(args.prompt_file).expanduser().resolve()
    if not prompt_path.is_file():
        raise FileNotFoundError(f"Prompt file not found: {prompt_path}")
    base_prompt = prompt_path.read_text(encoding="utf-8").strip()
    startup_brief = context_index.build_startup_brief()
    system_instruction = f"{base_prompt}\n\n---\n\n{startup_brief}"

    protocol = select_protocol(args.model, args.protocol)

    if args.check_context:
        print(json.dumps({**stats, "model": args.model, "protocol": protocol}, indent=2))
        print(f"System instruction chars: {len(system_instruction)} (~{len(system_instruction) // 4} tokens)")
        return

    env_path = Path(args.env_file).expanduser().resolve() if args.env_file else None
    api_key = resolve_gemini_api_key(env_path)

    if args.output_dir:
        out_dir = Path(args.output_dir)
    else:
        stamp = dt.datetime.now().strftime("%Y-%m-%d_%H%M%S")
        out_dir = REPO_ROOT / "sessions" / f"live-{stamp}"

    store = LiveSessionStore(
        out_dir,
        product=context_cfg.product,
        model=args.model,
        context_stats=stats,
        allow_existing=args.allow_existing,
    )

    bridge = LiveInterviewBridge(
        api_key=api_key,
        model=args.model,
        protocol=protocol,
        voice=(args.voice or "").strip() or None,
        system_instruction=system_instruction,
        context_index=context_index,
        store=store,
    )

    ui_html_bytes = UI_HTML_FILE.read_bytes()

    async def process_request(connection: Any, request: Any) -> Optional[Response]:
        path = (request.path or "/").split("?", 1)[0]
        if path == "/ws":
            return None  # Proceed with WebSocket upgrade

        if path == "/" or path == "/index.html":
            return Response(
                200,
                "OK",
                Headers(
                    [
                        ("Content-Type", "text/html; charset=utf-8"),
                        ("Cache-Control", "no-store"),
                    ]
                ),
                ui_html_bytes,
            )

        if path == "/api/info":
            body = json.dumps(
                {**store.snapshot_state(), "protocol": protocol},
                ensure_ascii=False,
            ).encode("utf-8")
            return Response(
                200,
                "OK",
                Headers(
                    [
                        ("Content-Type", "application/json; charset=utf-8"),
                        ("Cache-Control", "no-store"),
                    ]
                ),
                body,
            )

        if path.startswith("/frames/"):
            filename = path[len("/frames/") :]
            fpath = store.resolve_frame_path(filename)
            if fpath is not None:
                ctype = "image/jpeg" if fpath.suffix.lower() in (".jpg", ".jpeg") else "image/png"
                return Response(
                    200,
                    "OK",
                    Headers([("Content-Type", ctype), ("Cache-Control", "no-store")]),
                    fpath.read_bytes(),
                )
            return Response(404, "Not Found", Headers([("Content-Type", "text/plain")]), b"Frame not found")

        return Response(404, "Not Found", Headers([("Content-Type", "text/plain")]), b"Not Found")

    url = f"http://{args.host}:{args.port}/"
    print(f"Live interviewer ready for product: {context_cfg.product}")
    print(f"  Model:    {args.model} (protocol={protocol})")
    print(
        f"  Context:  {stats['documents_total']} docs "
        f"({stats.get('active_specs', 0)} active specs across {len(stats.get('spec_projects', []))} projects, "
        f"{stats['tickets_indexed']} tickets, {stats.get('code_files_indexed', 0)} code files; "
        f"~{len(system_instruction) // 4} startup tokens)"
    )
    print(f"  Output:   {store.output_dir}")
    print(f"  Open UI:  {url}")
    print("Press Ctrl+C to stop and finalize session files.")

    if args.open:
        try:
            webbrowser.open(url)
        except Exception:
            pass

    stop_server = asyncio.Event()

    async with serve(
        bridge.handle_browser_connection,
        args.host,
        args.port,
        process_request=process_request,
        max_size=MAX_WS_MESSAGE_BYTES,
    ):
        try:
            await stop_server.wait()
        except (KeyboardInterrupt, asyncio.CancelledError):
            pass
        finally:
            await bridge.stop_live(finalize=True)
            print(f"\nSession saved to {store.observations_path}")


def main(argv: Optional[list[str]] = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    args = parse_args(argv)
    try:
        asyncio.run(run_server(args))
    except KeyboardInterrupt:
        return 0
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
