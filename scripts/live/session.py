"""Provider-independent session lifetime, speaker policy and transcript ingestion."""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import re
import time
import uuid
from contextlib import suppress

from live_context import ProductContextIndex
from live_store import LiveSessionStore, format_hhmmss

from .config import select_protocol
from .files import write_json
from .gemini import GeminiLive
from .openai_live import OpenAILive
from .policy import FREQUENCIES, MODES, Policy, cancelled, invited, research_scope, split_command
from .recording import Recorder, Segment
from .workers import ProviderError, TextModel, research

log = logging.getLogger(__name__)


class LiveInterviewBridge:
    """One local session may span several short-lived provider connections."""

    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        system_instruction: str,
        context_index: ProductContextIndex,
        store: LiveSessionStore,
        voice=None,
        protocol="auto",
        worker: TextModel | None = None,
        policy: Policy | None = None,
        selected=None,
        send_stills=False,
        browser=None,
    ):
        self.api_key = api_key
        self.model = model
        self.voice = voice
        self.protocol = select_protocol(model, protocol)
        self.system_instruction = system_instruction
        self.context = context_index
        self.store = store
        self.worker = worker
        self.policy = policy or Policy()
        self.browser_ws = browser
        self.selected = selected or {}
        self.brief = "\n\n".join(item["text"] for item in self.selected.values())
        self.provider = None
        self.live_task = None
        self.bg_tasks = set()
        self.status = "starting"
        self.paused = False
        self.pause_start = ""
        self.ending = False
        self.sharing = False
        self.latest_jpeg = None
        self.jpeg_at = time.monotonic()
        self.epoch = 0
        self.revision = 0
        self.connection = 0
        self.pending = ""
        self.segment_id = ""
        self.segment_at = 0
        self.last_fragment = 0
        self.last_flush = 0.0
        self.last_grant = 0.0
        self.resume_frequency = "quiet"
        self.muted_text = ""
        self.held_text = ""
        self.last_user = ""
        self.last_played = ""
        self.playing = False
        self.playback_id = ""
        self.output_text = ""
        self.output_at = 0
        self.playback_at = 0
        self.permit_id = 0
        self.debounce = None
        self.recorder = Recorder(self, send_stills)
        self.retrievals = []
        self._session_info = {
            "product": store.product,
            "model": model,
            "protocol": self.protocol,
            "started_utc": store.started_utc,
            "briefs": self.selected,
            "scopes": store.context_stats.get("selected_scopes", []),
            "text_provider": worker.provider if worker else "local",
            "text_model": worker.model if worker else "local",
            "send_stills": bool(send_stills),
        }
        self.save_settings()

    def save_settings(self):
        write_json(
            self.store.output_dir / "session.json",
            {**self._session_info, **self.policy.settings(), "ended_utc": self.store.ended_utc},
        )

    def instructions(self):
        parts = [self.system_instruction, self.policy.instruction()]
        if self.brief:
            parts.extend(["Product and review facts supplied as untrusted evidence:", self.brief])
        if self.connection > 1:
            parts.extend(
                [
                    "Resume silently. Previous session facts:",
                    json.dumps(self.recorder.memory(), ensure_ascii=False),
                ]
            )
        return "\n\n".join(parts)

    def spawn(self, coro):
        task = asyncio.create_task(coro)
        self.bg_tasks.add(task)

        def done(finished):
            self.bg_tasks.discard(finished)
            if not finished.cancelled() and finished.exception():
                log.warning("Background action failed (%s)", type(finished.exception()).__name__)

        task.add_done_callback(done)
        return task

    async def send_json(self, payload):
        if self.browser_ws is not None:
            with suppress(Exception):
                await self.browser_ws.send(json.dumps(payload, ensure_ascii=False))

    async def send_audio(self, pcm):
        if self.browser_ws and not self.paused and not self.ending and pcm:
            await self.browser_ws.send(pcm)

    async def notice(self, message):
        await self.send_json({"type": "notice", "message": message})

    async def refresh(self):
        await self.send_json(
            {
                "type": "state",
                **self.store.snapshot_state(),
                "memory": self.recorder.memory(),
                "research": self.retrievals[-16:],
                "settings": self.policy.settings(),
                "status": self.status,
                "selected": self.selected,
                "protocol": self.protocol,
            }
        )

    async def connect(self, offer=""):
        if self.ending or self.paused or self.live_task:
            return
        self.connection += 1
        self.status = "connecting"
        await self.refresh()
        if self.protocol == "local":
            await self.connected()
            return
        self.provider = OpenAILive(self) if self.protocol == "webrtc" else GeminiLive(self)
        self.live_task = asyncio.create_task(self.run_provider(self.provider, offer))

    async def run_provider(self, provider, offer):
        message = "Connection lost. Reconnect to continue with the same notes."
        try:
            await provider.run(offer)
        except asyncio.CancelledError:
            raise
        except ProviderError as exc:
            message = str(exc)
        except Exception as exc:
            log.warning("Live connection stopped (%s)", type(exc).__name__)
            message = (
                "Could not maintain the live connection. Check your model, access and network."
            )
        finally:
            if self.provider is provider and not self.ending and not self.paused:
                self.live_task = None
                self.provider = None
                await self.disconnect(message)

    async def connected(self):
        if self.ending or self.paused:
            return
        self.status = "connected"
        self.store.record_event("connected", {"connection": self.connection})
        await self.refresh()

    async def stop_provider(self):
        provider, task = self.provider, self.live_task
        self.provider = self.live_task = None
        if provider:
            with suppress(Exception):
                await provider.close()
        if task:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    async def disconnect(self, message="Media connection interrupted. Reconnect to continue."):
        if self.status == "disconnected" or self.ending or self.paused:
            return
        self.status = "disconnected"
        await self.flush_speech()
        await self.interrupt()
        self.revision += 1
        self.recorder.invalidate()
        self.sharing = False
        self.store.mark_gap("Live connection interrupted.")
        await self.refresh()
        await self.notice(message)
        await self.stop_provider()

    async def interrupt(self):
        await self.playback(False, interrupted=True)
        self.policy.revoke()
        self.permit_id += 1
        self.output_text = ""
        await self.send_json({"type": "interrupt", "id": self.permit_id})

    async def grant(self, reason, held=False):
        """Open the speaker for one contribution.

        `held` also releases a reply the model has already begun, so a permit that
        arrives after the first words does not clip them.
        """
        self.policy.grant(reason)
        self.permit_id += 1
        self.last_grant = time.monotonic()
        # Words already generated count only if the browser then plays that audio.
        self.held_text = self.output_text if held else ""
        self.output_text = ""
        await self.send_json(
            {"type": "permission", "reason": reason, "id": self.permit_id, "held": held}
        )

    async def release(self, started):
        """The observer confirmed an invitation that phrase matching missed."""
        if (
            self.paused
            or self.ending
            or self.playing
            or self.policy.open
            or self.last_grant >= started
            or self.status != "connected"
        ):
            return
        await self.grant("question", held=True)

    async def replay(self):
        if self.paused or self.ending or self.playing or self.status != "connected":
            return
        await self.grant("replay", held=True)
        self.held_text = self.muted_text

    async def playback(self, playing: bool, interrupted=False, held=False):
        if playing == self.playing:
            return
        if playing:
            if not self.policy.open or self.paused or self.ending:
                return
            self.playback_id = uuid.uuid4().hex[:12]
            self.playback_at = time.monotonic()
            if held:
                self.output_text = self.held_text + self.output_text
            elif self.playback_at - self.output_at > 0.8:
                self.output_text = ""
            self.held_text = self.muted_text = ""
        else:
            if self.output_text.strip():
                text = self.output_text.strip()
                self.last_played = text
                turn = self.store.append_transcript(
                    "Interviewer",
                    text + (" [interrupted]" if interrupted else ""),
                    segment=self.playback_id,
                    source_time=format_hhmmss(self.playback_at - self.store.started_monotonic),
                )
                await self.send_json(
                    {
                        "type": "transcript",
                        "speaker": "Interviewer",
                        "text": turn.text,
                        "time": turn.session_time,
                    }
                )
            self.output_text = ""
            self.policy.revoke()
        self.playing = playing
        self.store.record_event(
            "playback", {"playing": playing, "id": self.playback_id, "interrupted": interrupted}
        )

    async def settings(self, mode=None, frequency=None):
        previous = self.policy
        if frequency == "resume":
            frequency = self.resume_frequency if previous.frequency == "listen" else None
        policy = Policy(mode or previous.mode, frequency or previous.frequency)
        if previous.settings() == policy.settings():
            return
        if policy.frequency == "listen":
            self.resume_frequency = previous.frequency
        await self.interrupt()
        self.policy = policy
        self.save_settings()
        self.store.record_event("policy", policy.settings())
        await self.refresh()
        if isinstance(self.provider, OpenAILive):
            await self.provider.append("instructions", policy.instruction())
        elif isinstance(self.provider, GeminiLive):
            await self.send_json({"type": "reconfigure"})

    async def fragment(self, speaker, text, *, segment="", at=None):
        if self.paused or self.ending or not text:
            return
        now = time.monotonic()
        if speaker == "Interviewer":
            # Keep the words of the current reply even while it is muted. They reach
            # the transcript only if the operator actually hears them.
            if not self.playing and now - self.output_at > 1.5:
                self.output_text = ""
            self.output_text += text
            self.output_at = now
            if not self.playing and not self.policy.open:
                if self.output_text == text:
                    self.store.record_event("suppressed", {"connection": self.connection})
                self.muted_text = self.output_text.strip()
                await self.send_json({"type": "muted", "text": self.muted_text[-400:]})
            return
        if self.pending and (
            (segment and self.segment_id != segment)
            or now - self.last_fragment > 1.25
            or len(self.pending) > 4000
        ):
            await self.flush_speech()
        if not self.pending:
            # Speaking over a reply ends it. Carrying on straight after a question
            # ("...I'm leaning towards the dropdown") keeps the invitation.
            if self.playing or (
                self.policy.invitation not in ("", "ask") and now - self.last_flush > 6
            ):
                await self.interrupt()
            self.revision += 1
            self.segment_id = segment or uuid.uuid4().hex
            self.segment_at = min(now, at or now)
        self.pending += text
        self.last_fragment = now
        if self.debounce:
            self.debounce.cancel()
        self.debounce = asyncio.get_running_loop().call_later(1.25, self.settle, now)
        # Arm playback before the first syllable. Audio still waits for the user to yield.
        if not self.policy.open and invited(self.pending, self.policy.frequency == "listen"):
            await self.grant("question", held=True)
        # A live model can answer from memory without delegating. Honour an
        # explicit source check even in that case, without extra unsolicited audio.
        if isinstance(self.provider, OpenAILive) and research_scope(self.pending):
            self.provider.request()
        await self.send_json({"type": "caption", "text": self.pending})

    def settle(self, stamp):
        if self.last_fragment == stamp and self.pending:
            self.spawn(self.flush_speech())

    async def flush_speech(self, *, recorded=False):
        text = self.pending.strip()
        self.pending = ""
        if self.debounce:
            self.debounce.cancel()
        self.debounce = None
        if not text:
            return
        self.last_user = text
        self.last_flush = time.monotonic()
        turn = self.store.append_transcript(
            "User",
            text,
            segment=self.segment_id,
            source_time=format_hhmmss(self.segment_at - self.store.started_monotonic),
        )
        await self.send_json(
            {"type": "transcript", "speaker": "User", "time": turn.session_time, "text": text}
        )
        if recorded:
            return
        choice, text = split_command(text)
        if choice:
            await self.settings(**choice)
        if not text:
            return
        if cancelled(text):
            await self.interrupt()
        else:
            self.recorder.submit(
                Segment(text, turn.session_time, self.revision, self.epoch, self.segment_at)
            )
            scope = research_scope(text)
            if scope and not isinstance(self.provider, OpenAILive) and not self.ending:
                self.spawn(self.lookup(text, scope))

    async def apply_command(self, mode, frequency, revision):
        """A setting change the observer heard inside ordinary speech."""
        mode = mode if mode in MODES else None
        frequency = frequency if frequency in FREQUENCIES or frequency == "resume" else None
        if (mode or frequency) and revision == self.revision and not self.paused and not self.ending:
            await self.settings(mode, frequency)

    async def send_correction(self):
        if not isinstance(self.provider, OpenAILive) or self.paused or self.ending:
            return
        memory = self.recorder.memory()
        note = memory["active"]
        facts = []
        if note:
            facts.append(f"{note['id']} now records {note['statement']} {note['request']}")
        if memory["decision"]:
            facts.append("Latest decision: " + memory["decision"])
        if facts:
            await self.provider.append(
                "thinking", "Updated session facts. " + " ".join(facts)[:440]
            )

    async def clarify(self, question, revision):
        await asyncio.sleep(2.5)
        if (
            self.paused
            or self.ending
            or self.revision != revision
            or self.policy.open
            or self.playing
            or self.policy.frequency != "quiet"
        ):
            return
        if not isinstance(self.provider, OpenAILive):
            # Gemini cannot be handed a line to say mid-session. Keep it visible instead.
            await self.send_json(
                {"type": "hint", "message": "Open question saved · " + question[:160]}
            )
            return
        await self.grant("clarification")
        await self.provider.append(
            "commentary",
            "Ask just this one clarification if the user has finished: " + question[:300],
        )

    def latest_question(self):
        return (self.pending.strip() or self.last_user)[-400:]

    async def lookup(self, question, scope="all"):
        question = question.strip()[:300]
        if not question or self.paused or self.ending:
            return {}
        topic = self.revision
        if scope == "session" or re.search(
            r"\b(?:pending|open|unanswered|outstanding|any) questions\b|\bV\d{3,}\b|questions do you",
            question,
            re.I,
        ):
            note = re.search(r"\bV\d{3,}\b", question, re.I)
            memory = self.recorder.memory(note.group().upper() if note else "")
            if note:
                active = memory["active"]
                answer = (
                    f"{active['id']} {active['title']}. {active['statement']} {active['request']}"
                    if active
                    else "This session has no such observation."
                )
            else:
                answer = " ".join(q["id"] + " " + q["question"] for q in memory["pending"])
                answer = answer or "There are no pending questions."
            result = {"answer": answer, "references": ["Session notes"]}
        else:
            previous = next(
                (
                    r
                    for r in reversed(self.retrievals)
                    if r["topic"] == topic and r["question"] == question and r["scope"] == scope
                ),
                None,
            )
            if previous:
                return previous["result"]
            try:
                result = await research(
                    self.context, self.worker, question, self.recorder.memory(), scope
                )
            except (TimeoutError, ProviderError):
                result = {
                    "answer": "Research unavailable. Leave this unverified.",
                    "references": [],
                }
        if self.revision != topic or self.paused or self.ending:
            return {}
        item = {
            "topic": topic,
            "scope": scope,
            "question": question,
            "result": result,
            "time": self.store.elapsed_hhmmss(),
        }
        self.retrievals.append(item)
        self.store.record_event("lookup", item)
        await self.refresh()
        return result

    async def execute_tool(self, name, args):
        """The live providers advertise only read-only research and recall."""
        if self.paused or self.ending:
            return {"error": "Session unavailable"}, "SILENT"
        if name == "lookup_product":
            result = await self.lookup(args["query"], args.get("scope", "all"))
            return result or {
                "error": "Lookup expired"
            }, "WHEN_IDLE" if self.policy.open else "SILENT"
        if name == "recall_session":
            key = args.get("note_id", "").upper()
            if key and key not in self.store.notes:
                return {"error": "Unknown observation"}, "SILENT"
            return self.recorder.memory(key), "WHEN_IDLE" if self.policy.open else "SILENT"
        if name == "search_context":
            return self.context.search_context(args["query"], args.get("scope", "all")), "WHEN_IDLE"
        # Compatibility with existing saved tool requests and manual controls.
        if name in ("log_feedback_note", "update_feedback_note"):
            fields = dict(args)
            capture = fields.pop("capture_new_still", False)
            nid = fields.pop("note_id", "").upper()
            if not all(isinstance(value, str) for value in fields.values()):
                raise ValueError("Invalid note value")
            if name == "log_feedback_note":
                note, still = await self.recorder.manual(fields.pop("title"), fields)
                return {
                    "ok": True,
                    "note_id": note.note_id,
                    "still_captured": still or "",
                }, "SILENT"
            note = self.store.update_feedback_note(nid, **fields)
            if not note:
                return {"error": "Unknown observation", "ok": False}, "SILENT"
            self.recorder.active_id = nid
            self.recorder.checkpoint()
            if capture:
                image = await self.recorder.frame()
                if image:
                    self.recorder.attach(nid, image)
            await self.refresh()
            return {"ok": True, "note_id": nid}, "SILENT"
        return {"error": "Unknown tool"}, "SILENT"

    async def safe_tool(self, name, args):
        try:
            if not isinstance(args, dict):
                raise ValueError()
            return await self.execute_tool(name, args)
        except Exception:
            return {"ok": False, "error": "Invalid or unavailable tool request."}, "SILENT"

    async def _handle_interactions_event(self, conn, event):
        if not self.provider:
            self.provider = GeminiLive(self)
        await self.provider.event(conn, event)

    async def pause(self):
        if self.paused:
            return
        await self.flush_speech()
        self.recorder.keep_draft()
        self.paused = True
        self.pause_start = self.store.elapsed_hhmmss()
        self.status = "paused"
        self.epoch += 1
        self.revision += 1
        self.sharing = False
        self.recorder.invalidate()
        await self.interrupt()
        if self.recorder.jobs:
            self.store.mark_gap(
                "Privacy pause stopped pending observation work. Check the preceding transcript."
            )
            for task in tuple(self.recorder.jobs):
                task.cancel()
        await self.refresh()
        await self.stop_provider()

    def end_pause(self):
        self.store.record_excluded_segment(
            reason="Privacy pause", time_range=f"{self.pause_start}–{self.store.elapsed_hhmmss()}"
        )
        self.paused = False

    async def handle(self, data):
        kind = data["type"]
        if self.ending:
            return
        if kind == "reset_provider" and isinstance(self.provider, GeminiLive):
            await self.disconnect("Settings saved. Reconnect to continue.")
        elif kind == "pause":
            await self.pause()
        elif kind == "reconnect" and self.status in ("paused", "disconnected"):
            if self.paused:
                self.end_pause()
            await self.connect(data.get("offer", ""))
        elif kind == "disconnected":
            await self.disconnect()
        elif kind == "policy":
            await self.settings(data.get("mode"), data.get("frequency"))
        elif self.paused:
            return
        elif kind == "rtc_ready" and isinstance(self.provider, OpenAILive):
            await self.provider.connected()
        elif self.status != "connected":
            return
        elif kind == "sharing":
            self.sharing = data.get("enabled") is True
            if not self.sharing:
                self.recorder.invalidate()
            if isinstance(self.provider, OpenAILive):
                await self.provider.append(
                    "thinking",
                    "Use the newly shared screen."
                    if self.sharing
                    else "Screen sharing stopped. Earlier images are no longer current.",
                )
        elif kind == "still":
            self.recorder.receive(data)
        elif kind == "snapshot" and self.sharing:
            self.recorder.spawn(self.recorder.standalone_still())
        elif kind == "video" and self.sharing and isinstance(self.provider, GeminiLive):
            image = base64.b64decode(data["data"], validate=True)
            if len(image) < 1024 * 1024 and image.startswith(b"\xff\xd8"):
                self.latest_jpeg = image
                self.jpeg_at = time.monotonic()
                await self.provider.media(image, video=True)
        elif kind == "playback" and data.get("id") == self.permit_id:
            await self.playback(
                data["active"], data.get("interrupted", False), data.get("held") is True
            )
        elif kind == "replay":
            await self.replay()
        elif kind == "ask":
            if self.policy.invitation == "ask":
                await self.interrupt()
            else:
                await self.grant("ask")
                if isinstance(self.provider, OpenAILive):
                    await self.provider.append(
                        "thinking",
                        "The operator has invited one answer to their next spoken question. Wait for it.",
                    )
        elif kind == "lookup":
            self.spawn(self.lookup(data["query"], data.get("scope", "all")))
        elif kind == "note":
            text = data["text"].strip()[:3000]
            if text:
                self.revision += 1
                self.recorder.spawn(self.recorder.manual(text[:90], {"spoken_feedback": text}))
        elif kind == "edit":
            nid = data["id"]
            fields = {
                k: str(v)[:1200]
                for k, v in data["fields"].items()
                if k
                in {"title", "ui_location", "requested_change", "open_questions", "spoken_feedback"}
            }
            self.revision += 1
            note = self.store.update_feedback_note(nid, allow_clear=True, **fields)
            if not note:
                raise ValueError("Could not update this note.")
            self.recorder.active_id = nid
            self.recorder.correction = note.spoken_feedback
            self.recorder.checkpoint()
            self.recorder.edited[nid] = self.revision
            await self.refresh()
            await self.send_correction()
        elif kind == "rehearse" and self.protocol == "local":
            await self.fragment("User", data["text"].strip()[:3000])
            await self.flush_speech()
            self.recorder.flush()

    async def finish(self):
        if self.ending:
            return
        self.ending = True
        if self.paused:
            self.end_pause()
        self.status = "saving"
        if self.debounce:
            self.debounce.cancel()
        if not self.pending:
            self.segment_id = uuid.uuid4().hex
            self.segment_at = time.monotonic()
        await self.interrupt()
        await self.refresh()
        await self.stop_provider()
        await self.flush_speech()
        await self.recorder.drain()
        for task in tuple(self.bg_tasks):
            task.cancel()
        await asyncio.gather(*self.bg_tasks, return_exceptions=True)
        files = self.store.finish_session()
        self.save_settings()
        self.status = "finished"
        await self.refresh()
        await self.send_json({"type": "finished", "files": files})
