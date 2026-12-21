"""Loopback-only UI and message routing. Session ownership stays with one browser."""

from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import replace
from datetime import datetime
from pathlib import Path

from live_context import SCOPE_FIELDS, ProductContextIndex
from live_store import LiveSessionStore
from websockets.datastructures import Headers
from websockets.exceptions import ConnectionClosed
from websockets.http11 import Response

from .gemini import GeminiLive
from .policy import Policy
from .session import LiveInterviewBridge
from .workers import ProviderError, TextModel

logger = logging.getLogger(__name__)
STATIC = {
    "/mark.svg": ("mark.svg", "image/svg+xml"),
    "/": ("index.html", "text/html"),
    "/style.css": ("style.css", "text/css"),
    **{
        f"/{f}.js": (f"{f}.js", "text/javascript")
        for f in ("app", "media", "audio", "ui", "setup", "activity", "channel")
    },
}
CSP = (
    "default-src 'self'; connect-src 'self'; frame-ancestors 'none'; "
    "base-uri 'none'; form-action 'none'; object-src 'none'; media-src 'self' blob:"
)


def response(status: int, data: bytes = b"", mime="text/plain"):
    return Response(
        status,
        {200: "OK", 403: "Forbidden", 404: "Not Found"}[status],
        Headers(
            [
                ("Content-Type", mime),
                ("Cache-Control", "no-store"),
                ("Content-Security-Policy", CSP),
                ("X-Content-Type-Options", "nosniff"),
                ("Referrer-Policy", "no-referrer"),
                ("Cross-Origin-Resource-Policy", "same-origin"),
            ]
        ),
        data,
    )


class LocalApp:
    def __init__(self, args, settings, spaces, ui: Path):
        self.args = args
        self.settings = settings
        self.spaces = spaces
        self.ui = ui
        self.port = args.port
        self.client = None
        self.session = None
        self.profile = None
        self.workspace = None
        self.finalizing = None

    async def http(self, connection, request):
        host = request.headers.get("Host")
        if host not in (f"127.0.0.1:{self.port}", f"localhost:{self.port}"):
            return response(403)
        if request.path == "/ws":
            if request.headers.get("Origin") != f"http://{host}":
                return response(403)
            return None
        if request.path in STATIC:
            name, mime = STATIC[request.path]
            return response(200, (self.ui / name).read_bytes(), mime + "; charset=utf-8")
        if request.path.startswith("/frames/") and self.session and not self.session.paused:
            path = self.session.store.resolve_frame_path(request.path.removeprefix("/frames/"))
            if path and path.suffix in (".png", ".jpg"):
                return response(
                    200, path.read_bytes(), "image/png" if path.suffix == ".png" else "image/jpeg"
                )
        return response(404)

    async def handle(self, ws):
        if self.client is not None:
            await ws.close(4001, "Another tab is using the interviewer.")
            return
        self.client = ws
        self.profile = None
        self.session = None
        self.finalizing = None
        try:
            await ws.send(
                json.dumps(
                    {
                        "type": "hello",
                        "products": [w.config.product for w in self.spaces],
                        "profile": self.args.profile,
                        "objective": self.args.objective,
                        "build": self.args.build,
                        "mode": self.args.mode,
                        "frequency": self.args.frequency,
                        **self.settings.public(),
                    }
                )
            )
            async for raw in ws:
                if isinstance(raw, bytes):
                    if (
                        self.session
                        and isinstance(self.session.provider, GeminiLive)
                        and self.session.status == "connected"
                        and not self.session.paused
                        and len(raw) <= 32768
                    ):
                        await self.session.provider.media(raw)
                    continue
                request = None
                try:
                    data = json.loads(raw)
                    if not isinstance(data, dict):
                        raise ValueError("Invalid browser request.")
                    request = data.get("request")
                    result = await self.route(data)
                    if request:
                        await ws.send(
                            json.dumps({"type": "reply", "request": request, "result": result})
                        )
                except (ValueError, FileExistsError, ProviderError) as exc:
                    await ws.send(
                        json.dumps({"type": "error", "message": str(exc), "request": request})
                    )
                except ConnectionClosed:
                    break
                except Exception as exc:
                    logger.warning("Client action failed (%s)", type(exc).__name__)
                    await ws.send(
                        json.dumps(
                            {
                                "type": "error",
                                "request": request,
                                "message": "Action failed. Check the selection and file permissions.",
                            }
                        )
                    )
        except ConnectionClosed:
            pass
        finally:
            try:
                await self.close()
            finally:
                self.client = None

    async def close(self):
        if self.session and not self.finalizing:
            self.finalizing = asyncio.create_task(self.session.finish())
        if self.finalizing:
            await asyncio.shield(self.finalizing)

    async def route(self, data):
        kind = data["type"]
        if self.session and self.session.status != "finished":
            if kind == "finish":
                await self.close()
                return
            if kind in {"preview", "refine", "start", "save"}:
                raise ValueError("End your current interview first.")
            await self.session.handle(data)
            return
        if kind == "preview":
            number = data.get("product", 0)
            if not isinstance(number, int) or not 0 <= number < len(self.spaces):
                raise ValueError("Choose a registered product.")
            workspace = self.spaces[number]
            profile = await asyncio.to_thread(
                workspace.inspect,
                data.get("profile"),
                data.get("objective"),
                data.get("build"),
            )
            self.workspace, self.profile = workspace, profile
            return profile.preview()
        if not self.profile:
            raise ValueError("Load a context profile first.")
        if kind == "prior":
            return self.profile.briefs[data["level"]].prior(data["revision"])
        if kind == "refine":
            provider = data["text_provider"]
            model = TextModel(
                provider, self.settings.text[provider], await self.settings.key(provider)
            )
            await self.profile.refine(data["level"], model, data.get("product_text", ""))
            return self.profile.briefs[data["level"]].preview()
        if kind not in ("start", "save"):
            return
        profile = self.profile
        current = await asyncio.to_thread(self.workspace.inspect, profile.name, **profile.inputs)
        texts, include = data["texts"], data["include"]
        if kind == "save":
            profile.commit(current, texts, include)
            self.profile = await asyncio.to_thread(
                self.workspace.inspect, profile.name, **profile.inputs
            )
            return self.profile.preview()
        await self.start(data, current)

    async def start(self, data, current):
        settings = self.settings
        chosen, text = data["provider"], data["text_provider"]
        if (
            chosen not in settings.live
            or text not in settings.text
            or (chosen == "local" and text != "local")
        ):
            raise ValueError("Choose a supported provider combination.")
        scopes = data.get("scopes", [])
        if not isinstance(scopes, list) or not set(scopes).issubset(SCOPE_FIELDS):
            raise ValueError("Invalid research selection.")
        policy = Policy(data["mode"], data["frequency"])
        api_key = await settings.key(chosen)
        model = settings.live[chosen]
        worker = None
        if text != "local":
            worker = TextModel(
                text, settings.text[text], api_key if chosen == text else await settings.key(text)
            )
        prompt = self.args.prompt_file.expanduser().read_text(encoding="utf-8").strip()
        cfg = replace(
            current.index.config,
            **{field: [] for scope, field in SCOPE_FIELDS.items() if scope not in scopes},
        )
        index = await asyncio.to_thread(ProductContextIndex, cfg)
        selected = self.profile.commit(current, data["texts"], data["include"])
        stamp = datetime.now().strftime("live-%Y-%m-%d_%H%M%S-%f")
        directory = self.args.output_dir or self.workspace.output_root / stamp
        store = LiveSessionStore(
            directory,
            product=cfg.product,
            model=model,
            context_stats={**index.summary_stats(), "selected_scopes": scopes},
        )
        self.finalizing = None
        self.session = LiveInterviewBridge(
            api_key=api_key,
            model=model,
            protocol=settings.protocol if chosen == "gemini" else "auto",
            system_instruction=prompt,
            voice=settings.voice if chosen == settings.provider else None,
            context_index=index,
            store=store,
            worker=worker,
            browser=self.client,
            selected=selected,
            policy=policy,
            send_stills=bool(worker and data.get("send_stills")),
        )
        await self.session.connect(data.get("offer", ""))
