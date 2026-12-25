"""Read-only research tools for one delegated question over a selected in-memory index."""

from __future__ import annotations

import asyncio
import json

from live_context import ProductContextIndex

from .connectors import Unavailable


class ResearchTools:
    MAX_ROUNDS = 3
    MAX_CALLS = 8

    def __init__(self, index: ProductContextIndex, scope: str, current, investigation=None):
        self.index = index
        self.current = current
        self.investigation = investigation
        if investigation:
            self.MAX_ROUNDS = 5
            self.MAX_CALLS = 14
        self.scopes = sorted(
            name for name in index.source_counts if scope == "all" or name == scope
        )
        self.evidence = []
        self.trace = []

    def definitions(self):
        definitions = (
            [
                {
                    "name": "search_sources",
                    "description": (
                        "Search one enabled collection for a short phrase, UI label or identifier. "
                        "Code searches implementation. Milestones includes plans and decisions. "
                        "Set include_archived for past or completed work. Try another term if needed."
                    ),
                    "input_schema": {
                        "type": "object",
                        "properties": {
                            "scope": {"type": "string", "enum": self.scopes},
                            "query": {"type": "string"},
                            "include_archived": {"type": "boolean"},
                        },
                        "required": ["scope", "query"],
                        "additionalProperties": False,
                    },
                },
                {
                    "name": "read_match",
                    "description": "Read surrounding lines of a previously returned excerpt by number.",
                    "input_schema": {
                        "type": "object",
                        "properties": {"reference": {"type": "integer"}},
                        "required": ["reference"],
                        "additionalProperties": False,
                    },
                },
            ]
            if self.scopes
            else []
        )
        if self.investigation:
            definitions.extend(self.investigation.definitions())
        return definitions

    def before_request(self):
        if not self.current():
            raise TimeoutError
        if self.investigation:
            self.investigation.before_request()

    def _execute(self, name, args):
        if name == "search_sources":
            scope = args.get("scope")
            query = args.get("query")
            if scope not in self.scopes or not isinstance(query, str) or not query.strip():
                return []
            return self.index.search_context(
                query,
                scope,
                limit=5,
                include_archived=args.get("include_archived") is True,
                excerpt_chars=650,
                prefer_active=False,
            )["results"]
        if name == "read_match":
            ref = args.get("reference")
            if type(ref) is not int or not 1 <= ref <= len(self.evidence):
                return []
            hit = self.evidence[ref - 1]
            # Never accept a path from the model. Read only the indexed snapshot.
            doc = self.index.documents.get(f"{hit['scope']}:{hit['source']}")
            if not doc:
                return []
            start, end = map(int, hit["lines"].split("-"))
            lines = doc.text.splitlines()
            start = max(start - 8, 1)
            end = min(end + 8, len(lines))
            excerpt = "\n".join(lines[start - 1 : end])
            if len(excerpt) > 4000:
                position = excerpt.find(hit["excerpt"].strip("…"))
                offset = max(0, position - 1400)
                excerpt = excerpt[offset : offset + 4000]
            return [{**hit, "lines": f"{start}-{end}", "excerpt": excerpt}]
        return []

    async def run(self, calls):
        results = []
        for call in calls:
            if not self.current():
                raise TimeoutError
            args = call.get("input")
            name = call.get("name")
            if not isinstance(args, dict) or len(self.trace) >= self.MAX_CALLS:
                output = "No further searches available. Answer from existing evidence."
            else:
                error = ""
                hits = []
                try:
                    if name in {"search_sources", "read_match"}:
                        hits = await asyncio.to_thread(self._execute, name, args)
                    elif self.investigation:
                        hits = await self.investigation.call(name, args)
                    else:
                        raise Unavailable("This tool is not enabled.")
                except Unavailable as exc:
                    error = str(exc)
                if not self.current():
                    raise TimeoutError
                self.trace.append(
                    {
                        "tool": name
                        if name in {d["name"] for d in self.definitions()}
                        else "invalid",
                        "scope": hits[0]["scope"]
                        if hits
                        else (args.get("scope") if args.get("scope") in self.scopes else None),
                        "matches": len(hits),
                        "archived": sum(hit["archived"] for hit in hits),
                    }
                )
                if self.investigation and name in {"search_sources", "read_match", "search_memory"}:
                    self.trace[-1]["parameters"] = {
                        k: str(v)[:300]
                        for k, v in args.items()
                        if k in {"scope", "query", "include_archived", "reference"}
                    }
                output = []
                for hit in hits:
                    self.evidence.append(hit)
                    output.append({"reference": len(self.evidence), **hit})
                if self.investigation:
                    self.investigation.record(self.trace[-1], output, error)
                if error:
                    output = {"unavailable": error}
            results.append(
                {
                    "type": "tool_result",
                    "tool_use_id": call["id"],
                    "content": json.dumps(output, ensure_ascii=False),
                }
            )
        return results

    def citations(self, refs):
        if not isinstance(refs, list):
            return []
        return [
            self.evidence[i - 1]
            for i in dict.fromkeys(n for n in refs if type(n) is int)
            if 1 <= i <= len(self.evidence)
        ]
