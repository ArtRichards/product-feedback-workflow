"""Serialise changes to evidence while the session and capture continue independently."""

from __future__ import annotations

import asyncio
import base64
import binascii
import re
import time
import uuid
from collections import deque
from dataclasses import dataclass

from live_store import format_hhmmss

from .files import write_json
from .policy import aside_to_interviewer
from .workers import ProviderError, observe, verbatim


@dataclass(frozen=True)
class Frame:
    data: bytes
    captured_at: str


@dataclass(frozen=True)
class Segment:
    text: str
    source_time: str
    revision: int
    epoch: int
    started: float = 0.0
    policy_revision: int = 0
    binding: dict | None = None


class Recorder:
    """One writer for note revisions. Never wait for a frame in the socket reader."""

    def __init__(self, session, send_stills: bool):
        self.session = session
        self.store = session.store
        self.send_stills = send_stills
        self.focus = ""
        self.active_id = ""
        self.correction = ""
        self.frames: dict[str, asyncio.Future] = {}
        self.jobs: set[asyncio.Task] = set()
        self.writer = asyncio.Lock()
        self.edited: dict[str, int] = {}
        # A thought often spans several pauses. Collect its fragments before extracting
        # notes: briefly after a finished sentence, longer after a trailing one.
        self.delays = (2.0, 10.0)
        self.draft: list[tuple[Segment, asyncio.Task[Frame | None]]] = []
        self.timer: asyncio.TimerHandle | None = None
        self.earlier: deque[str] = deque(maxlen=3)
        self.memory_file = self.store.output_dir / "working-memory.json"
        self.checkpoint()

    def memory(self, note_id=""):
        store = self.store
        note = store.notes.get(note_id or self.active_id)
        questions = [
            {"id": n.note_id, "question": n.open_questions[:130]}
            for n in reversed(list(store.notes.values()))
            if n.open_questions
        ]
        memory = {
            "focus": self.focus[:150],
            "active": {
                "id": note.note_id,
                "title": note.title[:100],
                "view": note.ui_location[:100],
                "request": note.requested_change[:150],
                "statement": note.spoken_feedback[:160],
            }
            if note
            else None,
            "last_correction": self.correction[:140],
            "decision": store.decisions[-1].decision[:130] if store.decisions else "",
            "pending": questions[:2],
        }
        return memory

    def checkpoint(self):
        write_json(self.memory_file, self.memory())

    def spawn(self, coro):
        task = asyncio.create_task(coro)
        self.jobs.add(task)

        def done(finished):
            self.jobs.discard(finished)
            if not finished.cancelled() and finished.exception():
                self.store.mark_gap("A recording task failed. Review the transcript.")
                self.session.spawn(
                    self.session.notice("A note could not be saved. Check the transcript.")
                )

        task.add_done_callback(done)
        return task

    def invalidate(self):
        for future in self.frames.values():
            if not future.done():
                future.set_result(None)
        self.session.latest_jpeg = None

    def receive(self, data: dict):
        future = self.frames.get(data.get("request_id"))
        if not future or future.done():
            return
        try:
            raw = base64.b64decode(data.get("data") or "", validate=True)
        except (ValueError, TypeError, binascii.Error):
            raw = b""
        future.set_result(
            Frame(raw, self.store.elapsed_hhmmss())
            if raw.startswith(b"\x89PNG\r\n\x1a\n")
            else None
        )

    async def frame(self) -> Frame | None:
        session = self.session
        if session.paused or session.ending:
            return None
        if session.sharing and session.browser_ws:
            key = uuid.uuid4().hex
            future = asyncio.get_running_loop().create_future()
            self.frames[key] = future
            try:
                await session.send_json({"type": "capture", "request_id": key})
                return await asyncio.wait_for(future, timeout=2.5)
            except asyncio.TimeoutError:
                return None
            finally:
                self.frames.pop(key, None)
        if session.latest_jpeg and time.monotonic() - session.jpeg_at < 2:
            return Frame(
                session.latest_jpeg, format_hhmmss(session.jpeg_at - self.store.started_monotonic)
            )
        return None

    def attach(self, note_id: str, image: Frame):
        name = self.store.save_still(
            image.data,
            captured_at=image.captured_at,
            label=note_id,
            ext="png" if image.data.startswith(b"\x89PNG") else "jpg",
        )
        self.store.update_feedback_note(note_id, still_filename=name)
        return name

    async def manual(self, title: str, fields: dict, capture=True):
        note = self.store.log_feedback_note(title=title, **fields)
        self.active_id = note.note_id
        self.checkpoint()
        self.session.observed(note, self.session.binding())
        await self.session.refresh()
        image = await self.frame() if capture else None
        filename = self.attach(note.note_id, image) if image else None
        if image:
            await self.session.refresh()
        return note, filename

    async def standalone_still(self):
        image = await self.frame()
        if image:
            name = self.store.save_still(
                image.data, label="manual", ext="png", captured_at=image.captured_at
            )
            await self.session.send_json({"type": "still", "filename": name})
        else:
            await self.session.notice("No still captured. Check that sharing is active.")

    def continuing(self):
        # The first new word matters, even before the next transcript settles.
        if self.timer:
            self.timer.cancel()
            self.timer = None

    def submit(self, segment: Segment):
        self.continuing()
        # Sample each part now, rather than after a potentially slow worker.
        self.draft.append((segment, asyncio.create_task(self.frame())))
        text = segment.text.rstrip()
        finished = text.endswith((".", "!", "?")) and not text.endswith(("...", "…"))
        if len(self.draft) >= 4 or sum(len(part.text) for part, _ in self.draft) > 1500:
            self.flush()
            return
        self.timer = asyncio.get_running_loop().call_later(
            self.delays[0 if finished else 1], self.flush
        )

    def flush(self, *, verbatim_only=False):
        self.continuing()
        if not self.draft:
            return
        draft, self.draft = self.draft, []
        parts = [part for part, _ in draft]
        captures = [task for _, task in draft]
        thought = Segment(
            " ".join(part.text for part in parts),
            parts[0].source_time,
            parts[-1].revision,
            parts[-1].epoch,
            parts[0].started,
            parts[0].policy_revision,
            parts[0].binding,
        )
        if verbatim_only or len(self.jobs) >= 12:
            for task in captures:
                task.cancel()
            if not verbatim_only:
                self.store.mark_gap("Observer queue full. Kept the original words.")
                self.session.spawn(self.session.refresh())
            self.apply(verbatim(thought.text), thought, parts, {})
            return
        self.spawn(self.process(thought, parts, captures))

    async def process(self, segment: Segment, parts: list[Segment], captures: list[asyncio.Task]):
        try:
            async with self.writer:
                frames = {
                    number: frame
                    for number, frame in enumerate(await asyncio.gather(*captures), 1)
                    if frame is not None
                }
                session = self.session
                if session.paused or segment.epoch != session.epoch:
                    return
                match = re.search(r"\bV\d{3,}\b", segment.text, re.I)
                memory = self.memory(match.group().upper() if match else "")
                memory["recent_notes"] = [
                    [nid, self.store.notes[nid].title[:80]] for nid in self.store.note_order[-6:]
                ]
                if session.last_played:
                    memory["last_interviewer_utterance"] = session.last_played[:250]
                if self.earlier:
                    memory["earlier_speech"] = list(self.earlier)
                self.earlier.append(segment.text[-300:])
                if session.worker is None and aside_to_interviewer(segment.text):
                    return
                try:
                    result = await observe(
                        session.worker,
                        segment.text,
                        memory,
                        {n: frame.data for n, frame in frames.items()}
                        if self.send_stills
                        else None,
                        session.brief,
                        [
                            {"part": n, "time": part.source_time, "text": part.text}
                            for n, part in enumerate(parts, 1)
                        ],
                    )
                except (TimeoutError, RuntimeError) as exc:
                    result = verbatim(segment.text)
                    self.store.mark_gap(
                        "Observer unavailable. Saved the transcript segment as a note."
                    )
                    detail = str(exc) if isinstance(exc, ProviderError) else "Observer unavailable."
                    await session.notice(detail + " Keeping your words as notes.")
                if session.paused or segment.epoch != session.epoch:
                    return
                self.apply(result, segment, parts, frames)
                await session.refresh()
                if not session.can_respond(segment):
                    return
                await session.apply_command(result.get("mode"), result.get("frequency"), segment)
                if not session.can_respond(segment):
                    return
                if result.get("addressed") is True:
                    await session.release(segment.started)
                if result.get("decision") or any(
                    row.get("note_id") for row in result["observations"]
                ):
                    await session.send_correction()
                if (
                    result.get("clarify") is True
                    and self.active_id
                    and segment.text.endswith((".", "!", "?"))
                ):
                    question = self.store.notes[self.active_id].open_questions
                    if question:
                        session.spawn(session.clarify(question, segment))
        finally:
            for task in captures:
                if not task.done():
                    task.cancel()

    def apply(self, result: dict, segment: Segment, parts: list[Segment], frames: dict[int, Frame]):
        focus = result.get("focus")
        if isinstance(focus, str) and focus.strip():
            self.focus = focus.strip()[:160]
        filenames = {}
        for row in result["observations"]:
            row = row.copy()
            # A local verbatim note covers the entire thought. For distinct
            # findings, an ambiguous reference must never borrow another frame.
            whole = "source_part" not in row
            source = row.pop("source_part", None)
            evidence = parts[source - 1] if source else segment
            target = row.pop("note_id", "")
            if target and self.edited.get(target, -1) > segment.revision:
                self.store.mark_gap(
                    f"Kept your edit to {target} instead of a late observer revision."
                )
                continue
            if target and target not in self.store.notes:
                self.store.mark_gap(
                    f"Could not identify the previous note for {segment.source_time}."
                )
            if target in self.store.notes:
                self.store.update_feedback_note(target, **row)
                self.active_id = target
                self.correction = segment.text[:180]
            else:
                row["spoken_feedback"] = row.get("spoken_feedback") or evidence.text
                row["title"] = row.get("title") or evidence.text[:90]
                note = self.store.log_feedback_note(**row, source_time=evidence.source_time)
                self.active_id = note.note_id
            for number, image in frames.items():
                if not whole and number != source:
                    continue
                if number not in filenames:
                    filenames[number] = self.attach(self.active_id, image)
                else:
                    self.store.update_feedback_note(
                        self.active_id, still_filename=filenames[number]
                    )
            self.session.observed(self.store.notes[self.active_id], evidence.binding)
        choice = result.get("decision")
        if isinstance(choice, str) and choice.strip():
            self.store.record_decision(
                topic=self.focus or "Product decision",
                decision=choice.strip()[:900],
                related_note_id=self.active_id,
                source_time=segment.source_time,
            )
        self.checkpoint()

    async def drain(self):
        self.flush()
        self.invalidate()
        if self.jobs:
            _, pending = await asyncio.wait(list(self.jobs), timeout=23)
            if pending:
                for job in pending:
                    job.cancel()
                await asyncio.gather(*pending, return_exceptions=True)
                self.store.mark_gap(
                    "Some notes could not finish before shutdown. See the saved transcript."
                )
        self.checkpoint()
