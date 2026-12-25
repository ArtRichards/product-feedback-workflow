"""Session commands shared between the browser, launcher and headless recovery."""

from __future__ import annotations

import asyncio
import json
import uuid
from dataclasses import replace

from live_context import SCOPE_FIELDS, ProductContextIndex

from .connectors import normalize_settings
from .files import write_json
from .history import (
    Lease,
    Library,
    checkpoint,
    details,
    events,
    owned,
    read,
    report_names,
    summary,
    utc,
)
from .investigations import STOP_MODES, Coordinator
from .reports import write_report
from .workers import TextModel


async def build_index(workspace, scopes):
    if not isinstance(scopes, list) or not all(
        isinstance(s, str) and s in SCOPE_FIELDS for s in scopes
    ):
        raise ValueError("Invalid research selection.")
    cfg = replace(
        workspace.config,
        **{attr: [] for scope, attr in SCOPE_FIELDS.items() if scope not in scopes},
    )
    return await asyncio.to_thread(ProductContextIndex, cfg)


def request_control(directory, action, job="", question=""):
    if action not in STOP_MODES | {"pause", "resume", "retry", "cancel", "redirect", "reconcile"}:
        raise ValueError("Unknown investigation action.")
    state = read(directory / "run.json", {})
    if not state.get("generation") or not owned(directory):
        raise ValueError("No worker is running for this session.")
    path = directory / (".control-" + uuid.uuid4().hex + ".json")
    write_json(
        path, {"generation": state["generation"], "action": action, "id": job, "question": question}
    )
    return path


def make_report(library, name):
    path = library.get(name)
    lease = Lease(path)
    try:
        state = read(path / "run.json", {})
        state.update(workspace=library.id, updated=utc())
        state["report"] = write_report(path, state)
        write_json(path / "run.json", state)
        return path / "reports" / state["report"]
    finally:
        lease.close()


def read_report(path, name):
    if name not in report_names(path):
        raise ValueError("Unknown report.")
    return (path / "reports" / name).read_text(encoding="utf-8")


async def recheck(library, settings, name, question="", *, publish=None):
    """Continue saved research without opening a browser, microphone or live model."""
    directory = library.get(name)
    lease = Lease(directory)
    owner = None
    try:
        prior = read(directory / "run.json", {})
        saved = read(directory / "session.json")
        text = saved.get("text_provider", "local")
        provider = prior.get("provider", "local" if saved.get("model") == "local" else "openai")
        if library.workspace.args.provider == "local" and (provider != "local" or text != "local"):
            raise ValueError(
                "This interview used a cloud provider. Review it with --resume and save the local selection before continuing research offline."
            )
        config = normalize_settings(library.workspace, prior.get("settings", {}), provider, text)
        if text not in settings.text:
            raise ValueError("Saved research provider unavailable.")
        model = None
        if text != "local":
            model = TextModel(
                text, saved.get("text_model") or settings.text[text], await settings.key(text)
            )
        index = await build_index(library.workspace, saved.get("scopes", []))
        checkpoint(directory)
        owner = Coordinator(
            library,
            directory,
            lease,
            index,
            model,
            config,
            provider=provider,
            profile=prior.get("profile", "general"),
            objective=prior.get("objective", ""),
            build=prior.get("build", ""),
            briefs={k: v["text"] for k, v in saved.get("briefs", {}).items()},
            resume=True,
            research_only=True,
        )
        owner.on_stop = owner.stop
        if publish:
            publish(owner)
        owner.start()
        if owner.polling:
            # One bounded live read before the frozen queue. Never carry the
            # previous build or record version forward as current evidence.
            await asyncio.gather(owner.polling, return_exceptions=True)
        notes = read(directory / "live-notes.json")["notes"]

        def memory(note):
            return {
                "active": {
                    "id": note["note_id"],
                    "title": note["title"],
                    "view": note["ui_location"],
                    "request": note["requested_change"],
                    "statement": note["spoken_feedback"],
                }
            }

        if question.strip():
            owner.submit(
                question, origin="research-only", memory=read(directory / "working-memory.json", {})
            )
        elif not owner.stop_mode:
            covered = set()
            for job in list(owner.jobs):
                covered.add(job.get("note_id"))
                if job["status"] not in {
                    "paused",
                    "interrupted",
                    "incomplete",
                    "blocked",
                    "inconclusive",
                } or job.get("superseded"):
                    continue
                if (
                    job.get("action")
                    or job.get("operations")
                    or job["target"] != config["target"]
                    or job["environment"] != config["environment"]
                ):
                    owner.log(
                        "blocked", "Check the earlier experiment or changed target manually.", job
                    )
                    continue
                # Preserve prior results. One explicit retry per unresolved investigation.
                if any(j.get("retries") == job["id"] for j in owner.jobs):
                    continue
                next_job = owner.submit(
                    job["question"],
                    origin="research-only",
                    scope=job["scope"],
                    note_id=job["note_id"],
                    memory=job["memory"],
                )
                if next_job:
                    next_job["retries"] = job["id"]
                    if job.get("record_key"):
                        next_job["record_key"] = job["record_key"]
            for note in notes:
                if note["note_id"] not in covered:
                    owner.submit(
                        note["title"],
                        origin="research-only",
                        note_id=note["note_id"],
                        memory=memory(note),
                    )
        if not owner.stop_mode:
            owner.stop("background")
        return await owner.finalize()
    finally:
        if owner and not owner.closed:
            owner.release()
        lease.close()


async def archived_command(args, workspace):
    """Return True when the command is complete and no UI should be started."""
    from .config import Settings

    library = Library(workspace)

    def emit(obj):
        print(json.dumps(obj, ensure_ascii=False, indent=2))

    if args.sessions:
        emit(library.list())
    elif args.status:
        emit(details(library.get(args.status)))
    elif args.activity:
        for record in events(library.get(args.activity) / "activity.jsonl"):
            print(json.dumps(record, ensure_ascii=False))
    elif args.report:
        print(make_report(library, args.report))
    elif args.stop:
        directory = library.get(args.session)
        control = request_control(directory, args.stop)
        for _ in range(60):
            await asyncio.sleep(0.1)
            state = summary(directory)
            if not control.exists() and (state["stop"] == args.stop or not state["running"]):
                emit(state)
                break
        else:
            raise ValueError("No stop confirmation yet. Check session status.")
    elif args.research_only:
        result = await recheck(library, Settings(args), args.research_only, args.question or "")
        emit(result)
    else:
        return False
    return True
