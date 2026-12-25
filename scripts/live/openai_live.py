"""WebRTC carries media. This server-side attachment owns the event stream."""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from collections import deque
from contextlib import suppress
from urllib.parse import quote

from .policy import research_scope
from .workers import ProviderError, openai_post


class OpenAILive:
    def __init__(self, session):
        self.session = session
        self.socket = None
        self.seen = set()
        self.recent = deque()
        self.closed = asyncio.Event()
        self.ready = False
        self.started_at = 0.0
        self.requested = -1
        self.delegation = None

    async def run(self, offer: str):
        from websockets.asyncio.client import connect

        if not isinstance(offer, str) or not offer.startswith("v=0") or len(offer) > 65536:
            raise ProviderError("Could not initialise audio. Reconnect in Chromium.")
        session = self.session
        config = {
            "model": session.model,
            "instructions": session.instructions(),
            "speech_eagerness": "low",
            "store": False,
            # Give our silent acknowledgement time to reach the voice session.
            # A spoken "I'll check" can consume the one permitted answer.
            "delegation": {"type": "client", "acknowledgement_delay_ms": 800},
        }
        if session.voice:
            config["audio"] = {"output": {"voice": session.voice}}
        result = await openai_post(
            "live/sessions",
            session.api_key,
            {
                "session": config,
                "transport": {"type": "webrtc", "sdp": offer},
            },
        )
        session_id = quote(result["session"]["id"], safe="")
        self.started_at = time.monotonic()
        url = f"wss://api.openai.com/v1/live/sessions/{session_id}/attach"
        headers = {"Authorization": f"Bearer {session.api_key}"}
        # Attach before returning SDP. This prevents losing the first transcript.
        async with connect(
            url,
            additional_headers=headers,
            open_timeout=10,
            close_timeout=2,
            max_size=8 * 1024 * 1024,
        ) as ws:
            self.socket = ws
            try:
                await session.send_json({"type": "answer", "sdp": result["transport"]["sdp"]})
                async for raw in ws:
                    await self.event(json.loads(raw))
                    if self.closed.is_set():
                        return
            finally:
                self.socket = None

    async def append(self, kind, content, delegation=None):
        if self.socket and self.ready and not self.closed.is_set():
            await self.socket.send(
                json.dumps(
                    {
                        "type": f"session.{kind}.append",
                        "event_id": uuid.uuid4().hex,
                        "delegation_id": delegation,
                        "content": content,
                    }
                )
            )

    async def event(self, event):
        eid = event.get("event_id")
        if eid:
            if eid in self.seen:
                return
            self.seen.add(eid)
            self.recent.append(eid)
            if len(self.recent) > 4096:
                self.seen.discard(self.recent.popleft())
        kind = event.get("type")
        session = self.session
        if kind == "session.closed":
            self.closed.set()
            session.store.record_event(
                "provider_closed",
                {
                    "connection": session.connection,
                    "reason": event.get("reason"),
                    "seconds": (event.get("usage") or {}).get("seconds"),
                },
            )
        elif session.paused:
            return
        elif session.ending:
            # The microphone is already closed. Keep any final transcription
            # delivered before session.closed without authorising more work.
            if kind == "session.input_transcript.delta":
                session.pending += event.get("delta", "")
        elif kind == "session.started":
            await self.connected()
        elif kind == "error":
            code = str(event.get("error", {}).get("code", "unknown"))
            if not self.ready:
                raise ProviderError("Live session setup was rejected. Check your model and voice.")
            await session.notice(f"Live service notice ({code[:60]}). Check the connection.")
        elif kind in ("session.input_transcript.delta", "session.output_transcript.delta"):
            speaker = "User" if kind == "session.input_transcript.delta" else "Interviewer"
            offset = max(0, event.get("start_ms", 0)) / 1000
            await session.fragment(
                speaker,
                event.get("delta", ""),
                at=self.started_at + offset,
                start_ms=event.get("start_ms"),
                end_ms=event.get("end_ms"),
            )
        elif kind == "session.delegation.created":
            delegation = event["delegation"]
            if delegation["target"] == "client":
                identifier = delegation["id"]
                await self.append("thinking", "", identifier)
                session.store.record_event(
                    "live_delegation", {"connection": session.connection, "topic": session.revision}
                )
                self.request(identifier)

    async def connected(self):
        if not self.ready:
            self.ready = True
            await self.session.connected()

    def request(self, identifier=None):
        # A spoken "check the docs" and a native delegation can describe the
        # same request. Only one worker should research and deliver its result.
        revision = self.session.revision
        if revision != self.requested:
            self.requested = revision
            self.delegation = identifier
            self.session.spawn(self.delegate(revision))
        elif identifier:
            self.delegation = identifier

    async def delegate(self, revision):
        session = self.session
        # Client delegation carries an ID, not a fully transcribed request.
        # Let any trailing deltas arrive before choosing a lookup.
        for _ in range(10):
            await asyncio.sleep(0.16)
            if revision != session.revision or session.paused or session.ending:
                return
            if time.monotonic() - session.last_fragment >= 0.35:
                break
        question = session.latest_question()
        if not question or session.provider is not self:
            return
        scope = research_scope(question) or "all"
        # A delegated research agent chooses its own collections. A transcript
        # fragment mentioning one source must not narrow a multi-source request.
        if session.tool_research and scope != "session":
            scope = "all"
        result = await session.lookup(question, scope)
        if (
            session.provider is not self
            or session.paused
            or revision != session.revision
            or not result
        ):
            return
        content = result["answer"]
        if result.get("references"):
            content += "\nSources: " + ", ".join(result["references"])
        kind = "commentary" if session.policy.invitation and session.policy.open else "thinking"
        await self.append(kind, content[:950], self.delegation)
        session.store.record_event(
            "research_returned",
            {"topic": revision, "channel": kind, "connection": session.connection},
        )

    async def close(self):
        if self.socket and not self.closed.is_set():
            with suppress(Exception):
                await self.socket.send(
                    json.dumps({"type": "session.close", "event_id": uuid.uuid4().hex})
                )
                await asyncio.wait_for(self.closed.wait(), timeout=3)
            if not self.closed.is_set():
                self.session.store.mark_gap(
                    "The provider did not confirm the end of the connection."
                )
