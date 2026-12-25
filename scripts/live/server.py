"""Loopback-only UI and message routing. Session ownership stays with one browser."""

from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path

from live_store import LiveSessionStore
from websockets.datastructures import Headers
from websockets.exceptions import ConnectionClosed
from websockets.http11 import Response

from .connectors import Unavailable, normalize_settings
from .gemini import GeminiLive
from .history import (
    Lease,
    Library,
    changed_sources,
    checkpoint,
    continuation,
    details,
    events,
    job_detail,
    read,
    source_versions,
)
from .investigations import Coordinator
from .library_actions import (
    build_index,
    make_report,
    read_report,
    recheck,
    request_control,
)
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
        for f in (
            "app",
            "media",
            "audio",
            "ui",
            "setup",
            "activity",
            "channel",
            "investigations",
            "history",
        )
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
        self.background = set()
        self.draining = False

    def retain(self, coro):
        task = asyncio.create_task(coro)
        self.background.add(task)

        def finished(t):
            self.background.discard(t)
            if not t.cancelled() and t.exception():
                logger.warning("Background work stopped (%s)", type(t.exception()).__name__)

        task.add_done_callback(finished)
        return task

    async def shutdown(self):
        self.draining = True
        await self.close()
        while self.background:
            await asyncio.gather(*list(self.background), return_exceptions=True)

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
        if self.client is not None or self.draining:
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
                        "resume": self.args.resume,
                        "follow_up": self.args.follow_up,
                        "target": self.args.target,
                        "force_local": self.args.provider == "local",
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
                except (ValueError, FileExistsError, ProviderError, Unavailable) as exc:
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

    def end(self, mode):
        run = self.session.coordinator
        if run:
            run.stop(mode)
        if self.session and not self.finalizing:
            self.finalizing = self.retain(self.wrap(self.session, mode))

    async def wrap(self, session, mode):
        run = session.coordinator
        try:
            await session.finish(mode)
            if run and not run.closed:
                self.retain(run.finalize())
        except BaseException:
            if run:
                run.release()
            raise

    async def close(self):
        if self.session and not self.finalizing:
            self.end("graceful")
        if self.finalizing:
            await asyncio.shield(self.finalizing)

    async def route(self, data):
        kind = data["type"]
        if kind == "evidence":
            if not self.workspace or (self.session and self.session.paused):
                raise ValueError("Evidence unavailable during privacy pause.")
            if self.session and self.session.status != "finished":
                directory = self.session.store.output_dir
            else:
                directory = Library(self.workspace).get(data.get("id"))
            return job_detail(directory, data.get("job"))
        if kind in {
            "history",
            "history_detail",
            "report_view",
            "report_create",
            "control",
            "recheck",
            "memory_search",
            "compare_sources",
        }:
            return await self.history_action(data)
        if self.session and self.session.status != "finished":
            if kind == "finish":
                self.end(data.get("mode", "graceful"))
                return
            if kind in {"investigation", "bind", "open_demo", "live_tool"}:
                return await self.research_action(data)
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
            return self.preview()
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
            return self.preview()
        await self.start(data, current)

    def preview(self):
        return {
            **self.profile.preview(),
            "environments": [
                connector.public() for connector in self.workspace.connectors.values()
            ],
            "history": Library(self.workspace).list(),
        }

    async def history_action(self, data):
        if not self.workspace or (self.session and self.session.status != "finished"):
            raise ValueError("Open session history from the setup or wrap-up screen.")
        library = Library(self.workspace)
        kind = data["type"]
        if kind == "history":
            return library.list()
        if kind == "memory_search":
            return await asyncio.to_thread(library.memory, data["query"][:250])
        directory = library.get(data["id"])
        if kind == "compare_sources":
            saved = read(directory / "run.json", {})
            if not saved.get("sources"):
                return [
                    "Earlier session has no source fingerprints. Recheck assumptions against the current build."
                ]
            info = read(directory / "session.json")
            current = await build_index(self.workspace, info["scopes"])
            return changed_sources(saved["sources"], source_versions(current))
        if kind == "history_detail":
            return details(directory)
        if kind == "report_view":
            return read_report(directory, data["name"])
        if kind == "report_create":
            return make_report(library, directory.name).name
        if kind == "control":
            request_control(directory, data["action"], data.get("job"), data.get("question", ""))
            return
        if kind == "recheck":
            ready = asyncio.get_running_loop().create_future()
            task = self.retain(
                recheck(
                    library,
                    self.settings,
                    directory.name,
                    data.get("question", ""),
                    publish=lambda _: ready.set_result(True),
                )
            )
            await asyncio.wait([ready, task], return_when=asyncio.FIRST_COMPLETED)
            if not ready.done():
                await task

    async def research_action(self, data):
        run = self.session.coordinator
        if not run or self.session.ending or self.session.paused:
            raise ValueError("Research is not active.")
        kind = data["type"]
        if kind == "bind":
            run.bind(data["location"])
        elif kind == "open_demo":
            run.open_demo()
        elif kind == "investigation" and data["action"] == "report":
            name = run.preliminary_report()
            return {"name": name, "text": read_report(run.directory, name)}
        elif kind == "live_tool":
            if not run.adapter or run.suspended:
                raise ValueError("Choose a connected environment.")
            tool = next(
                (
                    t
                    for t in run.adapter.tools
                    if t.name == data.get("name")
                    and t.group in run.settings["groups"]
                    and (not t.required_scope or t.required_scope in run.index.source_counts)
                ),
                None,
            )
            if not tool:
                raise ValueError("Tool not selected.")
            args = data.get("args", {})
            tool.validate(args)
            run.submit(
                tool.description,
                origin="operator",
                note_id=self.session.recorder.active_id,
                action={"name": tool.name, "args": args},
            )
        elif data["action"] == "new":
            note_id = data.get("note", "")
            if note_id and note_id not in self.session.store.notes:
                raise ValueError("Choose a note from this session.")
            run.submit(data["question"], note_id=note_id, origin="operator")
        else:
            run.command(data["action"], data.get("job"), data.get("question", ""))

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
        options = normalize_settings(self.workspace, data.get("investigations", {}), chosen, text)
        policy = Policy(data["mode"], data["frequency"])
        api_key = await settings.key(chosen)
        model = settings.live[chosen]
        worker = None
        if text != "local":
            worker = TextModel(
                text, settings.text[text], api_key if chosen == text else await settings.key(text)
            )
        prompt = self.args.prompt_file.expanduser().read_text(encoding="utf-8").strip()
        library = Library(self.workspace)
        resume = data.get("resume")
        parent = data.get("follow_up")
        if resume and parent:
            raise ValueError("Choose either resume or follow-up.")
        prior = library.get(resume or parent) if resume or parent else None
        index = await build_index(self.workspace, scopes)
        if prior:
            # Loading older briefs should not silently replace another session's profile.
            self.profile.commit(current, {}, [])
            selected = {}
            from .profiles import LEVELS, MAX_CHARS, digest

            for key in data["include"]:
                value = data["texts"].get(key, "").strip()
                if key not in LEVELS or not value or len(value) > MAX_CHARS[key]:
                    raise ValueError("Check the selected briefs.")
                selected[key] = {"text": value, "revision": digest(value)}
        else:
            selected = self.profile.commit(current, data["texts"], data["include"])
        directory = prior if resume else library.allocate()
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        lease = Lease(directory)
        run = None
        try:
            stats = {**index.summary_stats(), "selected_scopes": scopes}
            previous = continuation(prior) if prior else None
            memory = None
            if resume:
                checkpoint(directory)
                memory = read(directory / "working-memory.json", {})
                store = LiveSessionStore.reopen(
                    directory,
                    product=self.workspace.config.product,
                    model=model,
                    context_stats=stats,
                )
                store.ended_utc = None
                store.record_event("session_resumed", {"model": model, "context_stats": stats})
                store.flush_markdown()
            else:
                store = LiveSessionStore(
                    directory,
                    product=self.workspace.config.product,
                    model=model,
                    context_stats=stats,
                )
            run = Coordinator(
                library,
                directory,
                lease,
                index,
                worker,
                options,
                provider=chosen,
                profile=current.name,
                objective=current.inputs["objective"],
                build=current.inputs["build"],
                briefs={k: b["text"] for k, b in selected.items()},
                parent=prior.name if parent else None,
                resume=bool(resume),
            )
            self.finalizing = None
            session = self.session = LiveInterviewBridge(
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
                coordinator=run,
                resume_memory=memory,
                prior_context=previous,
            )
            if resume:
                session.retrievals = [
                    e["payload"] for e in events(store.events_path) if e["event_type"] == "lookup"
                ]
                session.revision = (
                    max((item.get("topic", 0) for item in session.retrievals), default=0) + 1
                )
                await session.send_json(
                    {
                        "type": "restored",
                        "elapsed": store.elapsed_hhmmss(),
                        "transcript": [
                            {"time": t.session_time, "speaker": t.speaker, "text": t.text}
                            for t in store.transcript
                        ],
                    }
                )

            def controls(mode):
                if self.session is session and session.status != "finished":
                    self.end(mode)
                else:
                    run.stop(mode)

            def changed():
                if self.session is session and session.status != "finished" and not run.privacy:
                    self.retain(session.send_json({"type": "investigations", "data": run.view()}))

            run.notify = changed
            run.on_stop = controls
            run.start()
            if run.adapter:
                await session.send_json(
                    {
                        "type": "tools",
                        "tools": [
                            {
                                **t.definition(),
                                "kind": t.kind,
                                "cost": t.cost,
                                "needs_target": t.needs_target,
                            }
                            for t in run.adapter.tools
                            if t.group in run.settings["groups"]
                            and (t.kind != "image" or worker is not None)
                            and (not t.required_scope or t.required_scope in index.source_counts)
                            and (t.kind != "experiment" or run.settings["experiments"] > 0)
                        ],
                    }
                )
            await session.connect(data.get("offer", ""))
        except BaseException:
            if run:
                run.release()
            lease.close()
            self.session = None
            raise
