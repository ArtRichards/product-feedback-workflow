"""Local, versioned wrap-up from saved observations and investigation evidence only."""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from pathlib import Path

from .files import write_json, write_private
from .history import read, report_names, utc


def clean(text, fallback="Not established"):
    # Treat external text as plain prose when a report is opened in Markdown viewers.
    text = " ".join(str(text or "").split()) or fallback
    return re.sub(r"([\\\\`*_|<>\[\]])", r"\\\1", text)


def priority(note):
    label = note.get("priority_hint", "").strip()
    if label[:2].upper() in {"P0", "P1", "P2"}:
        return label[:2].upper()
    return "Untriaged"


def fingerprint(item):
    return hashlib.sha256(json.dumps(item, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def changes(now, previous):
    if not previous:
        return []
    return [
        f"{action} {key}"
        for key in sorted(previous.keys() | now.keys())
        if now.get(key) != previous.get(key)
        for action in [
            "Added"
            if key not in previous
            else "Absent in this revision"
            if key not in now
            else "Updated"
        ]
    ]


def write_report(directory: Path, state: dict) -> str:
    """No new investigation or provider request. Keep prior versions byte-for-byte."""
    root = directory / "reports"
    if root.is_symlink():
        raise ValueError("Invalid reports folder.")
    root.mkdir(mode=0o700, exist_ok=True)
    number = 1 + max((int(n[8:-3]) for n in report_names(directory)), default=0)
    name = f"report-v{number:03d}.md"
    notes = read(directory / "live-notes.json")
    jobs = read(directory / "investigations.json", {}).get("jobs", [])
    findings = {
        j["note_id"]: j
        for j in jobs
        if j.get("note_id")
        and j.get("status") == "completed"
        and not j.get("superseded")
        and j.get("priority")
        and not j.get("action")
    }

    def proposed(n):
        work = findings.get(n["note_id"], {})
        return priority(n) if n.get("priority_hint") else work.get("priority", "Untriaged")

    observations = sorted(notes["notes"], key=proposed)
    settings = state.get("settings", {})
    info = read(directory / "session.json", {})
    review = state.get("objective") or info.get("briefs", {}).get("session", {}).get("text", "")
    decisions = notes["decisions"]
    index = {n["note_id"]: fingerprint(n) for n in observations}
    index.update({d["decision_id"]: fingerprint(d) for d in decisions})
    index.update({j["id"]: fingerprint(j) for j in jobs})
    previous = read(root / f"report-v{number - 1:03d}.json", {})
    lines = [
        f"# Product feedback — {clean(notes['product'])}",
        "",
        f"Revision {number} · {utc()} · {clean(state.get('stop'), 'saved evidence')}",
        "",
        "## Context and sources",
        "",
        f"- **Session** {clean(directory.name)} · started {notes['started_utc']} · {notes['elapsed']} captured session time.",
        f"- **Review** {clean(review)}",
        f"- **Build** {clean(state.get('build') or state.get('snapshot', {}).get('deployment'))}",
        f"- **Environment** {clean(settings.get('environment'), 'No live environment selected')}",
        "- [Observations](../live-observations.md) and [transcript](../live-transcript.md) use the session clock. "
        "V identifies a note, D a decision and I an investigation. Inspection times use UTC.",
        "- This local wrap-up uses saved evidence. Reported speech, sampled screen evidence, model inferences and isolated reproductions carry different levels of certainty.",
    ]
    if state.get("parent"):
        lines.append(f"- Linked follow-up to {clean(state['parent'])}.")
    for item in state.get("changes", []):
        lines.append(f"- **Revalidate** {clean(item)}.")
    for item in notes["limitations"]:
        lines.append(f"- **Coverage gap** {clean(item)}")
    for item in notes["excluded_segments"]:
        lines.append(f"- **Excluded** {clean(item['time_range'])} · {clean(item['reason'])}")
    counts = Counter(j["status"] for j in jobs)
    lines += [
        "",
        "## Summary",
        "",
        f"{len(observations)} observations · {len(decisions)} decisions · {len(jobs)} investigations.",
        "",
        " · ".join(f"{n} {s}" for s, n in sorted(counts.items())) or "No investigations recorded.",
    ]
    if observations:
        lines.extend(
            [
                "",
                "Review first — "
                + " · ".join(f"{n['note_id']} {clean(n['title'])}" for n in observations[:3]),
            ]
        )
    if number > 1:
        lines += [
            "",
            "### Changes since the previous report",
            "",
            ", ".join(changes(index, previous))
            or "No changes to saved observations, decisions or investigations.",
        ]
    lines += ["", "## Prioritized findings", ""]
    if observations:
        lines += [
            "Priorities are proposals. Confirm scope and severity before scheduling work.",
            "",
            "| ID | Priority | Finding | Page or view |",
            "|---|---|---|---|",
        ]
        for n in observations:
            lines.append(
                f"| {n['note_id']} | {clean(proposed(n))} | {clean(n['title'])} | {clean(n['ui_location'])} |"
            )
    else:
        lines.append(
            "No observations recorded. Check transcript coverage before drawing conclusions."
        )
    lines += ["", "## Page and section index", ""]
    views = {}
    for n in observations:
        views.setdefault(clean(n["ui_location"]), []).append(n["note_id"])
    lines += [f"- {view} — {', '.join(ids)}" for view, ids in views.items()] or [
        "No pages identified."
    ]
    lines += ["", "## Findings and proposed changes", ""]
    for n in observations:
        ref = n["note_id"]
        review = findings.get(ref, {})
        where = clean(n["ui_location"], "the original view once confirmed")
        linked = [j["id"] for j in jobs if j.get("note_id") == ref]
        lines += [
            f"### {ref} · {clean(n['title'])}",
            "",
            f"- **Source** {n['session_time']} · {where}",
            f"- **Reported** {clean(n['spoken_feedback'])}",
            f"- **Observed on screen** {clean(n['observed_evidence'])}",
            f"- **Current behavior** {clean(n['current_behavior'])}",
            f"- **Impact and use case** {clean(n.get('promise_touched') or review.get('impact'), 'Confirm the effect on the reviewer’s task.')}",
            f"- **Proposed priority** {clean(proposed(n))} · {clean(n['priority_hint'] or review.get('rationale'), 'Severity and workarounds are unconfirmed.')}",
            f"- **Requested outcome** {clean(n['requested_change'])}",
            f"- **Analyst proposal** {clean(review.get('proposal') or n['target_placement'], 'Confirm the intended control and scope.')}",
            f"- **Verify** Repeat the recorded task in {where}. "
            + (
                clean(review["verification"])
                if review.get("verification")
                else "Compare the result with the requested outcome. Check another example before extending the finding."
            ),
        ]
        if linked:
            lines.append(f"- **Investigation evidence** {', '.join(linked)}")
        if n.get("stills"):
            lines.append(
                f"- **Captured frames** {', '.join(clean(x) for x in n['stills'])} (review before sharing)"
            )
        lines.append("")
    lines += ["## Investigation results", ""]
    if not jobs:
        lines.append("No independent checks completed.")
    for j in jobs:
        finding = j.get("answer") or j.get("reason")
        if j.get("action") and j.get("answer"):
            finding = "Direct inspection. See private evidence for the full result."
        lines += [
            f"### {j['id']} · {j['status']} · {j.get('note_id') or 'Direct question'}",
            "",
            clean(j["question"]),
            "",
            f"**Research finding** {clean(finding, 'Incomplete. No conclusion recorded.')}",
        ]
        if j.get("target") or j.get("snapshot"):
            lines.append(
                f"- **Target at capture** {clean(j.get('target', {}).get('label'))} · {clean(j.get('created'))}"
            )
            if j.get("snapshot", {}).get("same_revision") is False:
                lines.append(
                    "- **Build mismatch** The selected code differs from the deployed revision. Recheck implementation claims."
                )
        for category in ("verified", "hypothesis", "unresolved"):
            if j.get(category):
                lines.append(f"- **{category.capitalize()}** {clean(j[category])}")
        if j.get("superseded"):
            lines.append("- **Historical** A later correction supersedes this investigation.")
        for citation in j.get("references", []):
            lines.append(f"- {clean(citation)}")
        for op in j.get("operations", []):
            lines.append(
                f"- **Experiment** {clean(op['plan'])} · {clean(op['status'])} · cleanup {clean(op['cleanup'])}."
            )
            if op.get("result"):
                lines.append(
                    f"  - {clean(op['result'].get('summary'), 'See the recorded experiment evidence.')}"
                )
        if j.get("evidence_count"):
            lines.append(
                f"- [Saved evidence and partial results](../investigations/{j['id']}/evidence.jsonl)"
            )
        lines.append("")
    lines += ["## Recorded decisions", ""]
    lines += [
        f"- {d['decision_id']} · {d['session_time']} · {clean(d['topic'])} — {clean(d['decision'])}"
        for d in decisions
    ] or ["No explicit decisions recorded."]
    lines += ["", "## Open questions and next steps", ""]
    outstanding = [
        f"- {n['note_id']} · {clean(n['open_questions'])}"
        for n in observations
        if n["open_questions"]
    ]
    outstanding += [
        f"- {j['id']} · {clean(j.get('unresolved') or j.get('reason'), 'Review incomplete evidence before retrying.')}"
        for j in jobs
        if not j.get("superseded") and (j["status"] != "completed" or j.get("unresolved"))
    ]
    outstanding += [f"- **Check external state** {clean(s)}" for s in state.get("outstanding", [])]
    lines += outstanding or ["No pending questions or unconfirmed operations recorded."]
    lines += [
        "",
        "No tickets or changes to the demonstrated record are implied by this report.",
        "",
    ]
    write_json(root / name.replace(".md", ".json"), index)
    write_private(root / name, "\n".join(lines))
    return name
