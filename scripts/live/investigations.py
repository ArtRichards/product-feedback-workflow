"""Independent, single-owner investigation queue and durable action journal."""

from __future__ import annotations

import asyncio
import logging
import shutil
import time
import uuid
from collections import Counter, deque
from contextlib import suppress

from .connectors import Operation, Unavailable
from .files import write_json
from .history import (
    append,
    changed_sources,
    events,
    public_job,
    read,
    source_versions,
    utc,
)
from .inquiry import Inquiry
from .reports import fingerprint, write_report
from .workers import ProviderError, research

LOG = logging.getLogger(__name__)
ACTIVE = {"queued", "investigating", "planned", "experimenting", "verifying"}
PENDING = ACTIVE | {"paused"}
STOP_MODES = {"now", "graceful", "background"}
MAX_QUEUE = 40
PLAN_SECONDS = 5


class Coordinator:
    """Transport-independent. A browser can leave while this object still owns its queue."""

    def __init__(
        self,
        library,
        directory,
        lease,
        index,
        worker,
        settings,
        *,
        briefs,
        provider,
        profile="general",
        objective="",
        build="",
        parent=None,
        resume=False,
        research_only=False,
    ):
        self.library, self.directory, self.lease = library, directory, lease
        self.adapter = library.workspace.connectors.get(settings["environment"])
        self.index, self.worker, self.settings, self.briefs = index, worker, settings, briefs
        self.status_file = directory / "run.json"
        self.job_file = directory / "investigations.json"
        self.journal = directory / "activity.jsonl"
        self.session = None
        self.notify = None
        self.on_stop = None
        self.privacy = self.suspended = self.closed = False
        self.jobs = read(self.job_file, {}).get("jobs", []) if resume else []
        self.last_actions = deque(events(self.journal), maxlen=80)
        self.tasks = {}
        self.control = None
        self.finishing = None
        self.polling = None
        self.snapshot_ready = asyncio.Event()
        self.recovery = None
        self.demo = None
        self.opening_demo = None
        self.abort = asyncio.Event()
        self.started_background = False
        self.auto_slot = asyncio.Semaphore(1)
        self.action_slot = asyncio.Lock()
        self.generation = uuid.uuid4().hex
        self.stop_mode = None
        self.screen = {}
        self.used = {"requests": 0, "experiments": 0}
        self.done = asyncio.Event()
        previous = read(self.status_file, {}) if resume else {}
        sources = source_versions(index)
        changes = changed_sources(previous["sources"], sources) if previous.get("sources") else []
        if previous.get("build") and previous["build"] != build:
            changes.append("Review build changed")
        if previous and previous.get("settings", {}).get("environment") != settings["environment"]:
            changes.append("Environment changed")
        if previous and previous.get("settings", {}).get("location") != settings["location"]:
            changes.append("Review target changed")
        self.previous_snapshot = previous.get("snapshot", {})
        self.state = {
            "workspace": library.id,
            "generation": self.generation,
            "chapter": previous.get("chapter", 0) + 1,
            "status": "research" if research_only else "interview",
            "profile": profile,
            "provider": provider,
            "objective": objective,
            "build": build,
            "settings": settings,
            "usage": self.used,
            "sources": sources,
            "changes": changes,
            "parent": parent or previous.get("parent"),
            "previous_report": previous.get("report"),
            "snapshot": {},
            "stop": None,
            "outstanding": [],
        }
        for job in self.jobs:
            if job["status"] in ACTIVE:
                job.update(
                    status="interrupted",
                    reason="Interrupted before a durable result. Check earlier operations before retrying.",
                )

    def job_dir(self, job):
        return self.directory / "investigations" / job["id"]

    def outstanding(self):
        return [
            f"{job['id']} · {op['id']} · {op['status']} · cleanup {op['cleanup']}"
            for job in self.jobs
            for op in job.get("operations", [])
            if op["status"] in {"submitted", "unknown", "running"} or op["cleanup"] != "confirmed"
        ]

    def persist(self):
        if self.closed:
            return
        self.state.update(updated=utc(), outstanding=self.outstanding(), suspended=self.suspended)
        write_json(self.job_file, {"jobs": self.jobs})
        write_json(self.status_file, self.state)

    def view(self):
        return {
            "id": self.directory.name,
            "status": self.state["status"],
            "generation": self.generation,
            "usage": self.used,
            "settings": self.settings,
            "suspended": self.suspended,
            "outstanding": self.outstanding(),
            "changes": self.state["changes"],
            "snapshot": self.state["snapshot"],
            "snapshot_at": self.state.get("snapshot_at"),
            "screen": self.screen,
            "report": self.state.get("report"),
            "stop": self.stop_mode,
            "counts": dict(Counter(j["status"] for j in self.jobs)),
            "jobs": [public_job(j) for j in self.jobs[-80:]],
            "activity": list(self.last_actions),
            "chapter": self.state["chapter"],
        }

    def log(self, kind, message, job=None, **details):
        if self.closed:
            return
        row = {
            "time": utc(),
            "kind": kind,
            "message": message,
            "job": job["id"] if job else "",
            "note": job.get("note_id", "") if job else "",
            **details,
        }
        append(
            self.journal,
            row,
            durable=kind in {"submit", "cleanup", "experiment", "stop", "reconcile"},
        )
        self.last_actions.append(row)
        self.persist()
        if self.notify:
            self.notify()

    def start(self):
        self.log("session", f"Opened chapter {self.state['chapter']} · {self.state['status']}")
        self.control = asyncio.create_task(self._commands())
        self.awareness()
        if self.outstanding():
            self.recovery = asyncio.create_task(self.follow_operations())

    def open_demo(self):
        adapter = self.adapter
        if (
            not adapter
            or not adapter.demo
            or adapter.demo_group not in self.settings["groups"]
            or self.suspended
        ):
            raise ValueError("Select the browser's application source first.")
        if self.opening_demo and not self.opening_demo.done():
            return
        if self.demo and not self.demo.task.done():
            raise ValueError("A linked demo is already open.")

        async def open_window():
            try:
                self.log("observe", "Opening a linked demo browser", target=adapter.label)
                if self.demo:
                    await self.demo.close()
                self.demo = await adapter.open_demo(self.settings["target"], self.bind)
                self.log("observe", "Linked browser ready. Following the case in this window only.")
            except Exception:
                self.log(
                    "blocked",
                    "The linked demo could not open. Check Chromium and login or pin a record manually.",
                )

        self.opening_demo = asyncio.create_task(open_window())

    def suspend_demo(self):
        if self.opening_demo and not self.opening_demo.done():
            self.opening_demo.cancel()
        if self.demo:
            self.demo.suspended = True

    async def _commands(self):
        while not self.closed:
            for path in self.directory.glob(".control-*.json"):
                try:
                    msg = read(path)
                    path.unlink(missing_ok=True)
                    if msg and msg.get("generation") == self.generation:
                        if msg["action"] in STOP_MODES:
                            self.on_stop(msg["action"])
                        else:
                            self.command(msg["action"], msg.get("id"), msg.get("question", ""))
                except (ValueError, KeyError, OSError):
                    self.log("blocked", "Could not apply a local control request.")
            await asyncio.sleep(0.35)

    def awareness(self):
        if self.polling:
            self.polling.cancel()
        if (
            self.adapter
            and self.settings["groups"]
            and not self.privacy
            and not self.suspended
            and not self.stop_mode
        ):
            self.snapshot_ready = asyncio.Event()
            self.polling = asyncio.create_task(self._monitor())

    async def _monitor(self):
        """One low-frequency read for the pinned record, never a scan across cases."""
        target = self.settings["target"]
        delay = 45
        while not (
            self.privacy or self.suspended or self.stop_mode in {"now", "graceful"} or self.closed
        ):
            self.log(
                "inspect",
                "Checking environment and saved record version",
                target=target.get("label", self.adapter.label),
            )
            try:
                facts = await asyncio.wait_for(
                    self.adapter.snapshot(dict(target), self.settings["groups"]), 20
                )
                if (
                    self.privacy
                    or self.suspended
                    or self.stop_mode in {"now", "graceful"}
                    or self.settings["target"] != target
                ):
                    return
                before = self.state["snapshot"] or self.previous_snapshot
                if before:
                    for k, v in facts.items():
                        if k in before and v != before[k]:
                            change = f"{k} changed from {str(before[k])[:90]} to {str(v)[:90]}"
                            if change not in self.state["changes"]:
                                self.state["changes"].append(change)
                self.previous_snapshot = {}
                if facts.get("record_key") and target.get("id"):
                    for job in self.jobs:
                        if (
                            job["target"] == target
                            and job["chapter"] == self.state["chapter"]
                            and job["status"] in ACTIVE
                            and not job.get("record_key")
                        ):
                            job["record_key"] = facts["record_key"]
                self.state["snapshot"] = facts
                self.state["snapshot_at"] = utc()
                self.log(
                    "observed", "Saved state checked" if facts else "No live snapshot available"
                )
                delay = 45
            except Exception:
                self.log(
                    "blocked", "Environment snapshot unavailable. Earlier evidence may be stale."
                )
                delay = min(delay * 2, 300)
            self.snapshot_ready.set()
            if not target or self.state["status"] == "research" or self.stop_mode:
                break
            await asyncio.sleep(delay)

    def bind(self, location, screen=None):
        if not self.adapter or self.privacy or self.stop_mode or self.suspended:
            raise ValueError("No active environment.")
        target = self.adapter.bind(location)
        self.screen = screen or {}
        if target != self.settings["target"]:
            self.settings.update(target=target, location=target.get("location", ""))
            self.previous_snapshot = {}
            self.state["snapshot"] = {}
            self.state.pop("snapshot_at", None)
            self.log("observe", "Following " + target.get("label", "no record"))
            self.awareness()
        elif self.notify:
            self.notify()

    def allowed(self, job):
        return (
            not self.closed
            and not self.suspended
            and not self.privacy
            and self.stop_mode in (None, "background")
            and job["status"] in ACTIVE
        )

    def request(self, job):
        if self.used["requests"] >= self.settings["requests"]:
            raise Unavailable("Research request limit reached. Further requests stopped.")
        self.used["requests"] += 1
        self.log(
            "research",
            f"Asking {self.worker.model} · request {self.used['requests']} of {self.settings['requests']}",
            job,
        )

    def submit(
        self,
        question,
        *,
        note_id="",
        origin="operator",
        memory=None,
        recent_speech=(),
        scope="all",
        action=None,
        delay=0,
        target=None,
        screen=None,
    ):
        if self.closed or self.privacy or self.stop_mode:
            return None
        if origin == "automatic" and not self.settings["automatic"]:
            return None
        if not question.strip() or len(self.tasks) >= MAX_QUEUE:
            self.log("blocked", "Queue full or no research question supplied.")
            return None
        note_id = note_id or ""
        if memory is None:
            memory = self.session.recorder.memory(note_id) if self.session else {}
        job = {
            "id": f"I{len(self.jobs) + 1:04d}",
            "note_id": note_id,
            "created": utc(),
            "origin": origin,
            "scope": scope,
            "question": question.strip()[:900],
            "memory": memory,
            "recent_speech": recent_speech,
            "status": "paused" if self.suspended else "queued",
            "environment": self.settings["environment"],
            "target": dict(self.settings["target"] if target is None else target),
            "snapshot": self.state["snapshot"]
            if target is None or target == self.settings["target"]
            else {},
            "snapshot_at": self.state.get("snapshot_at")
            if target is None or target == self.settings["target"]
            else None,
            "screen": dict(self.screen if screen is None else screen),
            "chapter": self.state["chapter"],
            "evidence_count": 0,
            "references": [],
            "operations": [],
            "action": action,
        }
        path = self.job_dir(job)
        if path.parent.is_symlink() or path.is_symlink():
            raise ValueError("Invalid investigation directory.")
        path.parent.mkdir(mode=0o700, exist_ok=True)
        path.mkdir(mode=0o700)
        self.jobs.append(job)
        if job["snapshot"].get("record_key"):
            job["record_key"] = job["snapshot"]["record_key"]
        self.log("queue", question[:200], job)
        if self.suspended:
            job["held"] = "pause"
        else:
            self._schedule(job, delay)
        return job

    def observed(self, note, *, recent_speech=(), target=None, screen=None):
        """Let the observer decide which utterances become findings. Coalesce corrections."""
        if self.stop_mode or self.privacy:
            return
        question = " · ".join(
            dict.fromkeys(
                x
                for x in (
                    note.ui_location,
                    note.title,
                    note.spoken_feedback,
                    note.requested_change,
                )
                if x
            )
        )
        for prior in reversed(self.jobs):
            if prior["note_id"] != note.note_id or prior["origin"] != "automatic":
                continue
            if prior["question"] == question[:900] and prior["target"] == (
                self.settings["target"] if target is None else target
            ):
                return
            prior["superseded"] = True
            if prior["status"] in PENDING:
                self._interrupt(prior, "cancelled", "Replaced by a correction.")
            break
        if not self.settings["automatic"]:
            return
        self.submit(
            question,
            note_id=note.note_id,
            origin="automatic",
            recent_speech=recent_speech,
            delay=2,
            target=target,
            screen=screen,
        )

    def _schedule(self, job, delay=0):
        job["status"] = "queued"
        job.pop("reason", None)
        task = asyncio.create_task(self._execute(job, delay))
        key = job["id"]
        self.tasks[key] = task

        def done(t):
            if self.tasks.get(key) is t:
                self.tasks.pop(key, None)
            if not t.cancelled() and t.exception():
                LOG.warning("Investigation task failed (%s)", type(t.exception()).__name__)

        task.add_done_callback(done)

    async def _execute(self, job, delay):
        direct = job["origin"] in {"delegated", "lookup"}
        try:
            if delay:
                await asyncio.sleep(delay)
            async with asyncio.Semaphore(1) if direct else self.auto_slot:
                if not self.allowed(job):
                    return
                job.update(status="investigating", started=utc())
                self.log("research", "Investigating the recorded question", job)
                inquiry = Inquiry(self, job, direct=direct)
                if job.get("action"):
                    action = job["action"]
                    hits = await inquiry.call(action["name"], action["args"])
                    inquiry.record(
                        {
                            "tool": action["name"],
                            "scope": hits[0]["scope"],
                            "matches": 1,
                            "archived": 0,
                        },
                        hits,
                    )
                    result = {"answer": hits[0]["excerpt"], "references": [hits[0]["source"]]}
                else:
                    result = await research(
                        self.index,
                        self.worker,
                        job["question"],
                        job["memory"],
                        job["scope"],
                        briefs=self.briefs,
                        recent_speech=job["recent_speech"],
                        current=inquiry.current,
                        investigation=inquiry,
                    )
                if not self.allowed(job):
                    return
                status = "completed" if result.get("references") else "inconclusive"
                job.update(**result, status=status, finished=utc())
                if status == "inconclusive":
                    job["reason"] = result["answer"][:300]
                self.log(
                    status,
                    "Evidence saved"
                    if status == "completed"
                    else "No supporting reference returned",
                    job,
                )
                return result
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            if self.allowed(job):
                reason = (
                    "Investigation timed out."
                    if isinstance(exc, TimeoutError)
                    else (
                        str(exc)
                        if isinstance(exc, (ProviderError, Unavailable))
                        else "Investigation failed. Review available evidence."
                    )
                )
                job.update(status="blocked", reason=reason, finished=utc())
                self.log("blocked", reason, job)
            return {"answer": job.get("reason", "Investigation stopped."), "references": []}

    def _interrupt(self, job, status, reason):
        if job["status"] not in PENDING:
            return
        job.update(status=status, reason=reason)
        for op in job["operations"]:
            if op["status"] == "submitted":
                op["status"] = "unknown"
        task = self.tasks.get(job["id"])
        if task:
            task.cancel()
        self.log(status, reason, job)

    def command(self, action, identifier=None, question=""):
        if self.closed or self.privacy or self.stop_mode in {"now", "graceful"}:
            raise ValueError("Research is not active.")
        if identifier:
            job = next((j for j in self.jobs if j["id"] == identifier), None)
            if not job:
                raise ValueError("Choose an investigation.")
            if action in {"cancel", "pause"}:
                self._interrupt(
                    job,
                    "cancelled" if action == "cancel" else "paused",
                    "Stopped by the operator." if action == "cancel" else "Paused by the operator.",
                )
            elif action in {"resume", "retry", "redirect"}:
                if self.stop_mode or self.suspended:
                    raise ValueError("Resume research first.")
                if (
                    job["environment"] != self.settings["environment"]
                    or job["target"] != self.settings["target"]
                ):
                    raise ValueError(
                        "The original target changed. Start a fresh investigation against the current target."
                    )
                if any(
                    op["status"] in {"submitted", "running", "unknown"}
                    or op["cleanup"] != "confirmed"
                    for op in job["operations"]
                ):
                    raise ValueError("Check outstanding experiments before retrying.")
                if action == "resume" and job["status"] == "paused" and not job["operations"]:
                    self._schedule(job)
                    self.log("resume", "Investigation resumed.", job)
                elif not job["action"]:
                    if not question.strip() and action == "redirect":
                        raise ValueError("Enter a new research question.")
                    if job["status"] in ACTIVE:
                        self._interrupt(job, "cancelled", "Replaced by an operator request.")
                    self.submit(
                        question or job["question"],
                        note_id=job["note_id"],
                        scope=job["scope"],
                        memory=job["memory"],
                    )
                else:
                    raise ValueError("Submit a new experiment explicitly.")
            else:
                raise ValueError("Unknown investigation control.")
            return
        if action in {"pause", "privacy"}:
            if action == "privacy":
                self.privacy = True
            else:
                self.suspended = True
            for task in (self.polling, self.recovery):
                if task:
                    task.cancel()
            for job in self.jobs:
                if job["status"] in ACTIVE:
                    job["held"] = action
                    self._interrupt(
                        job, "paused", "Paused. An external request may still complete."
                    )
            self.suspend_demo()
            self.log("pause", "Privacy pause" if self.privacy else "Research paused")
        elif action == "resume" and not self.stop_mode:
            self.suspended = False
            self._release()
        elif action == "reconcile" and not self.suspended and not self.stop_mode:
            if not self.recovery or self.recovery.done():
                self.recovery = asyncio.create_task(self.follow_operations())
        else:
            raise ValueError("Unknown research control.")

    def end_privacy(self):
        self.privacy = False
        if not self.suspended:
            self._release()

    def _release(self):
        if self.demo:
            self.demo.suspended = False
        self.awareness()
        if self.outstanding():
            self.command("reconcile")
        for job in self.jobs:
            if job["status"] == "paused" and job.pop("held", None) and not job["operations"]:
                self._schedule(job)
        self.log("resume", "Research resumed.")

    def _operation(self, job, op, *, maintenance=False):
        def event(kind, message, **details):
            self.log(kind, message, job, operation=op["id"], **details)

        return Operation(
            op["id"],
            job["target"],
            self.job_dir(job),
            (lambda: not self.privacy and not self.closed and self.stop_mode != "now")
            if maintenance
            else lambda: self.allowed(job),
            event,
        )

    async def experiment(self, job, tool, args):
        if (
            not self.adapter
            or not self.adapter.allows_experiments
            or tool.group not in self.settings["groups"]
        ):
            raise Unavailable("This environment has no isolated experiment capability.")
        if self.used["experiments"] >= self.settings["experiments"] or job["operations"]:
            raise Unavailable("Experiment limit reached. Use the evidence already collected.")
        if self.outstanding():
            raise Unavailable("An earlier experiment still needs reconciliation.")
        async with self.action_slot:
            signature = fingerprint(
                {
                    "environment": self.adapter.id,
                    "target": job["target"],
                    "tool": tool.name,
                    "version": job["snapshot"],
                    "inputs": {k: v for k, v in args.items() if k != "purpose"},
                }
            )
            # A spoken delegation and the independent observer may investigate
            # the same issue concurrently. Don't perform the same mutation twice.
            if not job.get("action"):
                for earlier in reversed(self.jobs):
                    for prior in earlier["operations"]:
                        if prior.get("signature") != signature:
                            continue
                        if prior["status"] == "completed" and prior.get("result"):
                            self.log(
                                "reused",
                                "Referenced the existing experiment in " + earlier["id"],
                                job,
                                operation=prior["id"],
                            )
                            return {
                                "earlier_investigation": earlier["id"],
                                "submitted": prior["submitted"],
                                "historical": True,
                                **prior["result"],
                            }
                        raise Unavailable(
                            "An earlier attempt needs review before repeating this experiment."
                        )
            if (
                not self.allowed(job)
                or self.outstanding()
                or self.used["experiments"] >= self.settings["experiments"]
            ):
                raise Unavailable("Experiment cannot start while another action is outstanding.")
            plan = self.adapter.plan(tool.name, args, job["target"])
            if not plan:
                raise Unavailable("Could not establish isolation.")
            job["status"] = "planned"
            self.log(
                "plan",
                plan,
                job,
                target=job["target"].get("label", self.adapter.label),
                effect="Only isolated test resources may change.",
                cost=tool.cost,
                wait_seconds=PLAN_SECONDS,
            )
            await asyncio.sleep(PLAN_SECONDS)
            if not self.allowed(job):
                raise Unavailable("Experiment stopped before submission.")
            op = {
                "id": uuid.uuid4().hex,
                "plan": plan,
                "tool": tool.name,
                "group": tool.group,
                "signature": signature,
                "status": "submitted",
                "cleanup": "pending",
                "submitted": utc(),
            }
            job["operations"].append(op)
            job["status"] = "experimenting"
            self.used["experiments"] += 1
            self.log("submit", plan, job, operation=op["id"], cost=tool.cost)
            operation = self._operation(job, op)
            try:
                result = await asyncio.wait_for(
                    self.adapter.experiment(tool.name, args, operation),
                    min(360, self.settings["minutes"] * 60),
                )
                op["status"] = "completed"
                op["result"] = {"summary": str(result.get("summary", ""))[:800]}
                job["status"] = "verifying"
                self.log(
                    "experiment",
                    op["result"]["summary"] or "Experiment finished",
                    job,
                    operation=op["id"],
                )
                return result
            except BaseException:
                op["status"] = "unknown"
                self.log(
                    "unconfirmed",
                    "Experiment interrupted. Check its recorded ID before retrying.",
                    job,
                    operation=op["id"],
                )
                raise
            finally:
                if op["status"] == "completed" and not self.privacy:
                    await self._cleanup(job, op)

    async def _cleanup(self, job, op):
        if op["cleanup"] == "confirmed" or self.privacy or self.stop_mode == "now":
            return
        self.log("cleanup", "Checking isolated resources", job, operation=op["id"])
        try:
            ok = await asyncio.wait_for(
                self.adapter.cleanup(self._operation(job, op, maintenance=True)), 12
            )
        except Exception:
            ok = False
        op["cleanup"] = "confirmed" if ok else "unconfirmed"
        self.log("cleanup", "Cleanup " + op["cleanup"], job, operation=op["id"])

    async def reconcile(self):
        """Reconcile by durable identity only. No path here invokes experiment()."""
        if not self.adapter or self.privacy or self.stop_mode == "now":
            return
        for job in self.jobs:
            if self.privacy or self.closed or self.stop_mode == "now":
                return
            if job["environment"] != self.adapter.id or job["status"] in ACTIVE:
                continue
            for op in job["operations"]:
                if op["group"] not in self.settings["groups"]:
                    continue
                if op["status"] in {"submitted", "running", "unknown"}:
                    self.log(
                        "reconcile",
                        "Checking existing experiment without resubmitting",
                        job,
                        operation=op["id"],
                    )
                    try:
                        result = await asyncio.wait_for(
                            self.adapter.reconcile(self._operation(job, op, maintenance=True)), 15
                        )
                        status = result.get("status")
                        if status not in {"completed", "failed", "running", "unknown"}:
                            status = "unknown"
                        if status == "completed":
                            op["result"] = {"summary": str(result.get("summary", ""))[:800]}
                            append(
                                self.job_dir(job) / "evidence.jsonl",
                                {"at": utc(), "operation": op["id"], "result": result},
                            )
                            job["evidence_count"] += 1
                    except Exception:
                        status = "unknown"
                    op["status"] = status
                    self.log(
                        "reconcile", f"Existing experiment · {status}", job, operation=op["id"]
                    )
                if op["status"] in {"completed", "failed"}:
                    await self._cleanup(job, op)

    async def follow_operations(self):
        """Only continue polling a job the connector confirms is running."""
        while (
            not self.privacy
            and not self.suspended
            and not self.closed
            and self.stop_mode in {None, "background"}
        ):
            await self.reconcile()
            if not any(
                op["status"] == "running" and op["group"] in self.settings["groups"]
                for j in self.jobs
                if self.adapter and j["environment"] == self.adapter.id
                for op in j["operations"]
            ):
                return
            await asyncio.sleep(5)

    def stop(self, mode):
        if mode not in STOP_MODES:
            raise ValueError("Choose a stop mode.")
        if self.closed or self.stop_mode == "now" or self.stop_mode == mode:
            return
        if mode == "background" and (self.stop_mode or self.suspended or self.privacy):
            raise ValueError("Resume before choosing background work.")
        self.stop_mode = mode
        if mode == "background":
            self.started_background = True
        if mode == "now":
            self.abort.set()
        self.suspend_demo()
        self.state.update(status="background" if mode == "background" else "wrapping", stop=mode)
        if self.polling and (mode != "background" or self.snapshot_ready.is_set()):
            self.polling.cancel()
        if mode != "background":
            if self.recovery:
                self.recovery.cancel()
            for job in self.jobs:
                if job["status"] in PENDING:
                    self._interrupt(
                        job,
                        "cancelled" if mode == "now" else "incomplete",
                        "Stopped immediately."
                        if mode == "now"
                        else "Research ended during wrap-up.",
                    )
        else:
            for job in self.jobs:
                if job["status"] == "paused":
                    self._interrupt(
                        job, "incomplete", "Investigation was paused when the interview ended."
                    )
        self.log(
            "stop",
            {
                "now": "Stop now",
                "graceful": "Stop gracefully",
                "background": "Continue existing work in background",
            }[mode],
        )

    async def finalize(self):
        if self.finishing:
            return await asyncio.shield(self.finishing)
        self.finishing = asyncio.create_task(self._finish())
        return await asyncio.shield(self.finishing)

    def preliminary_report(self):
        if self.stop_mode or self.closed or self.privacy:
            raise ValueError("The session is not available for a preliminary report.")
        name = write_report(
            self.directory, {**self.state, "stop": "Preliminary · research still open"}
        )
        self.log("report", "Saved preliminary report · " + name)
        return name

    async def completed_notice(self):
        """Local desktop only. No product, case, path or interview content in notifications."""
        if not self.started_background:
            return
        message = (
            "Review pending operations and cleanup in session history."
            if self.outstanding()
            else "The report is ready in session history."
        )
        write_json(
            self.directory / "completion.json",
            {"at": utc(), "message": message, "report": self.state["report"]},
        )
        if not self.settings["notify"]:
            return
        if command := shutil.which("notify-send"):
            try:
                proc = await asyncio.create_subprocess_exec(
                    command,
                    "Product research finished",
                    message,
                    stdout=asyncio.subprocess.DEVNULL,
                    stderr=asyncio.subprocess.DEVNULL,
                )
                if await asyncio.wait_for(proc.wait(), 3) == 0:
                    return
            except TimeoutError:
                with suppress(ProcessLookupError):
                    proc.kill()
                await proc.wait()
            except OSError:
                pass
        self.log(
            "notice", "Desktop notification unavailable. The report is ready in session history."
        )

    async def _finish(self):
        if not self.stop_mode:
            self.stop("graceful")
        try:
            if self.demo:
                with suppress(Exception):
                    await asyncio.wait_for(self.demo.close(), 3)
                self.demo = None
            if self.stop_mode == "background":
                end = time.monotonic() + self.settings["minutes"] * 60
                while self.stop_mode == "background":
                    pending = list(self.tasks.values())
                    if self.recovery and not self.recovery.done():
                        pending.append(self.recovery)
                    if not pending:
                        break
                    if time.monotonic() >= end:
                        self.log(
                            "limit",
                            "Background time limit reached. Wrapping up with saved evidence.",
                        )
                        self.stop("graceful")
                        break
                    await asyncio.wait(pending, timeout=0.3)
            if self.tasks and self.stop_mode != "now":
                await asyncio.wait(list(self.tasks.values()), timeout=3)
            if self.recovery and not self.recovery.done():
                self.recovery.cancel()
            if self.stop_mode != "now" and not self.privacy:
                self.recovery = asyncio.create_task(self.reconcile())
                try:
                    await asyncio.wait_for(asyncio.shield(self.recovery), 25)
                except asyncio.CancelledError:
                    if self.stop_mode != "now":
                        raise
                except TimeoutError:
                    self.recovery.cancel()
                    self.log(
                        "unconfirmed", "Cleanup deadline reached. Review outstanding resources."
                    )
            if self.stop_mode == "now":
                self.state["status"] = "stopped"
                self.log("closed", "Stopped immediately. No report requested.")
            else:
                self.state.update(status="wrapping", outstanding=self.outstanding())
                self.log("report", "Writing a local report from saved evidence")
                self.state["report"] = write_report(self.directory, self.state)
                self.state["status"] = "finished"
                self.log("closed", "Report ready · " + self.state["report"])
                await self.completed_notice()
            return self.view()
        finally:
            self.release()

    def release(self):
        if self.closed:
            return
        self.closed = True
        for task in [
            self.control,
            self.polling,
            self.recovery,
            self.opening_demo,
            *self.tasks.values(),
        ]:
            if task and not task.done() and not getattr(task, "cancelling", lambda: False)():
                task.cancel()
        self.lease.close()
        self.done.set()
