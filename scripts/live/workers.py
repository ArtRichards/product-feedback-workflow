"""Independent, bounded text tasks. Only the session controller commits their outputs."""

from __future__ import annotations

import asyncio
import base64
import json
import re
from typing import Any

from live_context import ProductContextIndex

from .config import ROOT

OBSERVER = (ROOT / "prompts/10-observer.md").read_text(encoding="utf-8")
RESEARCH = (ROOT / "prompts/11-research.md").read_text(encoding="utf-8")


NOTE_FIELDS = (
    "title",
    "ui_location",
    "observed_evidence",
    "spoken_feedback",
    "requested_change",
    "current_behavior",
    "open_questions",
    "note_id",
)


def object_schema(properties):
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": properties,
        "required": list(properties),
    }


# Keep the schemas identical for both text providers. Null means "leave unchanged".
SCHEMAS = {
    "brief": object_schema({"markdown": {"type": "string"}}),
    "research": object_schema(
        {
            "answer": {"type": "string"},
            "references": {"type": "array", "items": {"type": "integer"}},
        }
    ),
    "observation": object_schema(
        {
            "focus": {"type": "string"},
            "decision": {"type": "string"},
            "clarify": {"type": "boolean"},
            "addressed": {"type": "boolean"},
            "mode": {"type": "string", "enum": ["", "feedback", "discovery", "design"]},
            "frequency": {
                "type": "string",
                "enum": ["", "listen", "quiet", "conversational", "proactive", "resume"],
            },
            "observations": {
                "type": "array",
                "items": object_schema(
                    {
                        **{field: {"type": ["string", "null"]} for field in NOTE_FIELDS},
                        "source_part": {"type": ["integer", "null"]},
                    }
                ),
            },
        }
    ),
}


class ProviderError(RuntimeError):
    """A message safe to display. Never forward provider payloads or credentials."""


async def openai_post(endpoint: str, key: str, body: dict) -> dict:
    import httpx2

    try:
        async with httpx2.AsyncClient(timeout=22.0) as client:
            response = await client.post(
                f"https://api.openai.com/v1/{endpoint}",
                headers={"Authorization": f"Bearer {key}"},
                json=body,
            )
            response.raise_for_status()
            return response.json()
    except httpx2.HTTPStatusError as exc:
        status = exc.response.status_code
        reason = {
            401: "check the API key",
            403: "check model access",
            429: "check quota and rate limits",
            400: "check model, voice and request settings",
        }.get(status, "try again later")
        parameter = ""
        try:
            raw = exc.response.json()["error"].get("param")
            if isinstance(raw, str) and re.fullmatch(r"[a-zA-Z0-9.\[\]_-]{1,60}", raw):
                parameter = f" for {raw}"
        except (ValueError, KeyError, TypeError, AttributeError):
            pass
        raise ProviderError(f"OpenAI returned {status}{parameter}. Please {reason}.") from None
    except (httpx2.HTTPError, ValueError):
        raise ProviderError("Could not reach OpenAI or read its response.") from None


class TextModel:
    """One explicit model for preparation, observation or research, never automatic failover."""

    def __init__(self, provider: str, model: str, key: str):
        self.provider, self.model, self.key = provider, model, key

    async def json(
        self,
        instructions: str,
        payload: dict,
        images: dict[int, bytes] | None = None,
        *,
        schema: str,
    ) -> dict:
        data = json.dumps(payload, ensure_ascii=False)
        shape = SCHEMAS[schema]
        try:
            if self.provider == "openai":
                content = [{"type": "input_text", "text": data}]
                for number, image in (images or {}).items():
                    content.append(
                        {"type": "input_text", "text": f"Screen for speech part {number}"}
                    )
                    mime = "image/png" if image.startswith(b"\x89PNG") else "image/jpeg"
                    url = f"data:{mime};base64," + base64.b64encode(image).decode("ascii")
                    content.append({"type": "input_image", "image_url": url})
                response = await openai_post(
                    "responses",
                    self.key,
                    {
                        "model": self.model,
                        "store": False,
                        "instructions": instructions,
                        "input": [{"role": "user", "content": content}],
                        "text": {
                            "format": {
                                "type": "json_schema",
                                "name": schema,
                                "strict": True,
                                "schema": shape,
                            }
                        },
                        "max_output_tokens": 2600,
                    },
                )
                raw = "".join(
                    c["text"]
                    for item in response.get("output", [])
                    for c in item.get("content", [])
                    if c.get("type") == "output_text"
                )
            elif self.provider == "gemini":
                from google import genai
                from google.genai import types

                parts = [types.Part.from_text(text=data)]
                for number, image in (images or {}).items():
                    parts.append(types.Part.from_text(text=f"Screen for speech part {number}"))
                    mime = "image/png" if image.startswith(b"\x89PNG") else "image/jpeg"
                    parts.append(types.Part.from_bytes(data=image, mime_type=mime))
                async with genai.Client(api_key=self.key).aio as client:
                    result = await client.models.generate_content(
                        model=self.model,
                        contents=parts,
                        config=types.GenerateContentConfig(
                            system_instruction=instructions,
                            response_mime_type="application/json",
                            response_json_schema=shape,
                            max_output_tokens=3500,
                        ),
                    )
                    raw = result.text
            else:
                raise ProviderError("Select a text model to refine this brief.")
            obj = json.loads(raw)
            if not isinstance(obj, dict):
                raise ValueError()
            return obj
        except ProviderError:
            raise
        except Exception:
            raise ProviderError(f"{self.model} did not return usable structured output.") from None


def observation_fields(raw: dict[str, Any], *, visual: bool) -> dict[str, str]:
    fields = {k: raw[k].strip()[:1200] for k in NOTE_FIELDS if isinstance(raw.get(k), str)}
    if not visual:
        fields.pop("observed_evidence", None)
    if "note_id" in fields:
        fields["note_id"] = fields["note_id"].upper()
    return fields


def verbatim(text: str) -> dict:
    return {"observations": [{"title": text.splitlines()[0][:90], "spoken_feedback": text}]}


async def observe(
    model: TextModel | None,
    text: str,
    memory: dict,
    images: dict[int, bytes] | None,
    context: str,
    parts: list[dict],
) -> dict:
    if model is None:
        return verbatim(text)
    result = await asyncio.wait_for(
        model.json(
            OBSERVER,
            {
                "brief": context,
                "working_memory": memory,
                "latest_user_speech": text,
                "speech_parts": parts if len(parts) > 1 else [],
            },
            images,
            schema="observation",
        ),
        timeout=20,
    )
    rows = result.get("observations")
    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
        raise ProviderError("No valid observation list. Preserved the original feedback.")
    cleaned = []
    for row in rows[:12]:
        source = row.get("source_part")
        # Legacy single-note responses omitted this field. Explicit null is
        # different: the observer could not establish a reliable match.
        if "source_part" not in row and len(rows) == len(parts) == 1:
            source = 1
        if type(source) is not int or not 1 <= source <= len(parts):
            source = None
        fields = observation_fields(row, visual=source in (images or {}))
        cleaned.append({**fields, "source_part": source})
    result["observations"] = cleaned
    return result


async def research(
    index: ProductContextIndex,
    model: TextModel | None,
    question: str,
    memory: dict,
    scope: str = "all",
) -> dict:
    """Return small attributed answers. Never let a model read an arbitrary file."""
    historical = bool(
        re.search(r"\b(archived?|historical|previous version|old spec)\b", question, re.I)
    )
    if scope == "all" and re.search(
        r"\b(source code|handler|implementation|in code)\b", question, re.I
    ):
        scope = "code"
    hits = await asyncio.to_thread(
        index.search_context, question, scope, include_archived=historical
    )
    docs = hits["results"]
    if not docs:
        return {"answer": "No matching evidence in the selected sources.", "references": []}
    answer = "\n".join(d["excerpt"] for d in docs)
    if model:
        result = await asyncio.wait_for(
            model.json(
                RESEARCH,
                {
                    "question": question,
                    "current_task": memory,
                    "excerpts": docs,
                },
                schema="research",
            ),
            timeout=12,
        )
        if isinstance(result.get("answer"), str) and result["answer"].strip():
            answer = result["answer"].strip()
            refs = result.get("references")
            if isinstance(refs, list) and refs:
                docs = [d for n, d in enumerate(docs, 1) if n in refs]
    refs = [
        f"{d['source'][:100]} L{d['lines']} ({d['modified_date']}{', archived' if d['archived'] else ''})"
        for d in docs
    ]
    return {"answer": answer[:600], "references": refs}
