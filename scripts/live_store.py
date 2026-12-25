"""Session storage, full-res still persistence, and Prompt-0-compatible Markdown
exporter for live product-feedback interview sessions.

Pure Python standard library so offline tests run without external packages.
"""

from __future__ import annotations

import datetime as dt
import json
import re
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from live.files import write_json, write_private
from live.history import events, read

SAFE_FILENAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,120}$")


def format_hhmmss(seconds: float) -> str:
    total = max(0, int(round(seconds)))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}"


def _utc_now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass
class FeedbackNote:
    note_id: str
    session_time: str
    utc_time: str
    title: str
    ui_location: str = ""
    observed_evidence: str = ""
    spoken_feedback: str = ""
    current_behavior: str = ""
    requested_change: str = ""
    target_placement: str = ""
    category: str = ""
    priority_hint: str = ""
    related_ticket_id: str = ""
    milestone_status: str = ""
    promise_touched: str = ""
    open_questions: str = ""
    stills: list[str] = field(default_factory=list)
    updated_at: str = ""


@dataclass
class RecordedDecision:
    decision_id: str
    session_time: str
    utc_time: str
    topic: str
    decision: str
    rationale: str = ""
    related_note_id: str = ""
    related_ticket_id: str = ""


@dataclass
class ExcludedSegment:
    session_time: str
    utc_time: str
    reason: str
    time_range: str = ""


@dataclass
class TranscriptTurn:
    session_time: str
    utc_time: str
    speaker: str  # "User" | "Interviewer"
    text: str


class LiveSessionStore:
    """Persists live feedback notes, decisions, transcripts, and stills on disk."""

    def __init__(
        self,
        output_dir: Path,
        *,
        product: str,
        model: str,
        context_stats: dict[str, Any] | None = None,
        allow_existing: bool = False,
        _resume: bool = False,
    ) -> None:
        self.output_dir = output_dir.expanduser().resolve()
        self.frames_dir = self.output_dir / "frames"
        self.observations_path = self.output_dir / "live-observations.md"
        self.transcript_path = self.output_dir / "live-transcript.md"
        self.events_path = self.output_dir / "live-events.jsonl"
        self.notes_json_path = self.output_dir / "live-notes.json"

        # A caller may use an existing directory, never overwrite a prior interview.
        if self.frames_dir.is_symlink() or (
            not _resume
            and any(
                p.exists() or p.is_symlink()
                for p in (
                    self.observations_path,
                    self.events_path,
                    self.notes_json_path,
                    self.transcript_path,
                    self.output_dir / "session.json",
                )
            )
        ):
            raise FileExistsError(
                f"Output directory already contains session artifacts: {self.output_dir}. "
                "Choose a new --output-dir."
            )

        self.output_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.frames_dir.mkdir(mode=0o700, parents=True, exist_ok=True)

        self.product = product
        self.model = model
        self.context_stats = context_stats or {}
        self.started_monotonic = time.monotonic()
        self.started_utc = _utc_now_iso()
        self.ended_utc: str | None = None

        self.notes: dict[str, FeedbackNote] = {}
        self.note_order: list[str] = []
        self.decisions: list[RecordedDecision] = []
        self.excluded_segments: list[ExcludedSegment] = []
        self.transcript: list[TranscriptTurn] = []
        self._still_counter = 0
        self.limitations: list[str] = []
        self._finished: dict[str, str] | None = None
        self._last_segment = None
        if _resume:
            self._restore()
            return
        self.events_path.touch(mode=0o600, exist_ok=False)

        self.record_event(
            "session_started",
            {
                "product": self.product,
                "model": self.model,
                "started_utc": self.started_utc,
                "context_stats": self.context_stats,
            },
        )
        self.flush_markdown()

    @classmethod
    def reopen(
        cls, directory: Path, *, product: str, model: str, context_stats: dict
    ) -> LiveSessionStore:
        """Only for a workspace-checked session with an exclusive writer lease."""
        if directory.is_symlink() or not directory.is_dir():
            raise ValueError("Missing or unavailable session.")
        return cls(
            directory, product=product, model=model, context_stats=context_stats, _resume=True
        )

    def _restore(self):
        state = read(self.notes_json_path)
        if not state or state.get("product") != self.product or not self.events_path.is_file():
            raise ValueError("The previous interview is incomplete or belongs to another product.")
        self.started_utc = state["started_utc"]
        self.ended_utc = state.get("ended_utc")
        # Replay persisted evidence. A crash can leave a newer event than the
        # last rendered Markdown or JSON snapshot.
        elapsed = state.get("elapsed", "00:00:00")
        for event in events(self.events_path):
            payload = event.get("payload", {})
            kind = event.get("event_type")
            stamp = event.get("session_time", elapsed)
            elapsed = max(elapsed, stamp)
            if kind == "transcript":
                self._add_turn(
                    payload["speaker"],
                    payload["text"],
                    payload.get("segment"),
                    payload.get("source_time") or stamp,
                    event["utc_time"],
                )
            elif kind == "note_logged":
                note = FeedbackNote(**payload)
                self.notes[note.note_id] = note
            elif kind == "note_updated" and payload["note_id"] in self.notes:
                note = self.notes[payload["note_id"]]
                for key, value in payload["changes"].items():
                    if key == "still_added":
                        note.stills.append(value)
                    elif key in FeedbackNote.__dataclass_fields__ and key not in {
                        "note_id",
                        "stills",
                    }:
                        setattr(note, key, value)
                note.updated_at = stamp
            elif kind == "decision_recorded":
                self.decisions.append(RecordedDecision(**payload))
            elif kind == "segment_excluded":
                self.excluded_segments.append(ExcludedSegment(**payload))
            elif kind == "coverage_gap":
                self.limitations.append(f"[{stamp}] {payload['reason']}")
        for item in state.get("notes", []):
            self.notes.setdefault(item["note_id"], FeedbackNote(**item))
        self.note_order = list(self.notes)
        self._last_segment = object()
        if self.events_path.is_symlink():
            raise ValueError("Invalid event stream.")
        with self.events_path.open("rb+") as f:
            if f.seek(0, 2):
                f.seek(-1, 2)
                if f.read(1) != b"\n":
                    f.write(b"\n")
                    self.limitations.append("An interrupted event may be incomplete.")
        # Include orphan frames left by a crash, never overwrite a prior still.
        self._still_counter = max(
            (
                int(m[1])
                for p in self.frames_dir.iterdir()
                if (m := re.search(r"_(\d+)\.(?:jpg|png)$", p.name))
            ),
            default=0,
        )
        h, m, s = map(int, elapsed.split(":"))
        self.started_monotonic = time.monotonic() - (h * 3600 + m * 60 + s)

    def elapsed_hhmmss(self) -> str:
        return format_hhmmss(time.monotonic() - self.started_monotonic)

    def record_event(self, event_type: str, payload: dict[str, Any]) -> None:
        record = {
            "event_type": event_type,
            "session_time": self.elapsed_hhmmss(),
            "utc_time": _utc_now_iso(),
            "payload": payload,
        }
        with self.events_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")

    def save_still(
        self,
        image_bytes: bytes,
        *,
        label: str = "still",
        ext: str = "png",
        captured_at: str = "",
    ) -> str | None:
        if not image_bytes:
            return None
        safe_ext = "jpg" if ext.lower() in ("jpg", "jpeg") else "png"
        safe_label = re.sub(r"[^A-Za-z0-9_-]+", "-", label).strip("-") or "still"
        self._still_counter += 1
        captured_at = captured_at or self.elapsed_hhmmss()
        stamp = captured_at.replace(":", "-")
        filename = f"{safe_label}_{stamp}_{self._still_counter:02d}.{safe_ext}"
        if not SAFE_FILENAME_RE.match(filename):
            filename = f"still_{stamp}_{self._still_counter:02d}.{safe_ext}"
        target = self.frames_dir / filename
        write_private(target, image_bytes)
        self.record_event(
            "still_saved",
            {"filename": filename, "bytes": len(image_bytes), "captured_at": captured_at},
        )
        return filename

    def resolve_frame_path(self, filename: str) -> Path | None:
        if not SAFE_FILENAME_RE.match(filename or ""):
            return None
        candidate = (self.frames_dir / filename).resolve()
        try:
            candidate.relative_to(self.frames_dir.resolve())
        except ValueError:
            return None
        return candidate if candidate.is_file() else None

    def log_feedback_note(
        self,
        *,
        title: str,
        ui_location: str = "",
        observed_evidence: str = "",
        spoken_feedback: str = "",
        current_behavior: str = "",
        requested_change: str = "",
        target_placement: str = "",
        category: str = "",
        priority_hint: str = "",
        related_ticket_id: str = "",
        milestone_status: str = "",
        promise_touched: str = "",
        open_questions: str = "",
        still_filename: str | None = None,
        source_time: str = "",
    ) -> FeedbackNote:
        note_num = max((int(n[1:]) for n in self.note_order), default=0) + 1
        note_id = f"V{note_num:03d}"
        note = FeedbackNote(
            note_id=note_id,
            session_time=source_time or self.elapsed_hhmmss(),
            utc_time=_utc_now_iso(),
            title=(title or "Untitled observation").strip(),
            ui_location=(ui_location or "").strip(),
            observed_evidence=(observed_evidence or "").strip(),
            spoken_feedback=(spoken_feedback or "").strip(),
            current_behavior=(current_behavior or "").strip(),
            requested_change=(requested_change or "").strip(),
            target_placement=(target_placement or "").strip(),
            category=(category or "").strip(),
            priority_hint=(priority_hint or "").strip(),
            related_ticket_id=(related_ticket_id or "").strip().upper(),
            milestone_status=(milestone_status or "").strip(),
            promise_touched=(promise_touched or "").strip(),
            open_questions=(open_questions or "").strip(),
            stills=[still_filename] if still_filename else [],
        )
        self.notes[note_id] = note
        self.note_order.append(note_id)
        self.record_event("note_logged", asdict(note))
        self.flush_markdown()
        return note

    def update_feedback_note(
        self,
        note_id: str,
        *,
        still_filename: str | None = None,
        allow_clear: bool = False,
        **updates: Any,
    ) -> FeedbackNote | None:
        norm = (note_id or "").strip().upper()
        note = self.notes.get(norm)
        if note is None:
            return None

        editable_fields = {
            "title",
            "ui_location",
            "observed_evidence",
            "spoken_feedback",
            "current_behavior",
            "requested_change",
            "target_placement",
            "category",
            "priority_hint",
            "related_ticket_id",
            "milestone_status",
            "promise_touched",
            "open_questions",
        }
        changed: dict[str, Any] = {}
        for key, val in updates.items():
            if key in editable_fields and val is not None:
                cleaned = str(val).strip()
                if key == "related_ticket_id":
                    cleaned = cleaned.upper()
                if cleaned or key == "open_questions" or (allow_clear and key != "title"):
                    setattr(note, key, cleaned)
                    changed[key] = cleaned

        if still_filename and still_filename not in note.stills:
            note.stills.append(still_filename)
            changed["still_added"] = still_filename

        note.updated_at = self.elapsed_hhmmss()
        self.record_event("note_updated", {"note_id": norm, "changes": changed})
        self.flush_markdown()
        return note

    def record_decision(
        self,
        *,
        topic: str,
        decision: str,
        rationale: str = "",
        related_note_id: str = "",
        related_ticket_id: str = "",
        source_time: str = "",
    ) -> RecordedDecision:
        dec = RecordedDecision(
            decision_id=f"D{len(self.decisions) + 1:03d}",
            session_time=source_time or self.elapsed_hhmmss(),
            utc_time=_utc_now_iso(),
            topic=(topic or "Decision").strip(),
            decision=(decision or "").strip(),
            rationale=(rationale or "").strip(),
            related_note_id=(related_note_id or "").strip().upper(),
            related_ticket_id=(related_ticket_id or "").strip().upper(),
        )
        self.decisions.append(dec)
        self.record_event("decision_recorded", asdict(dec))
        self.flush_markdown()
        return dec

    def record_excluded_segment(
        self,
        *,
        reason: str,
        time_range: str = "",
    ) -> ExcludedSegment:
        seg = ExcludedSegment(
            session_time=self.elapsed_hhmmss(),
            utc_time=_utc_now_iso(),
            reason=(reason or "Off-product / private segment").strip(),
            time_range=(time_range or self.elapsed_hhmmss()).strip(),
        )
        self.excluded_segments.append(seg)
        self.record_event("segment_excluded", asdict(seg))
        self.flush_markdown()
        return seg

    def mark_gap(self, message: str) -> None:
        self.limitations.append(f"[{self.elapsed_hhmmss()}] {message}")
        self.record_event("coverage_gap", {"reason": message})
        self.flush_markdown()

    def append_transcript(
        self, speaker: str, text: str, *, segment: str | None = None, source_time: str = ""
    ) -> TranscriptTurn | None:
        cleaned = (text or "").strip()
        if not cleaned:
            return None
        turn = self._add_turn(
            speaker, cleaned, segment, source_time or self.elapsed_hhmmss(), _utc_now_iso()
        )
        self.record_event(
            "transcript",
            {
                "speaker": speaker,
                "segment": segment,
                "text": cleaned,
                "source_time": turn.session_time,
            },
        )
        self._write_transcript_markdown()
        return turn

    def _add_turn(self, speaker, cleaned, segment, source_time, utc_time):
        # Merge incremental chunks from the same speaker into one readable turn
        if (
            self.transcript
            and self.transcript[-1].speaker == speaker
            and segment == self._last_segment
        ):
            prev = self.transcript[-1].text
            sep = "" if (cleaned[0] in ".,!?;:'\")" or prev.endswith((" ", "-"))) else " "
            self.transcript[-1].text = f"{prev}{sep}{cleaned}"
            turn = self.transcript[-1]
        else:
            turn = TranscriptTurn(
                session_time=source_time,
                utc_time=utc_time,
                speaker=speaker,
                text=cleaned,
            )
            self.transcript.append(turn)
        self._last_segment = segment
        return turn

    def finish_session(self) -> dict[str, str]:
        if self._finished is not None:
            return self._finished
        self.ended_utc = _utc_now_iso()
        self.record_event(
            "session_finished",
            {
                "ended_utc": self.ended_utc,
                "duration": self.elapsed_hhmmss(),
                "notes_count": len(self.note_order),
                "decisions_count": len(self.decisions),
            },
        )
        self.flush_markdown()
        self._write_transcript_markdown()
        self._finished = {
            "observations": str(self.observations_path),
            "transcript": str(self.transcript_path),
            "notes_json": str(self.notes_json_path),
            "events_jsonl": str(self.events_path),
            "frames_dir": str(self.frames_dir),
        }
        return self._finished

    def snapshot_state(self) -> dict[str, Any]:
        return {
            "product": self.product,
            "model": self.model,
            "started_utc": self.started_utc,
            "elapsed": self.elapsed_hhmmss(),
            "ended_utc": self.ended_utc,
            "limitations": self.limitations,
            "output_dir": str(self.output_dir),
            "context_stats": self.context_stats,
            "notes": [asdict(self.notes[nid]) for nid in self.note_order],
            "decisions": [asdict(d) for d in self.decisions],
            "excluded_segments": [asdict(s) for s in self.excluded_segments],
        }

    def flush_markdown(self) -> None:
        write_json(self.notes_json_path, self.snapshot_state())
        write_private(self.observations_path, self.render_observations_markdown())

    def _write_transcript_markdown(self) -> None:
        lines = [
            f"# Live Feedback Transcript — {self.product}",
            "",
            f"- Session started (UTC): `{self.started_utc}`",
            f"- Model: `{self.model}`",
            "- Note: Machine transcripts and typed input may contain errors. "
            "Interviewer timing is approximate and playback may be partial.",
            "",
            "---",
            "",
        ]
        for turn in self.transcript:
            lines.append(f"**[{turn.session_time}] {turn.speaker}:** {turn.text}")
            lines.append("")
        write_private(self.transcript_path, "\n".join(lines))

    def render_observations_markdown(self) -> str:
        lines: list[str] = [
            f"# Live Product-Feedback Source Observations — {self.product}",
            "",
            "## 1. COVERAGE AND LIMITATIONS",
            "",
            f"- Product: {self.product}",
            f"- Source modality: Live interactive voice + screen-share session (`{self.model}`)",
            f"- Session started (UTC): `{self.started_utc}`",
            f"- Session ended (UTC): `{self.ended_utc or 'in progress'}`",
            f"- Session duration: `{self.elapsed_hhmmss()}` (session-relative `HH:MM:SS` clock)",
            f"- Product context loaded: {self.context_stats.get('documents_total', 0)} docs, "
            f"{self.context_stats.get('milestones_indexed', 0)} milestones, "
            f"{self.context_stats.get('tickets_indexed', 0)} tickets",
            "- Screen sampling can miss transitions. Check attached stills for readable labels. "
            "Claims without a frame may be from speech alone.",
            *(f"- {gap}" for gap in self.limitations),
            "- Companion transcript: [`live-transcript.md`](live-transcript.md)",
        ]
        if self.excluded_segments:
            lines.append("- Excluded segments:")
            for seg in self.excluded_segments:
                lines.append(f"  - `{seg.time_range}` — {seg.reason}")
        else:
            lines.append("- Excluded segments: None recorded.")

        lines.extend(["", "## 2. DECISIONS RECORDED", ""])
        if self.decisions:
            for d in self.decisions:
                refs = ", ".join(x for x in (d.related_note_id, d.related_ticket_id) if x)
                ref_str = f" ({refs})" if refs else ""
                lines.append(
                    f"- **{d.decision_id}** `[{d.session_time}]` **{d.topic}**{ref_str}: {d.decision}"
                )
                if d.rationale:
                    lines.append(f"  - Rationale: {d.rationale}")
        else:
            lines.append("No explicit owner decisions were recorded during the live session.")

        lines.extend(["", "## 3. FEEDBACK OBSERVATIONS", ""])
        if not self.note_order:
            lines.append("No feedback observations have been logged yet.")
        else:
            for nid in self.note_order:
                n = self.notes[nid]
                lines.append(f"### {n.note_id} — {n.title}")
                lines.append("")
                updated = f" (updated `{n.updated_at}`)" if n.updated_at else ""
                lines.append(f"- Source time: `{n.session_time}`{updated}")
                if n.category or n.priority_hint:
                    meta = " | ".join(x for x in (n.category, n.priority_hint) if x)
                    lines.append(f"- Category / priority hint: {meta}")
                if n.related_ticket_id:
                    lines.append(f"- Related existing ticket: `{n.related_ticket_id}`")
                if n.milestone_status:
                    lines.append(f"- Milestone / build status: {n.milestone_status}")
                if n.promise_touched:
                    lines.append(f"- Product promise touched: {n.promise_touched}")
                lines.append(f"- Spoken feedback: {n.spoken_feedback or 'Not recorded.'}")
                lines.append(f"- Visible evidence: {n.observed_evidence or 'Not recorded.'}")
                lines.append(f"- Existing UI location: {n.ui_location or 'Not established.'}")
                lines.append(f"- Current behavior: {n.current_behavior or 'Not recorded.'}")
                lines.append(f"- Requested fix/feature: {n.requested_change or 'Not specified.'}")
                lines.append(f"- Target placement/scope: {n.target_placement or 'Not specified.'}")
                lines.append(f"- Open questions: {n.open_questions or 'None.'}")
                if not n.stills:
                    lines.append("- No screenshot attached.")
                if n.stills:
                    links = ", ".join(f"[`{fn}`](frames/{fn})" for fn in n.stills)
                    lines.append(f"- Captured stills: {links}")
                lines.append("")

        lines.extend(["## 4. OPEN QUESTIONS SUMMARY", ""])
        open_qs = [
            (self.notes[nid].note_id, self.notes[nid].open_questions)
            for nid in self.note_order
            if self.notes[nid].open_questions
        ]
        if open_qs:
            for nid, q in open_qs:
                lines.append(f"- **{nid}:** {q}")
        else:
            lines.append("No unresolved open questions logged on observations.")
        lines.append("")
        return "\n".join(lines)
