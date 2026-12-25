"""Versioned, editable briefing shared by the browser, CLI and companion skill."""

from __future__ import annotations

import difflib
import hashlib
import json
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from live_context import BRIEF_SCOPES, SCOPE_FIELDS, ContextConfig, ProductContextIndex

from .files import write_json, write_private

PROMPT = Path(__file__).resolve().parents[2] / "prompts/09-prepare-brief.md"
LEVELS = ("product", "session")
TARGET = {"product": 900, "session": 300}
# Protect the voice prompt even when a large file is pasted into a brief.
MAX_CHARS = {"product": 5200, "session": 2000}
SECTIONS = (
    (
        "Product",
        r"overview|product|purpose|about|summary|introduction|vision|mission|what (?:we are|we're) building|what it (?:is|does)|what is",
    ),
    ("Business value", r"business|value|revenue|pricing|benefit|impact|commercial|market"),
    (
        "People and problems",
        r"persona|customer|buyer|users?\b|audience|stakeholder|problem|friction|pain|needs?\b|^why\b|who\b",
    ),
    (
        "Core workflows",
        r"use cases?|workflows?|journeys?|scenarios?|jobs? to be done|how it works|walkthrough|success",
    ),
    (
        "Commitments and boundaries",
        r"principle|commitment|promise|constraint|non.goals?|out of scope|in scope|scope|boundar|assumption",
    ),
    ("Terms", r"glossary|vocabulary|terminology|definition|^terms\b"),
)
SCOPE_ORDER = {"baseline": 0, "foundations": 1, "docs": 2}
_METADATA = re.compile(
    r"^(?:Lifecycle|Role|Project|Updated|Related|Status|Owner|pairs-with|implements|references|child-of):",
    re.I,
)


def digest(value: Any) -> str:
    raw = json.dumps(value, sort_keys=True, ensure_ascii=False).encode()
    return hashlib.sha256(raw).hexdigest()


def tokens(text: str) -> int:
    return (len(text.encode("utf-8")) + 3) // 4


def slug(value: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,62}", value):
        raise ValueError(
            "Use a profile name with up to 63 lowercase letters, digits, hyphens or underscores."
        )
    return value


def passages(text: str, title: str):
    """Yield (heading, paragraph, line) with hard-wrapped lines joined into whole paragraphs."""
    heading, lines, start, fenced = title, [], 0, False

    def done():
        body = " ".join(lines).strip()
        lines.clear()
        return body

    for number, raw in enumerate([*text.splitlines(), ""], 1):
        line = raw.strip()
        if line.startswith(("```", "~~~")):
            fenced = not fenced
            line = ""
        elif fenced or line.startswith(("|", "<", "---", "===")) or _METADATA.match(line):
            line = ""
        item = re.match(r"^(?:[-*+>]|\d+[.)])\s+(.*)", line)
        if not line or line.startswith("#") or item:
            if lines:
                yield heading, done(), start
            if line.startswith("#"):
                heading = line.lstrip("# ").strip()
                continue
            if not item:
                continue
            line = item.group(1)
        if not lines:
            start = number
        lines.append(line)


def summary(paragraph: str, limit: int = 300) -> str:
    """Whole sentences only. A clipped fragment misleads more than a missing line."""
    clean = re.sub(r"\s+", " ", paragraph).strip()
    if len(clean) < 12 or len(clean.split()) < 3 or "://" in clean[:12]:
        return ""
    taken = ""
    for sentence in re.split(r"(?<=[.!?])\s+", clean):
        if len(taken) + len(sentence) + bool(taken) > limit:
            break
        taken = (taken + " " + sentence).strip()
    return taken


def local_product(index: ProductContextIndex) -> tuple[str, dict[str, list[str]]]:
    """Draft from attributed source passages offline. Never infer missing facts."""
    candidates = []
    docs = [d for d in index.documents.values() if not d.archived and d.scope in BRIEF_SCOPES]
    for doc in sorted(docs, key=lambda d: SCOPE_ORDER.get(d.scope, 9)):
        for heading, paragraph, line in passages(doc.text, doc.title):
            body = summary(paragraph)
            if body:
                candidates.append(
                    (heading, body, f"{doc.display_path}:{line}", heading == doc.title)
                )
            if len(candidates) >= 3000:
                break

        if len(candidates) >= 3000:
            break

    used, choices = set(), {}
    for section, pattern in SECTIONS:
        # Trust where the author filed a passage. Keyword hits in body text are noise.
        matches = [c for c in candidates if re.search(pattern, c[0], re.I)]
        if section == "Product":
            # The opening of each document usually says what the product is.
            seen, openings = set(), []
            for c in candidates:
                document = c[2].rsplit(":", 1)[0]
                if c[3] and document not in seen:
                    seen.add(document)
                    openings.append(c)
            matches = openings[:3] + matches or candidates[:2]
        quotes, per_document = [], {}
        for _, body, source, _ in matches:
            document = source.rsplit(":", 1)[0]
            # Draw on several documents instead of quoting one at length.
            if body in used or per_document.get(document, 0) >= (1 if section == "Product" else 2):
                continue
            per_document[document] = per_document.get(document, 0) + 1
            used.add(body)
            quotes.append((body, source))
            if len(quotes) == 3:
                break
        if quotes:
            choices[section] = quotes

    # Take one quote per section before spending the rest of the budget.
    # Include headings, separators and multibyte text in the cost.
    title = f"# {index.config.product}"
    if tokens(title) > TARGET["product"] // 4:
        title = "# Product overview"
    remaining = min(MAX_CHARS["product"], 4 * TARGET["product"]) - len(title.encode())
    sections, refs = {}, {}
    for rank in range(3):
        for section, quotes in choices.items():
            if rank >= len(quotes):
                continue
            body, source = quotes[rank]
            addition = (f"\n\n## {section}" if section not in sections else "") + "\n- " + body
            cost = len(addition.encode())
            if cost > remaining:
                continue
            remaining -= cost
            sections[section] = sections.get(section, "") + addition
            refs.setdefault(section, []).append(source)
    if not refs:
        title += "\n\nGeneral walkthrough. Product details have not been supplied."
    return title + "".join(sections.values()), refs


def local_session(config: ContextConfig, objective: str, build: str) -> str:
    lines = [
        "# Review objective",
        objective or config.session_notes or "General product walkthrough.",
    ]
    if config.project:
        lines.extend(["## Project", config.project])
    if build or config.build:
        lines.extend(["## Build", build or config.build])
    if objective and config.session_notes and objective != config.session_notes:
        lines.extend(["## Session notes", config.session_notes])
    return "\n\n".join(lines)


def merge_sections(base: str, saved: str, fresh: str) -> tuple[str, list[str]]:
    """Apply unedited changes. Preserve deletions, custom text and conflicting edits."""
    if saved == base:
        return fresh, []
    if not base:
        return saved, ["Manual brief"] if saved != fresh else []

    def sections(text):
        chunks = re.split(r"(?m)(?=^## )", text)
        pairs = [
            (chunk.partition("\n")[0] if n else "Introduction", chunk.rstrip())
            for n, chunk in enumerate(chunks)
        ]
        return dict(pairs) if len(dict(pairs)) == len(pairs) else None

    old, current, new = map(sections, (base, saved, fresh))
    if old is None or current is None or new is None:
        return saved, ["Repeated headings"]
    conflicts, merged = [], []
    for key in dict.fromkeys([*current, *new]):
        before, edited, proposed = old.get(key), current.get(key), new.get(key)
        if before == edited:
            edited = proposed
        elif proposed != before and proposed != edited:
            conflicts.append(key.removeprefix("## "))
        if edited:
            merged.append(edited)
    return "\n\n".join(merged), conflicts


@dataclass
class Brief:
    path: Path
    level: str
    fingerprint: str
    generated: str
    sources: dict
    inputs: dict

    def __post_init__(self):
        self.meta_path = self.path.with_suffix(".meta.json")
        self.saved = self.path.read_text(encoding="utf-8").strip() if self.path.is_file() else ""
        self.metadata = (
            json.loads(self.meta_path.read_text(encoding="utf-8"))
            if self.meta_path.is_file()
            else {}
        )
        self.base = self.metadata.get("generated", "")
        self.state = (
            "new"
            if not self.saved
            else "current"
            if self.fingerprint == self.metadata.get("fingerprint")
            else "changed"
        )
        if self.state == "current":
            self.generated = self.base or self.saved
            self.sources = self.metadata.get("sources", self.sources)
        self.generator = (
            self.metadata.get("generator", "local") if self.state == "current" else "local"
        )
        self.history = self.path.parent / "history" / self.path.stem

    @property
    def version(self):
        return digest([self.saved, self.metadata, self.fingerprint])

    def preview(self):
        proposed, conflicts = (
            merge_sections(self.base, self.saved, self.generated)
            if self.saved
            else (self.generated, [])
        )
        diff = difflib.unified_diff(
            self.saved.splitlines(),
            self.generated.splitlines(),
            fromfile="Saved",
            tofile="Generated",
            lineterm="",
        )
        revisions = sorted(self.history.glob("*.md"), reverse=True)[:20]
        return {
            "state": self.state,
            "saved": self.saved,
            "generated": self.generated,
            "edited": bool(self.saved and self.saved != self.base),
            "proposal": proposed,
            "conflicts": conflicts,
            "diff": "\n".join(diff),
            "sources": self.sources,
            "generator": self.generator,
            "version": self.version,
            "target": TARGET[self.level],
            "max_chars": MAX_CHARS[self.level],
            "history": [rev.stem for rev in revisions],
            "tokens": tokens(self.saved or proposed),
        }

    def prior(self, revision: str) -> str:
        if revision not in self.preview()["history"]:
            raise ValueError("Unknown brief revision.")
        path = self.history / f"{revision}.md"
        if path.is_symlink():
            raise ValueError("Cannot load linked revisions.")
        return path.read_text(encoding="utf-8")

    def save(self, body: str) -> None:
        body = body.strip()
        if not body or len(body) > MAX_CHARS[self.level]:
            raise ValueError(
                f"Enter a {self.level} brief of 1–{MAX_CHARS[self.level]} characters or omit it."
            )
        if self.state == "current" and body == self.saved and self.generated == self.base:
            return
        now = datetime.now(timezone.utc)
        if self.saved:
            stamp = now.strftime("%Y%m%dT%H%M%S%fZ")
            write_private(self.history / f"{stamp}.md", self.saved + "\n")
            write_json(self.history / f"{stamp}.json", self.metadata)
        write_private(self.path, body + "\n")
        write_json(
            self.meta_path,
            {
                "revision": digest(body),
                "saved_at": now.isoformat(),
                "fingerprint": self.fingerprint,
                "generated": self.generated,
                "sources": self.sources,
                "generator": self.generator,
                "inputs": self.inputs,
            },
        )


class Profiles:
    """A snapshot is short lived. Rebuild and compare before save or start."""

    def __init__(
        self,
        index: ProductContextIndex,
        directory: Path,
        profile: str = "general",
        objective: str | None = None,
        build: str | None = None,
    ):
        self.index = index
        self.directory = directory
        self.name = slug(profile)
        cfg = index.config
        self.warnings = index.warnings + [
            f"Missing {scope} source: {p.name}"
            for scope, field in SCOPE_FIELDS.items()
            for p in getattr(cfg, field)
            if not p.exists()
        ]
        self.product_docs = [
            d for d in index.documents.values() if d.scope in BRIEF_SCOPES and not d.archived
        ]
        self.instructions = PROMPT.read_text(encoding="utf-8")
        self.recipe = digest(["local-v3", self.instructions])
        self.documents = {d.doc_id: digest(d.text) for d in self.product_docs}
        product, refs = local_product(index)
        p = Brief(
            directory / "product-brief.md",
            "product",
            digest([cfg.product, self.recipe, self.documents]),
            product,
            refs,
            {},
        )
        self.briefs = {"product": p}
        profile_path = directory / "session-briefs" / f"{self.name}.md"
        meta_path = profile_path.with_suffix(".meta.json")
        stored = (
            json.loads(meta_path.read_text(encoding="utf-8")).get("inputs", {})
            if meta_path.exists()
            else {}
        )
        self.inputs = {
            "objective": stored.get("objective", "") if objective is None else objective.strip(),
            "build": stored.get("build", "") if build is None else build.strip(),
        }
        if len(self.inputs["objective"]) > 1200 or len(self.inputs["build"]) > 120:
            raise ValueError("Use a shorter objective or build name.")
        self.briefs["session"] = Brief(
            profile_path,
            "session",
            self.session_fingerprint(p.saved or p.generated),
            local_session(cfg, **self.inputs),
            {
                "Review objective": [
                    "Operator objective or manifest session notes",
                    "Selected product brief",
                ]
            },
            self.inputs,
        )

    def session_fingerprint(self, product_text: str):
        cfg = self.index.config
        return digest(
            [self.recipe, self.inputs, cfg.project, cfg.build, cfg.session_notes, product_text]
        )

    def preview(self):
        names = {
            p.stem for p in (self.directory / "session-briefs").glob("*.md") if not p.is_symlink()
        }
        return {
            "profile": self.name,
            "profiles": sorted(names | {"general", self.name}),
            **self.inputs,
            "default_build": self.index.config.build,
            "stats": self.index.summary_stats(),
            "include_code": self.index.config.include_code,
            "warnings": self.warnings,
            "briefs": {level: brief.preview() for level, brief in self.briefs.items()},
        }

    async def refine(self, level: str, model, product_text: str = ""):
        """Explicit opt-in. The local draft and source evidence remain inspectable."""
        brief = self.briefs[level]
        sources = {}
        if level == "product":
            remaining = 20000
            for doc in self.product_docs:
                if remaining <= 0 or len(sources) >= 12:
                    break
                sources[doc.display_path] = doc.text[: min(remaining, 3000)]
                remaining -= len(sources[doc.display_path])
        elif product_text:
            sources["Selected product brief"] = product_text[: MAX_CHARS["product"]]
        result = await model.json(
            self.instructions,
            {
                "kind": level,
                "target_tokens": TARGET[level],
                "sources": sources,
                "draft": brief.generated,
                "objective": self.inputs if level == "session" else {},
            },
            schema="brief",
        )
        body = result.get("markdown")
        if not isinstance(body, str) or not body.strip() or len(body) > MAX_CHARS[level]:
            raise ValueError(
                "Generated brief was empty or too long. Your current brief is unchanged."
            )
        brief.generated = body.strip()
        brief.generator = model.model
        brief.sources = {"Generation inputs": list(sources)} if sources else brief.sources

    def commit(self, current: Profiles, texts: dict[str, str], include: list[str]) -> dict:
        if any(self.briefs[k].version != current.briefs[k].version for k in LEVELS):
            raise ValueError("Briefs or sources changed. Reload the context and review your edits.")
        selected = {}
        for level in LEVELS:
            if level not in include:
                continue
            value = texts.get(level, "")
            if (
                not isinstance(value, str)
                or not value.strip()
                or len(value.strip()) > MAX_CHARS[level]
            ):
                raise ValueError(f"Check the {level} brief or omit it.")
            selected[level] = {"text": value.strip(), "revision": digest(value.strip())}
        if "session" in selected:
            product = self.briefs["product"]
            effective = (
                selected.get("product", {}).get("text") or product.saved or product.generated
            )
            self.briefs["session"].fingerprint = self.session_fingerprint(effective)
        for level, detail in selected.items():
            self.briefs[level].save(detail["text"])
        return selected
