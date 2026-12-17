"""Product context loader, ticket/milestone catalog, and sandboxed search tools
for Gemini Live product-feedback interview sessions.

All configuration is generic and supplied via CLI arguments or a local JSON
manifest outside the repository. No product-specific paths or credentials are
hardcoded here.
"""

from __future__ import annotations

import json
import math
import os
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Optional

TEXT_EXTENSIONS = {
    ".md",
    ".markdown",
    ".txt",
    ".json",
    ".yaml",
    ".yml",
    ".toml",
    ".rst",
    ".csv",
    ".py",
    ".ts",
    ".tsx",
    ".js",
    ".jsx",
    ".html",
    ".css",
    ".sql",
}

SKIP_DIR_NAMES = {
    ".git",
    ".venv",
    "venv",
    "node_modules",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    "dist",
    "build",
    "screenshots",
    "frames",
    ".next",
}

BLOCKED_FILE_PATTERNS = (
    re.compile(r"(^|/)\.env(\.|$)", re.IGNORECASE),
    re.compile(r"(\.pem|\.key|\.p12|\.pfx|\.pgp|id_rsa|id_ed25519)$", re.IGNORECASE),
    re.compile(r"credentials.*\.json$", re.IGNORECASE),
)

MAX_INDEX_FILE_BYTES = 512 * 1024
MAX_FILES_PER_SCOPE = 250

# Matches FB-001, INDEXTER-38, PROJ-123, etc.
TICKET_ID_RE = re.compile(r"\b(FB-\d{1,5}|[A-Z][A-Z0-9]{1,11}-\d{1,5})\b")
FB_HEADING_RE = re.compile(
    r"^(#{2,5})\s+(?:(?:\d+\.\s*)?)(FB-\d{1,5}|[A-Z][A-Z0-9]{1,11}-\d{1,5})\s*(?:[—–:\-]\s*(.*))?$"
)
PRIORITY_RE = re.compile(
    r"\b(P0|P1|P2|P3|Critical|Urgent|High|Medium|Low|Later|Untriaged)\b",
    re.IGNORECASE,
)
TOKEN_RE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")


def _is_blocked_file(path: Path) -> bool:
    as_posix = path.as_posix()
    for pat in BLOCKED_FILE_PATTERNS:
        if pat.search(as_posix):
            return True
    return False


def _read_text_safe(path: Path, max_bytes: int = MAX_INDEX_FILE_BYTES) -> Optional[str]:
    if _is_blocked_file(path) or not path.is_file():
        return None
    try:
        size = path.stat().st_size
    except OSError:
        return None
    if size == 0 or size > max_bytes:
        return None
    try:
        raw = path.read_bytes()
    except OSError:
        return None
    if b"\x00" in raw[:4096]:
        return None
    return raw.decode("utf-8", errors="replace")


def _tokenize(text: str) -> list[str]:
    tokens = TOKEN_RE.findall(text.lower())
    # Also add split parts of hyphenated IDs/slugs (e.g. fb-033 -> fb, 033)
    expanded: list[str] = []
    for tok in tokens:
        expanded.append(tok)
        if "-" in tok:
            for part in tok.split("-"):
                if part:
                    expanded.append(part)
    return expanded


def _first_summary_line(text: str) -> str:
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith("#") or stripped.startswith("---") or stripped.startswith("```"):
            continue
        if stripped.startswith("|") or stripped.startswith(">"):
            stripped = stripped.lstrip("|> ").strip()
            if not stripped:
                continue
        return re.sub(r"\s+", " ", stripped)[:180]
    return ""


def _first_heading(text: str, fallback: str) -> str:
    for line in text.splitlines():
        m = re.match(r"^#{1,3}\s+(.+)$", line.strip())
        if m:
            return m.group(1).strip()
    return fallback


@dataclass
class ContextDocument:
    doc_id: str
    scope: str  # baseline | milestones | tickets | docs
    path: Path
    display_path: str
    title: str
    text: str
    archived: bool = False


@dataclass
class ContextChunk:
    doc_id: str
    scope: str
    display_path: str
    heading: str
    start_line: int
    end_line: int
    text: str
    tokens: Counter[str] = field(default_factory=Counter)


@dataclass
class TicketEntry:
    ticket_id: str
    title: str = ""
    priority: str = ""
    external_refs: list[str] = field(default_factory=list)
    summaries: list[str] = field(default_factory=list)
    sources: list[str] = field(default_factory=list)
    sections: list[tuple[str, str]] = field(default_factory=list)  # (source, markdown)

    def compact_line(self) -> str:
        meta = []
        if self.priority:
            meta.append(self.priority)
        if self.external_refs:
            meta.append(", ".join(self.external_refs[:2]))
        tag = f" [{' | '.join(meta)}]" if meta else ""
        title = self.title or (self.summaries[0] if self.summaries else "(no summary)")
        return f"- {self.ticket_id}{tag}: {title[:160]}"


@dataclass
class MilestoneEntry:
    slug: str
    title: str
    display_path: str
    doc_id: str
    archived: bool
    summary: str

    def compact_line(self) -> str:
        status = "archived" if self.archived else "active"
        detail = f" — {self.summary}" if self.summary else ""
        return f"- {self.slug} ({status}): {self.title}{detail}"


@dataclass
class ContextConfig:
    product: str = "Product"
    session_notes: str = ""
    baseline_paths: list[Path] = field(default_factory=list)
    milestone_paths: list[Path] = field(default_factory=list)
    ticket_paths: list[Path] = field(default_factory=list)
    doc_paths: list[Path] = field(default_factory=list)

    @classmethod
    def from_manifest(cls, manifest_path: Path) -> "ContextConfig":
        manifest_path = manifest_path.expanduser().resolve()
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("Context manifest must be a JSON object.")
        base_dir = manifest_path.parent

        def _resolve_list(keys: tuple[str, ...]) -> list[Path]:
            items: list[Path] = []
            for key in keys:
                val = data.get(key)
                if isinstance(val, str):
                    val = [val]
                if isinstance(val, list):
                    for raw in val:
                        if not isinstance(raw, str) or not raw.strip():
                            continue
                        p = Path(raw).expanduser()
                        if not p.is_absolute():
                            p = base_dir / p
                        items.append(p.resolve())
            return items

        return cls(
            product=str(data.get("product") or "Product").strip(),
            session_notes=str(data.get("session_notes") or data.get("extra_notes") or "").strip(),
            baseline_paths=_resolve_list(("baseline", "baseline_files", "baseline_paths")),
            milestone_paths=_resolve_list(("milestones", "milestone_dirs", "milestone_files", "milestone_paths")),
            ticket_paths=_resolve_list(("tickets", "ticket_files", "ticket_dirs", "prior_sessions", "ticket_paths")),
            doc_paths=_resolve_list(("docs", "doc_dirs", "doc_files", "doc_paths", "repo_dirs")),
        )


def _expand_paths(
    paths: Iterable[Path],
    *,
    max_files: int = MAX_FILES_PER_SCOPE,
    preferred_names: Optional[tuple[str, ...]] = None,
) -> list[tuple[Path, Path]]:
    """Expand files and directories into (resolved_file_path, root_dir) pairs."""
    found: list[tuple[Path, Path]] = []
    seen: set[Path] = set()

    for raw in paths:
        target = raw.expanduser().resolve()
        if not target.exists():
            continue
        if target.is_file():
            if not _is_blocked_file(target) and target not in seen:
                seen.add(target)
                found.append((target, target.parent))
            continue

        # Walk directory deterministically
        dir_files: list[Path] = []
        for root, dirs, files in os.walk(target):
            dirs[:] = sorted(d for d in dirs if d not in SKIP_DIR_NAMES and not d.startswith("."))
            for fname in sorted(files):
                fpath = Path(root) / fname
                if fpath.suffix.lower() not in TEXT_EXTENSIONS:
                    continue
                if _is_blocked_file(fpath):
                    continue
                resolved = fpath.resolve()
                # Ensure symlink does not escape the configured root
                try:
                    resolved.relative_to(target)
                except ValueError:
                    continue
                dir_files.append(resolved)

        if preferred_names:
            def _rank(p: Path) -> tuple[int, str]:
                lower = p.name.lower()
                for idx, pat in enumerate(preferred_names):
                    if pat in lower:
                        return (idx, p.as_posix())
                return (len(preferred_names), p.as_posix())

            dir_files.sort(key=_rank)

        for fpath in dir_files:
            if fpath in seen:
                continue
            seen.add(fpath)
            found.append((fpath, target))
            if len(found) >= max_files:
                return found

    return found


def _chunk_markdown(doc: ContextDocument, max_chars: int = 1200) -> list[ContextChunk]:
    lines = doc.text.splitlines()
    chunks: list[ContextChunk] = []
    current_heading = doc.title
    buf: list[str] = []
    buf_start = 1
    buf_len = 0

    def _flush(end_line: int) -> None:
        nonlocal buf, buf_len, buf_start
        if not buf:
            return
        body = "\n".join(buf).strip()
        if body:
            toks = Counter(_tokenize(f"{doc.title} {current_heading} {body}"))
            chunks.append(
                ContextChunk(
                    doc_id=doc.doc_id,
                    scope=doc.scope,
                    display_path=doc.display_path,
                    heading=current_heading,
                    start_line=buf_start,
                    end_line=end_line,
                    text=body,
                    tokens=toks,
                )
            )
        buf = []
        buf_len = 0

    for lineno, line in enumerate(lines, start=1):
        heading_match = re.match(r"^(#{1,4})\s+(.+)$", line.strip())
        if heading_match and buf_len >= 200:
            _flush(lineno - 1)
            buf_start = lineno
        if heading_match:
            current_heading = heading_match.group(2).strip()
        if not buf:
            buf_start = lineno
        buf.append(line)
        buf_len += len(line) + 1
        if buf_len >= max_chars:
            _flush(lineno)
            buf_start = lineno + 1

    _flush(len(lines))
    return chunks


class ProductContextIndex:
    """In-memory product context index with startup brief generation and fast tools."""

    def __init__(self, config: ContextConfig) -> None:
        self.config = config
        self.allowed_roots: list[Path] = []
        self.documents: dict[str, ContextDocument] = {}
        self.path_to_doc: dict[str, ContextDocument] = {}
        self.chunks: list[ContextChunk] = []
        self.doc_freq: Counter[str] = Counter()
        self.tickets: dict[str, TicketEntry] = {}
        self.milestones: dict[str, MilestoneEntry] = {}
        self._load_all()

    def _register_root(self, root: Path) -> None:
        resolved = root.expanduser().resolve()
        if resolved not in self.allowed_roots:
            self.allowed_roots.append(resolved)

    def _add_document(self, scope: str, fpath: Path, root: Path) -> Optional[ContextDocument]:
        text = _read_text_safe(fpath)
        if text is None:
            return None
        try:
            rel = fpath.relative_to(root).as_posix()
            display = f"{root.name}/{rel}" if root.is_dir() else fpath.name
        except ValueError:
            display = fpath.name
        doc_id = f"{scope}:{display}"
        if doc_id in self.documents:
            # Disambiguate duplicate display names across roots
            doc_id = f"{scope}:{len(self.documents)}:{display}"
        archived = "archive" in [part.lower() for part in fpath.parts]
        title = _first_heading(text, fpath.stem)
        doc = ContextDocument(
            doc_id=doc_id,
            scope=scope,
            path=fpath,
            display_path=display,
            title=title,
            text=text,
            archived=archived,
        )
        self.documents[doc_id] = doc
        self.path_to_doc[display] = doc
        self.path_to_doc[fpath.name] = self.path_to_doc.get(fpath.name, doc)
        for chunk in _chunk_markdown(doc):
            self.chunks.append(chunk)
            for tok in chunk.tokens:
                self.doc_freq[tok] += 1
        return doc

    def _load_all(self) -> None:
        for p in (
            self.config.baseline_paths
            + self.config.milestone_paths
            + self.config.ticket_paths
            + self.config.doc_paths
        ):
            target = p.expanduser().resolve()
            if target.exists():
                self._register_root(target if target.is_dir() else target.parent)

        for fpath, root in _expand_paths(self.config.baseline_paths):
            self._add_document("baseline", fpath, root)

        for fpath, root in _expand_paths(self.config.milestone_paths):
            doc = self._add_document("milestones", fpath, root)
            if doc:
                self._index_milestone(doc)

        for fpath, root in _expand_paths(
            self.config.ticket_paths,
            preferred_names=("triage", "issues-by-priority", "readme", "product-feedback", "ticket"),
        ):
            doc = self._add_document("tickets", fpath, root)
            if doc:
                self._index_tickets(doc)

        for fpath, root in _expand_paths(self.config.doc_paths):
            self._add_document("docs", fpath, root)

    def _index_milestone(self, doc: ContextDocument) -> None:
        slug = doc.path.stem
        # Include parent date folder if archived (e.g. archive/2026-12-09/foo.md)
        if doc.archived and doc.path.parent.name.lower() != "archive":
            slug = f"{doc.path.parent.name}/{slug}"
        key = slug.lower()
        if key in self.milestones:
            key = doc.display_path.lower()
        self.milestones[key] = MilestoneEntry(
            slug=slug,
            title=doc.title,
            display_path=doc.display_path,
            doc_id=doc.doc_id,
            archived=doc.archived,
            summary=_first_summary_line(doc.text),
        )

    def _get_or_create_ticket(self, ticket_id: str) -> TicketEntry:
        norm = ticket_id.upper()
        if norm not in self.tickets:
            self.tickets[norm] = TicketEntry(ticket_id=norm)
        return self.tickets[norm]

    def _index_tickets(self, doc: ContextDocument) -> None:
        if doc.path.suffix.lower() == ".json":
            self._index_tickets_json(doc)
            return

        lines = doc.text.splitlines()

        # 1. Extract heading-based ticket sections (e.g., "### FB-008 — Title")
        i = 0
        while i < len(lines):
            m = FB_HEADING_RE.match(lines[i].strip())
            if m:
                level = len(m.group(1))
                tid = m.group(2).upper()
                title = (m.group(3) or "").strip()
                j = i + 1
                while j < len(lines):
                    hm = re.match(r"^(#{1,6})\s+", lines[j].strip())
                    if hm and len(hm.group(1)) <= level:
                        break
                    j += 1
                section_text = "\n".join(lines[i:j]).strip()
                entry = self._get_or_create_ticket(tid)
                if title and (not entry.title or len(title) > len(entry.title)):
                    entry.title = title
                pm = PRIORITY_RE.search(section_text[:400])
                if pm and not entry.priority:
                    entry.priority = pm.group(1)
                for ref in TICKET_ID_RE.findall(section_text[:500]):
                    ref_u = ref.upper()
                    if ref_u != tid and not ref_u.startswith("FB-") and ref_u not in entry.external_refs:
                        entry.external_refs.append(ref_u)
                if doc.display_path not in entry.sources:
                    entry.sources.append(doc.display_path)
                entry.sections.append((doc.display_path, section_text[:4000]))
                i = j
                continue
            i += 1

        # 2. Extract markdown table rows mentioning ticket IDs
        for line in lines:
            stripped = line.strip()
            if not (stripped.startswith("|") and stripped.endswith("|")):
                continue
            if re.match(r"^\|[\s:\-|]+\|$", stripped):
                continue
            cells = [c.strip() for c in stripped.strip("|").split("|")]
            if len(cells) < 2:
                continue
            ids_in_row = TICKET_ID_RE.findall(stripped)
            if not ids_in_row:
                continue
            # Prefer FB-### as primary key when present
            primary = next((x.upper() for x in ids_in_row if x.upper().startswith("FB-")), ids_in_row[0].upper())
            entry = self._get_or_create_ticket(primary)
            for ref in ids_in_row:
                ref_u = ref.upper()
                if ref_u != primary and not ref_u.startswith("FB-") and ref_u not in entry.external_refs:
                    entry.external_refs.append(ref_u)
            for cell in cells:
                pm = PRIORITY_RE.search(cell)
                if pm and (not entry.priority or "triage" in doc.display_path.lower()):
                    entry.priority = pm.group(1)
            # Pick the most descriptive cell as title/summary
            text_cells = [
                re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", c).strip()
                for c in cells
                if c and not re.fullmatch(r"\d+|FB-\d+|P[0-3]|Critical|Urgent|High|Medium|Low|Later", c, re.IGNORECASE)
            ]
            if text_cells:
                best = max(text_cells, key=len)
                if not entry.title and len(best) >= 6:
                    entry.title = best[:180]
                if best not in entry.summaries and len(entry.summaries) < 4:
                    entry.summaries.append(best[:220])
            if doc.display_path not in entry.sources:
                entry.sources.append(doc.display_path)

    def _index_tickets_json(self, doc: ContextDocument) -> None:
        try:
            payload = json.loads(doc.text)
        except json.JSONDecodeError:
            return
        rows = payload if isinstance(payload, list) else payload.get("issues") or payload.get("tickets") or []
        if not isinstance(rows, list):
            return
        for item in rows:
            if not isinstance(item, dict):
                continue
            tid = str(item.get("id") or item.get("key") or item.get("identifier") or "").strip().upper()
            if not tid:
                continue
            entry = self._get_or_create_ticket(tid)
            title = str(item.get("title") or item.get("name") or "").strip()
            if title and not entry.title:
                entry.title = title[:180]
            prio = str(item.get("priority") or item.get("state") or "").strip()
            if prio:
                entry.priority = prio
            desc = str(item.get("description") or item.get("summary") or "").strip()
            if desc:
                entry.sections.append((doc.display_path, f"### {tid} — {title}\n{desc[:3500]}"))
            if doc.display_path not in entry.sources:
                entry.sources.append(doc.display_path)

    def summary_stats(self) -> dict[str, Any]:
        counts = Counter(d.scope for d in self.documents.values())
        return {
            "product": self.config.product,
            "documents_total": len(self.documents),
            "documents_by_scope": dict(counts),
            "chunks_total": len(self.chunks),
            "tickets_indexed": len(self.tickets),
            "milestones_indexed": len(self.milestones),
        }

    def build_startup_brief(
        self,
        *,
        max_baseline_chars: int = 20000,
        max_tickets: int = 80,
        max_milestones: int = 40,
    ) -> str:
        """Build a compact product context brief for Gemini Live's system_instruction."""
        parts: list[str] = [f"# Product Context: {self.config.product}"]

        if self.config.session_notes:
            parts.append("## Session notes & active build context\n" + self.config.session_notes)

        baseline_docs = [d for d in self.documents.values() if d.scope == "baseline"]
        if baseline_docs:
            parts.append("## Product baseline & promises")
            remaining = max_baseline_chars
            for doc in baseline_docs:
                if remaining <= 200:
                    parts.append(
                        f"- *(Additional baseline file `{doc.display_path}` available via `search_context` / `read_context_file`.)*"
                    )
                    continue
                snippet = doc.text[:remaining]
                truncated = len(doc.text) > remaining
                parts.append(f"### Source: {doc.display_path}\n{snippet}")
                if truncated:
                    parts.append(
                        f"*(Truncated at {remaining} chars; use `read_context_file` or `search_context` for the rest.)*"
                    )
                remaining -= len(snippet)

        if self.milestones:
            active = [m for m in self.milestones.values() if not m.archived]
            archived = [m for m in self.milestones.values() if m.archived]
            ordered = (active + archived)[:max_milestones]
            lines = [m.compact_line() for m in ordered]
            extra = len(self.milestones) - len(ordered)
            if extra > 0:
                lines.append(f"- *(+{extra} more milestones searchable via `search_context` / `get_milestone`.)*")
            parts.append("## Milestones & specs catalog (call `get_milestone` for full contract)\n" + "\n".join(lines))

        if self.tickets:
            def _ticket_sort_key(t: TicketEntry) -> tuple[int, int, str]:
                # Sort FB-### highest numbers first (most recent sessions), then others
                m = re.match(r"^FB-(\d+)$", t.ticket_id)
                if m:
                    return (0, -int(m.group(1)), t.ticket_id)
                return (1, 0, t.ticket_id)

            ordered_tickets = sorted(self.tickets.values(), key=_ticket_sort_key)[:max_tickets]
            lines = [t.compact_line() for t in ordered_tickets]
            extra = len(self.tickets) - len(ordered_tickets)
            if extra > 0:
                lines.append(f"- *(+{extra} earlier tickets searchable via `search_context` / `get_ticket`.)*")
            parts.append(
                "## Existing tickets & prior findings catalog (call `get_ticket` for details)\n"
                + "\n".join(lines)
            )

        if not (baseline_docs or self.milestones or self.tickets or self.config.session_notes):
            parts.append("*(No product context files were loaded for this session.)*")

        return "\n\n".join(parts)

    # ------------------------------------------------------------------
    # Tool implementations (safe, fast, local)
    # ------------------------------------------------------------------

    def search_context(self, query: str, scope: str = "all", limit: int = 5) -> dict[str, Any]:
        query = (query or "").strip()
        if not query:
            return {"error": "query is required", "results": []}
        scope = (scope or "all").strip().lower()
        limit = max(1, min(int(limit or 5), 10))

        q_tokens = _tokenize(query)
        if not q_tokens:
            return {"query": query, "results": []}
        q_lower = query.lower()
        total_chunks = max(len(self.chunks), 1)

        scored: list[tuple[float, ContextChunk]] = []
        for chunk in self.chunks:
            if scope != "all" and chunk.scope != scope:
                continue
            score = 0.0
            for tok in set(q_tokens):
                tf = chunk.tokens.get(tok, 0)
                if tf > 0:
                    df = self.doc_freq.get(tok, 1)
                    idf = math.log(1.0 + (total_chunks / (df + 0.5)))
                    score += (1.0 + math.log(tf)) * idf
            if score <= 0:
                continue
            if q_lower in chunk.heading.lower():
                score *= 1.8
            elif q_lower in chunk.text.lower():
                score *= 1.35
            scored.append((score, chunk))

        scored.sort(key=lambda pair: pair[0], reverse=True)
        results = []
        for score, chunk in scored[:limit]:
            results.append(
                {
                    "scope": chunk.scope,
                    "source": chunk.display_path,
                    "heading": chunk.heading,
                    "lines": f"{chunk.start_line}-{chunk.end_line}",
                    "score": round(score, 2),
                    "excerpt": chunk.text[:900],
                }
            )
        return {"query": query, "scope": scope, "count": len(results), "results": results}

    def get_ticket(self, ticket_id: str) -> dict[str, Any]:
        raw = (ticket_id or "").strip().upper()
        if not raw:
            return {"found": False, "error": "ticket_id is required"}

        entry = self.tickets.get(raw)
        if entry is None:
            # Allow matching by external ref (e.g. INDEXTER-38 -> FB-038) or bare number (33 -> FB-033)
            if raw.isdigit():
                entry = self.tickets.get(f"FB-{int(raw):03d}") or self.tickets.get(f"FB-{raw}")
            if entry is None:
                for cand in self.tickets.values():
                    if raw in cand.external_refs:
                        entry = cand
                        break
        if entry is None:
            # Fall back to text search
            fallback = self.search_context(raw, scope="tickets", limit=3)
            return {
                "found": False,
                "ticket_id": raw,
                "message": f"No exact ticket entry found for {raw}.",
                "related_matches": fallback.get("results", []),
            }

        sections_payload = [
            {"source": src, "content": txt[:1800]} for src, txt in entry.sections[:3]
        ]
        return {
            "found": True,
            "ticket_id": entry.ticket_id,
            "title": entry.title,
            "priority": entry.priority,
            "external_refs": entry.external_refs,
            "sources": entry.sources,
            "summaries": entry.summaries,
            "sections": sections_payload,
        }

    def get_milestone(self, name: str) -> dict[str, Any]:
        query = (name or "").strip().lower()
        if not query:
            return {
                "found": False,
                "available": [m.slug for m in list(self.milestones.values())[:30]],
            }

        match: Optional[MilestoneEntry] = self.milestones.get(query)
        if match is None:
            # Substring match on slug or title
            for m in self.milestones.values():
                if query in m.slug.lower() or query in m.title.lower():
                    match = m
                    break
        if match is None:
            return {
                "found": False,
                "query": name,
                "available": [m.slug for m in list(self.milestones.values())[:30]],
            }

        doc = self.documents.get(match.doc_id)
        content = doc.text[:6000] if doc else ""
        truncated = bool(doc and len(doc.text) > 6000)
        return {
            "found": True,
            "slug": match.slug,
            "title": match.title,
            "archived": match.archived,
            "source": match.display_path,
            "truncated": truncated,
            "content": content,
        }

    def read_context_file(
        self,
        source: str,
        start_line: int = 1,
        end_line: int = 120,
    ) -> dict[str, Any]:
        source = (source or "").strip()
        if not source:
            return {"found": False, "error": "source is required"}

        doc = self.path_to_doc.get(source)
        if doc is None:
            # Partial suffix match strictly against already-indexed (sandboxed) documents
            for key, cand in self.path_to_doc.items():
                if key.endswith(source) or source in key:
                    doc = cand
                    break
        if doc is None:
            return {
                "found": False,
                "error": f"Source not in indexed context: {source}",
                "available_sample": sorted(self.path_to_doc.keys())[:25],
            }

        # Double-check resolved path stays within allowed roots
        resolved = doc.path.resolve()
        if not any(
            resolved == root or root in resolved.parents for root in self.allowed_roots
        ):
            return {"found": False, "error": "Access denied outside configured context roots."}

        lines = doc.text.splitlines()
        s = max(1, int(start_line or 1))
        e = min(len(lines), max(s, int(end_line or (s + 119))))
        if e - s > 200:
            e = s + 200
        excerpt = "\n".join(f"{idx}: {lines[idx - 1]}" for idx in range(s, e + 1))
        return {
            "found": True,
            "source": doc.display_path,
            "scope": doc.scope,
            "total_lines": len(lines),
            "start_line": s,
            "end_line": e,
            "content": excerpt[:6000],
        }
