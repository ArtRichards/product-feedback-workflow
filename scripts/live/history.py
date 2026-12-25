"""Private session discovery, single-writer leases, checkpoints and revision comparisons."""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
import shutil
import uuid
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

SESSION_NAME = re.compile(r"live-[a-zA-Z0-9][a-zA-Z0-9_.-]{0,110}")
TERMINAL = {"finished", "stopped", "interrupted"}
SNAPSHOT = (
    "session.json",
    "live-notes.json",
    "live-observations.md",
    "live-transcript.md",
    "working-memory.json",
    "investigations.json",
    "run.json",
)


def utc():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def read(path: Path, default=None):
    if path.is_symlink():
        raise ValueError("A session file was replaced with a link.")
    if not path.is_file():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def events(path: Path):
    """The last event can be torn by a crash. Never join it to the next message."""
    if path.is_file() and not path.is_symlink():
        with path.open(encoding="utf-8", errors="replace") as stream:
            for line in stream:
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if isinstance(row, dict):
                    yield row


def append(path: Path, event: dict, *, durable=False):
    data = json.dumps(event, ensure_ascii=False, allow_nan=False, separators=(",", ":")) + "\n"
    fd = os.open(path, os.O_APPEND | os.O_CREAT | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "ab") as stream:
        stream.write(data.encode())
        if durable:
            stream.flush()
            os.fsync(stream.fileno())


class Lease:
    """One local writer per session. A process crash releases the lock."""

    def __init__(self, path: Path):
        self.fd = os.open(path / ".owner", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        try:
            fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            self.close()
            raise ValueError(
                "Session already running. Inspect its activity or stop it first."
            ) from None

    def close(self):
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None


def owned(directory: Path) -> bool:
    if not (directory / ".owner").is_file():
        return False
    try:
        Lease(directory).close()
    except ValueError:
        return True
    return False


def checkpoint(directory: Path):
    """Keep earlier derived files by value. Event and activity streams are append-only."""
    folder = directory / "checkpoints"
    if folder.is_symlink():
        raise ValueError("Invalid checkpoint directory.")
    target = folder / (datetime.now().strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:8])
    folder.mkdir(mode=0o700, exist_ok=True)
    target.mkdir(mode=0o700)
    for name in SNAPSHOT:
        path = directory / name
        if path.is_file() and not path.is_symlink():
            shutil.copyfile(path, target / name)
            (target / name).chmod(0o600)
    return target.name


def source_versions(index):
    """Use content, not modification dates, to compare the sources actually indexed."""
    grouped = {}
    for key, doc in index.documents.items():
        grouped.setdefault(doc.scope, []).append(
            (key, hashlib.sha256(doc.text.encode()).hexdigest())
        )
    return {
        scope: {
            "count": len(rows),
            "digest": hashlib.sha256(json.dumps(sorted(rows)).encode()).hexdigest(),
            "files": {name.partition(":")[2]: value for name, value in rows},
        }
        for scope, rows in grouped.items()
    }


def changed_sources(previous, now):
    changes = []
    for key in sorted(previous.keys() | now.keys()):
        if key not in previous:
            changes.append(f"{key} newly selected")
        elif key not in now:
            changes.append(f"{key} no longer selected")
        elif previous[key]["digest"] != now[key]["digest"]:
            changes.append(
                f"{key} changed ({previous[key]['count']} → {now[key]['count']} sources)"
            )
            if "files" in previous[key]:
                older, newer = previous[key]["files"], now[key]["files"]
                for label, files in (
                    ("Added", newer.keys() - older.keys()),
                    ("Removed", older.keys() - newer.keys()),
                    ("Edited", {p for p in older.keys() & newer.keys() if older[p] != newer[p]}),
                ):
                    if files:
                        names = ", ".join(sorted(files)[:4])
                        suffix = f" and {len(files) - 4} more" if len(files) > 4 else ""
                        changes.append(f"{label} {names}{suffix}")
    return changes


def summary(directory: Path):
    state = read(directory / "run.json", {})
    info = read(directory / "session.json", {})
    notes = read(directory / "live-notes.json", {})
    jobs = read(directory / "investigations.json", {}).get("jobs", [])
    running = owned(directory)
    status = state.get("status", "finished" if info.get("ended_utc") else "interrupted")
    if not running and status not in TERMINAL:
        status = "interrupted"
    return {
        "id": directory.name,
        "product": info.get("product", notes.get("product")),
        "started": info.get("started_utc", notes.get("started_utc")),
        "updated": state.get("updated", info.get("ended_utc") or info.get("started_utc", "")),
        "profile": state.get("profile", "general"),
        "objective": state.get("objective", ""),
        "build": state.get("build", ""),
        "parent": state.get("parent"),
        "status": status,
        "running": running,
        "model": info.get("model", ""),
        "text_model": info.get("text_model", ""),
        "mode": info.get("mode", "feedback"),
        "frequency": info.get("frequency", "quiet"),
        "scopes": info.get("scopes", []),
        "visual": info.get("send_stills", False),
        "notes": len(notes.get("notes", [])),
        "decisions": len(notes.get("decisions", [])),
        "jobs": dict(Counter(j["status"] for j in jobs)),
        "submissions": sum(len(j.get("operations", [])) for j in jobs),
        "open": sum(bool(n.get("open_questions")) for n in notes.get("notes", [])),
        "report": state.get("report"),
        "provider": state.get("provider"),
        "text_provider": info.get("text_provider"),
        "settings": state.get("settings", {}),
        "state_changes": state.get("changes", []),
        "chapter": state.get("chapter", 1),
        "stop": state.get("stop"),
        "outstanding": state.get("outstanding", []),
    }


def details(directory: Path):
    info = read(directory / "session.json", {})
    notes = read(directory / "live-notes.json", {})
    jobs = read(directory / "investigations.json", {}).get("jobs", [])
    return {
        **summary(directory),
        "briefs": info.get("briefs", {}),
        "observations": notes.get("notes", []),
        "choices": notes.get("decisions", []),
        "questions": [
            n["open_questions"] for n in notes.get("notes", []) if n.get("open_questions")
        ],
        "limitations": notes.get("limitations", []),
        "investigations": [public_job(j) for j in jobs],
        "activity": list(events(directory / "activity.jsonl"))[-200:],
        "reports": report_names(directory),
    }


def public_job(job):
    return {
        k: v for k, v in job.items() if k not in {"memory", "recent_speech", "operations", "briefs"}
    }


def job_detail(directory, identifier):
    if not isinstance(identifier, str) or not re.fullmatch(r"I[0-9]{4,10}", identifier):
        raise ValueError("Choose an investigation.")
    jobs = read(directory / "investigations.json", {}).get("jobs", [])
    job = next((j for j in jobs if j["id"] == identifier), None)
    if not job:
        raise ValueError("Unknown investigation.")
    root = directory / "investigations"
    if root.is_symlink() or (root / identifier).is_symlink():
        raise ValueError("Invalid evidence directory.")
    return {
        "job": public_job(job),
        "operations": job.get("operations", []),
        "activity": [e for e in events(directory / "activity.jsonl") if e.get("job") == identifier],
        "evidence": list(events(root / identifier / "evidence.jsonl")),
    }


def report_names(directory):
    root = directory / "reports"
    if not root.is_dir() or root.is_symlink():
        return []
    return sorted(
        p.name
        for p in root.iterdir()
        if re.fullmatch(r"report-v[0-9]+\.md", p.name) and not p.is_symlink() and p.is_file()
    )


def continuation(directory):
    notes = read(directory / "live-notes.json", {})
    jobs = read(directory / "investigations.json", {}).get("jobs", [])
    return {
        "session": directory.name,
        "decisions": [d["decision"][:250] for d in notes.get("decisions", [])[-4:]],
        "recent_notes": [[n["note_id"], n["title"][:130]] for n in notes.get("notes", [])[-6:]],
        "open_questions": [
            n["open_questions"][:180] for n in notes.get("notes", []) if n.get("open_questions")
        ][-5:],
        "investigations": [
            [j["id"], j["status"], j.get("answer", "")[:240]]
            for j in jobs[-4:]
            if not j.get("action") and not j.get("superseded")
        ],
    }


class Library:
    """Resolve identifiers against the registered workspace only, never a browser-supplied path."""

    def __init__(self, workspace):
        self.workspace = workspace
        self.id = workspace.directory.name
        self.root = workspace.output_root
        self.output = workspace.args.output_dir
        if self.output:
            self.output = self.output.expanduser().resolve()

    def belongs(self, directory):
        if not directory.is_dir() or directory.is_symlink():
            return False
        state = read(directory / "run.json", {})
        info = read(directory / "session.json", {})
        if info.get("product") != self.workspace.config.product:
            return False
        owner = state.get("workspace") or info.get("workspace")
        if owner:
            return owner == self.id
        # Older interviews didn't have a workspace ID. Import only with an explicit
        # launcher opt-in and within this product's private, manifest-owned folder.
        return bool(
            self.workspace.args.include_legacy
            and self.workspace.manifest
            and self.root.parent == self.workspace.manifest.parent
            and directory.parent == self.root
        )

    def list(self):
        entries = []
        paths = [self.output] if self.output else self.root.glob("live-*")
        for path in paths:
            if not self.output and not SESSION_NAME.fullmatch(path.name):
                continue
            try:
                if self.belongs(path):
                    entries.append(summary(path))
            except (OSError, ValueError, KeyError, TypeError):
                continue
        return sorted(entries, key=lambda x: (x.get("updated") or "", x["id"]), reverse=True)

    def get(self, name):
        if name == "latest":
            rows = self.list()
            if not rows:
                raise ValueError("This workspace has no previous sessions.")
            name = rows[0]["id"]
        if self.output:
            path = self.output if name == self.output.name else None
        else:
            path = (
                self.root / name if isinstance(name, str) and SESSION_NAME.fullmatch(name) else None
            )
        if path and self.belongs(path):
            return path
        raise ValueError("Choose a session from this product's history.")

    def allocate(self):
        return self.output or self.root / datetime.now().strftime("live-%Y-%m-%d_%H%M%S-%f")

    def memory(self, query, exclude=None, limit=4):
        """Short attributed excerpts, confined to interviews of this product."""
        words = set(re.findall(r"[\w-]{3,}", query.casefold()))
        if not words:
            return []
        hits = []
        for row in self.list():
            if row["id"] == exclude or row["running"]:
                continue
            path = self.get(row["id"])
            notes = read(path / "live-notes.json", {})
            source = [
                (
                    n["note_id"],
                    "reported",
                    " ".join(
                        n.get(k, "")
                        for k in ("title", "ui_location", "requested_change", "spoken_feedback")
                    ),
                )
                for n in notes.get("notes", [])
            ] + [(d["decision_id"], "decision", d["decision"]) for d in notes.get("decisions", [])]
            for job in read(path / "investigations.json", {}).get("jobs", []):
                if job.get("answer") and not job.get("action") and not job.get("superseded"):
                    source.append((job["id"], "past research", job["answer"]))
            for ref, kind, text in source:
                score = len(words.intersection(re.findall(r"[\w-]{3,}", text.casefold())))
                if score:
                    hits.append(
                        (
                            score,
                            {
                                "source": f"{path.name}/{ref}",
                                "scope": "memory",
                                "archived": True,
                                "modified_date": (row["updated"] or "")[:10],
                                "lines": ref,
                                "heading": kind,
                                "excerpt": f"{kind} · {text[:500]}",
                            },
                        )
                    )
        return [r for _, r in sorted(hits, key=lambda pair: pair[0], reverse=True)[:limit]]
