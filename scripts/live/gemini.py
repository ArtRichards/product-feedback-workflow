"""Gemini Live Interactions and classic Bidi. Google SDK imports stay optional."""

from __future__ import annotations

import asyncio
import base64
from contextlib import suppress

from .workers import ProviderError


def build_interactions_tools():
    return [
        {
            "type": "function",
            "name": "lookup_product",
            "description": "Check a specific product fact only if asked or if it changes a material question.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                    "scope": {
                        "type": "string",
                        "enum": [
                            "all",
                            "baseline",
                            "foundations",
                            "docs",
                            "milestones",
                            "tickets",
                            "code",
                        ],
                    },
                },
                "required": ["query"],
            },
        },
        {
            "type": "function",
            "name": "recall_session",
            "description": "Recall a previous note by ID, the current issue or pending questions.",
            "parameters": {"type": "object", "properties": {"note_id": {"type": "string"}}},
        },
    ]


def bidi_tools(types):
    return [
        types.Tool(
            function_declarations=[
                types.FunctionDeclaration(
                    name=item["name"],
                    description=item["description"],
                    parameters_json_schema=item["parameters"],
                    behavior=types.Behavior.NON_BLOCKING,
                )
                for item in build_interactions_tools()
            ]
        )
    ]


class GeminiLive:
    def __init__(self, session):
        self.session = session
        self.bidi = session.protocol == "bidi"
        self.conn = None
        self.speakers = {}
        self.calls = set()

    async def run(self, _offer):
        from google import genai
        from google.genai import types

        client = genai.Client(
            api_key=self.session.api_key, http_options=types.HttpOptions(api_version="v1beta")
        )
        async with client.aio as api:
            if self.bidi:
                await self.run_bidi(api, types)
            else:
                await self.run_interactions(api)

    async def run_interactions(self, api):
        session = self.session
        instructions = session.instructions()
        if session.policy.frequency in ("quiet", "listen"):
            instructions += (
                "\nModel backchannel frequency: LOW.\nModel interruption frequency: LOW."
            )
        options = {
            "model": session.model,
            "store": False,
            "system_instruction": instructions,
            "tools": build_interactions_tools(),
            "response_modalities": ["audio"],
        }
        if session.voice:
            options["generation_config"] = {"speech_config": {"voice": session.voice}}
        interaction = await api.interactions.create(**options)
        async with api.interactions.connect(interaction.id) as conn:
            self.conn = conn
            await session.connected()
            async for event in conn.receive():
                await self.event(conn, event)

    async def event(self, conn, event):
        kind = event.event_type
        tid = getattr(event, "transcript_id", "")
        if kind == "output.audio.append" and event.data:
            await self.session.send_audio(base64.b64decode(event.data))
        elif kind in ("output.audio.interrupt", "output.audio.interrupted"):
            await self.session.interrupt()
        elif kind == "output.transcript.start":
            self.speakers[tid] = "User" if event.source == "user" else "Interviewer"
        elif (
            kind == "output.transcript.delta"
            and getattr(event, "transcription_type", None) != "interim"
        ):
            if tid in self.speakers:
                await self.session.fragment(self.speakers[tid], event.text, segment=tid)
        elif kind == "output.transcript.stop":
            self.speakers.pop(tid, None)
        elif kind == "function_call":
            call_id = event.call_id
            if call_id in self.calls:
                return
            self.calls.add(call_id)
            if (
                kind == "function_call"
                and event.name == "log_feedback_note"
                and isinstance(event.arguments, dict)
                and event.arguments.get("title")
            ):
                # Older sessions may have already extracted this transcript segment.
                await self.session.flush_speech(recorded=True)
            revision = self.session.revision

            async def reply():
                result, _ = await self.session.safe_tool(event.name, event.arguments)
                if self.session.revision != revision and event.name == "lookup_product":
                    result = {"error": "The topic changed."}
                await conn.send(
                    {
                        "event_type": "function_result",
                        "call_id": call_id,
                        "name": event.name,
                        "result": result,
                        "is_error": "error" in result,
                    }
                )

            self.session.spawn(reply())
        elif kind in ("error", "interaction.failed", "reconnection_required"):
            raise ProviderError(
                "Gemini interrupted the call. Reconnect to restore your notes and focus."
            )

    async def run_bidi(self, api, types):
        session = self.session
        speech = None
        if session.voice:
            speech = types.SpeechConfig(
                voice_config=types.VoiceConfig(
                    prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=session.voice)
                )
            )
        config = types.LiveConnectConfig(
            response_modalities=[types.Modality.AUDIO],
            speech_config=speech,
            system_instruction=session.instructions(),
            tools=bidi_tools(types),
            input_audio_transcription=types.AudioTranscriptionConfig(),
            output_audio_transcription=types.AudioTranscriptionConfig(),
            context_window_compression=types.ContextWindowCompressionConfig(
                sliding_window=types.SlidingWindow()
            ),
        )
        async with api.live.connect(model=session.model, config=config) as conn:
            self.conn = conn
            await session.connected()
            while True:
                got_event = False
                async for msg in conn.receive():
                    got_event = True
                    if msg.tool_call:
                        for call in msg.tool_call.function_calls or []:
                            if call.id and call.id in self.calls:
                                continue
                            self.calls.add(call.id)
                            session.spawn(self.bidi_reply(call, types))
                    sc = msg.server_content
                    if not sc:
                        continue
                    if sc.interrupted:
                        await session.interrupt()
                    for speaker, chunk in (
                        ("User", sc.input_transcription),
                        ("Interviewer", sc.output_transcription),
                    ):
                        if chunk and chunk.text:
                            await session.fragment(speaker, chunk.text)
                    if sc.model_turn:
                        for part in sc.model_turn.parts or []:
                            data = part.inline_data
                            if data and data.data and "audio" in (data.mime_type or "audio"):
                                await session.send_audio(data.data)
                if not got_event:
                    return

    async def bidi_reply(self, call, types):
        result, schedule = await self.session.safe_tool(call.name, call.args)
        response = types.FunctionResponse(
            id=call.id,
            name=call.name,
            response=result,
            scheduling=getattr(types.FunctionResponseScheduling, schedule),
        )
        await self.conn.send_tool_response(function_responses=[response])

    async def media(self, data: bytes, video=False):
        if not self.conn:
            return
        if self.bidi:
            from google.genai import types

            if video:
                await self.conn.send_realtime_input(
                    video=types.Blob(data=data, mime_type="image/jpeg")
                )
            else:
                await self.conn.send_realtime_input(
                    audio=types.Blob(data=data, mime_type="audio/pcm;rate=16000")
                )
        else:
            mode = "video" if video else "audio"
            await self.conn.send(
                {
                    "event_type": f"input.{mode}.append",
                    "data": base64.b64encode(data).decode("ascii"),
                }
            )

    async def close(self):
        if self.conn is not None:
            with suppress(Exception):
                await asyncio.wait_for(
                    self.conn.close() if self.bidi else self.conn.cancel(), timeout=1.5
                )
            self.conn = None
