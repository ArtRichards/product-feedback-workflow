"""Replay both providers' event contracts. No account, media device or network."""

from __future__ import annotations

import asyncio
import base64
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from live.config import Settings
from live.gemini import GeminiLive
from live.openai_live import OpenAILive
from live.policy import Policy, command, invited, split_command
from live.workers import ProviderError, TextModel
from live_context import ContextConfig, ProductContextIndex
from live_session import LiveInterviewBridge, parse_args
from live_store import LiveSessionStore


class SpeakingTests(unittest.TestCase):
    def test_voice_commands_and_one_off_opinion(self):
        for phrase in (
            "Let's switch into design review.",
            "Switch to design review mode",
            "Go back to design review",
        ):
            self.assertEqual(command(phrase), {"mode": "design"})
        self.assertEqual(command("Back to taking feedback."), {"mode": "feedback"})
        self.assertEqual(command("Just listen for a while"), {"frequency": "listen"})
        self.assertIsNone(command("What do you think?"))
        self.assertIsNone(command("The page says switch to design review"))
        self.assertTrue(invited("What do you think?", strict=True))
        self.assertFalse(invited("I wonder if a button goes here?"))
        self.assertFalse(invited('"Could you save?"'))
        self.assertFalse(invited("This is confusing..."))
        self.assertFalse(invited("Where is that field?", strict=True))

    def test_invitations_and_commands_in_the_speakers_own_words(self):
        for phrase in (
            "I'm not sure about this layout, what do you think?",
            "Any thoughts?",
            "I'd like your opinion on this.",
            "Go ahead and ask.",
            "What do you think? I'm leaning towards the dropdown.",
        ):
            self.assertTrue(invited(phrase, strict=True), phrase)
        for phrase in ("Would it be better as a dropdown?", "Am I missing something?"):
            self.assertTrue(invited(phrase), phrase)
            self.assertFalse(invited(phrase, strict=True), phrase)
        for phrase in (
            "The filters reset when I go back.",
            "When you click this it loses the selection.",
            "Check boxes are misaligned.",
            "Listen, the header is broken.",
        ):
            self.assertFalse(invited(phrase), phrase)
        for phrase, choice in (
            ("Let's do a design review", {"mode": "design"}),
            ("Let's switch into design review for this next part.", {"mode": "design"}),
            ("Just listen for a bit.", {"frequency": "listen"}),
            ("Be quiet for a minute", {"frequency": "listen"}),
            ("Okay you can talk again", {"frequency": "resume"}),
            ("You can be more conversational now", {"frequency": "conversational"}),
            ("Can you be a bit less chatty", {"frequency": "quiet"}),
        ):
            self.assertEqual(command(phrase), choice, phrase)
        self.assertEqual(
            split_command("The header is wrong. Let's switch to design review."),
            ({"mode": "design"}, "The header is wrong."),
        )
        self.assertEqual(
            command("okay that's enough of that let's switch to design review"), {"mode": "design"}
        )
        for phrase in (
            "Listen, the header is broken.",
            "I have feedback.",
            "The design review last week covered this.",
            "It should go back to the list.",
            "Stop the timer when I leave.",
        ):
            self.assertIsNone(command(phrase), phrase)

    def test_interviewer_key_override_and_suffix_guard(self):
        env = {"OPENAI_API_KEY": "test-user-key-aaaa", "OPENAI_INTERVIEW_KEY_SUFFIX": "bbbb"}
        with patch.dict("os.environ", env, clear=True):
            settings = Settings(parse_args([]))
            self.assertTrue(settings.key_mismatch)
            self.assertFalse(settings.public()["available"]["openai"])
            with self.assertRaisesRegex(ValueError, "does not match"):
                asyncio.run(settings.key("openai"))
            with patch.dict("os.environ", {"OPENAI_INTERVIEW_API_KEY": "test-specific-key-bbbb"}):
                settings = Settings(parse_args([]))
                self.assertEqual(asyncio.run(settings.key("openai")), "test-specific-key-bbbb")
                self.assertNotIn("bbbb", str(settings.public()))

    def test_permit_expires(self):
        policy = Policy()
        self.assertFalse(policy.open)
        policy.grant("ask")
        self.assertTrue(policy.open)
        policy.deadline = time.monotonic() - 1
        self.assertFalse(policy.open)
        with self.assertRaises(ValueError):
            Policy("invalid", "quiet")

    def test_credential_isolation(self):
        with patch.dict("os.environ", {"OPENAI_API_KEY": "fake-openai"}, clear=True):
            settings = Settings(parse_args([]))
            self.assertNotIn("fake-openai", str(settings.public()))
            self.assertTrue(settings.public()["available"]["openai"])
            self.assertFalse(settings.public()["available"]["gemini"])
            self.assertEqual(settings.provider, "openai")
            self.assertEqual(
                Settings(parse_args(["--model", "gemini-live-duplex-1"])).provider, "gemini"
            )
            self.assertEqual(Settings(parse_args(["--protocol", "bidi"])).provider, "gemini")


class RuntimeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        source = self.root / "baseline.md"
        source.write_text("A selection should persist when using the back button.")
        self.index = ProductContextIndex(ContextConfig(product="Demo", baseline_paths=[source]))
        self.model = AsyncMock()
        self.model.model = "fake-text"
        self.model.provider = "openai"
        self.model.json.return_value = {"observations": []}
        self.browser = AsyncMock()
        self.store = LiveSessionStore(self.root / "session", product="Demo", model="gpt-live-1.2")
        self.live = LiveInterviewBridge(
            api_key="fixture-key",
            model="gpt-live-1.2",
            context_index=self.index,
            store=self.store,
            worker=self.model,
            system_instruction="Be quiet.",
            browser=self.browser,
            selected={"product": {"text": "A small product brief."}},
        )
        self.live.status = "connected"
        self.live.recorder.delays = (0, 0)

    async def asyncTearDown(self):
        await self.live.finish()

    async def settle(self):
        await self.live.flush_speech()
        self.live.recorder.flush()
        if self.live.recorder.jobs:
            await asyncio.gather(*self.live.recorder.jobs)

    def messages(self):
        return [
            json.loads(c.args[0])
            for c in self.browser.send.await_args_list
            if isinstance(c.args[0], str)
        ]

    async def test_observer_records_during_silence_then_updates_matching_note(self):
        self.model.json.side_effect = [
            {
                "focus": "Approval list",
                "observations": [
                    {
                        "title": "Selection lost",
                        "open_questions": "Which action?",
                        "observed_evidence": "I see it",
                    },
                    {"title": "Reset controls", "requested_change": "Move reset"},
                    {"title": "Date not visible"},
                ],
            },
            {
                "observations": [
                    {"note_id": "V001", "spoken_feedback": "Only on Back.", "open_questions": ""}
                ],
                "decision": "Preserve selected rows.",
            },
        ]
        await self.live.fragment(
            "User", "Selection lost, reset is hard to find and the date is gone."
        )
        await self.settle()
        self.assertEqual(self.store.note_order, ["V001", "V002", "V003"])
        self.assertFalse(self.store.notes["V001"].observed_evidence)
        self.assertFalse(self.live.policy.open)
        self.store.started_monotonic -= 600
        await self.live.fragment("User", "For V001 it happens only on Back.")
        await self.settle()
        self.assertEqual(len(self.store.notes), 3)
        self.assertEqual(self.store.notes["V001"].spoken_feedback, "Only on Back.")
        self.assertFalse(self.store.notes["V001"].open_questions)
        self.assertEqual(self.store.decisions[0].related_note_id, "V001")
        self.assertEqual(
            self.model.json.await_args.args[1]["working_memory"]["active"]["id"], "V001"
        )
        self.live.connection = 2
        prompt = self.live.instructions()
        self.assertIn("A small product brief", prompt)
        self.assertIn("V001", prompt)
        self.assertIn("Only on Back", prompt)
        self.assertNotIn("selection should persist", prompt)
        self.assertEqual(
            json.loads((self.store.output_dir / "working-memory.json").read_text())["pending"], []
        )

    async def test_independent_speakers_and_suppressed_transcript(self):
        await self.live.fragment("Interviewer", "Uninvited remarks")
        await self.live.fragment("User", "What do you ")
        await self.live.fragment("User", "think?")
        self.assertTrue(self.live.policy.open)
        await self.live.playback(True)
        await self.live.fragment("Interviewer", "Try a ")
        await self.live.fragment("Interviewer", "clearer label.")
        await self.settle()
        await self.live.fragment("User", "I meant the cancel label.")
        await self.settle()
        self.assertFalse(self.live.policy.open)
        self.assertFalse(self.live.playing)
        self.assertEqual(self.live.policy.frequency, "quiet")
        await self.live.fragment("Interviewer", "Still talking")
        tr = self.store.transcript_path.read_text()
        self.assertNotIn("Uninvited", tr)
        self.assertNotIn("Still talking", tr)
        self.assertIn("Try a clearer label. [interrupted]", tr)
        self.assertIn("What do you think?", tr)

    async def test_muted_reply_is_shown_and_recorded_only_when_heard(self):
        await self.live.fragment("User", "The export button is hidden.")
        await self.settle()
        await self.live.fragment("Interviewer", "Maybe move it ")
        await self.live.fragment("Interviewer", "to the toolbar.")
        self.assertFalse(self.live.policy.open)
        self.assertEqual(self.messages()[-1], {"type": "muted", "text": "Maybe move it to the toolbar."})
        self.assertNotIn("toolbar", self.store.transcript_path.read_text())
        self.assertEqual(self.store.events_path.read_text().count('"suppressed"'), 1)
        await self.live.handle({"type": "replay"})
        permit = self.messages()[-1]
        self.assertEqual((permit["reason"], permit["held"]), ("replay", True))
        await self.live.handle(
            {"type": "playback", "active": True, "id": permit["id"], "held": True}
        )
        await self.live.handle({"type": "playback", "active": False, "id": permit["id"]})
        self.assertIn("Maybe move it to the toolbar.", self.store.transcript_path.read_text())
        self.assertFalse(self.live.policy.open)

    async def test_continuing_after_a_question_keeps_the_invitation(self):
        await self.live.fragment("User", "What do you think?")
        await self.live.flush_speech()
        await self.live.fragment("User", "I'm leaning towards the dropdown.")
        self.assertTrue(self.live.policy.open)
        self.assertNotIn("interrupt", [m["type"] for m in self.messages()])
        await self.live.flush_speech()
        self.live.last_flush -= 10
        await self.live.fragment("User", "Next, the sidebar.")
        self.assertFalse(self.live.policy.open)

    async def test_observer_confirms_a_missed_invitation_and_command(self):
        self.model.json.return_value = {"observations": [], "addressed": True}
        await self.live.fragment("User", "Honestly I could use a second pair of eyes on this one.")
        self.assertFalse(self.live.policy.open)
        await self.live.fragment("Interviewer", "The label is ambiguous.")
        await self.settle()
        self.assertTrue(self.live.policy.open)
        permit = next(m for m in reversed(self.messages()) if m["type"] == "permission")
        self.assertTrue(permit["held"])
        await self.live.handle(
            {"type": "playback", "active": True, "id": permit["id"], "held": True}
        )
        await self.live.handle({"type": "playback", "active": False, "id": permit["id"]})
        self.assertIn("The label is ambiguous.", self.store.transcript_path.read_text())
        self.model.json.return_value = {"observations": [], "mode": "design", "frequency": "listen"}
        await self.live.fragment("User", "For this part treat it as a critique and hold everything.")
        await self.settle()
        self.assertEqual(self.live.policy.settings(), {"mode": "design", "frequency": "listen"})
        self.model.json.return_value = {"observations": [], "frequency": "resume"}
        await self.live.fragment("User", "Right, I'm done thinking, over to you.")
        await self.settle()
        self.assertEqual(self.live.policy.frequency, "quiet")

    async def test_a_thought_with_pauses_becomes_one_observation(self):
        self.live.recorder.delays = (0.05, 0.4)
        self.model.json.return_value = {"observations": [{"title": "Selection lost"}]}
        await self.live.fragment("User", "The list is missing...")
        await self.live.flush_speech()
        await asyncio.sleep(0.15)
        self.model.json.assert_not_called()
        await self.live.fragment("User", "my selection.")
        await self.live.flush_speech()
        await asyncio.sleep(0.15)
        await asyncio.gather(*self.live.recorder.jobs)
        self.model.json.assert_awaited_once()
        payload = self.model.json.await_args.args[1]
        self.assertEqual(payload["latest_user_speech"], "The list is missing... my selection.")
        self.assertEqual(self.store.note_order, ["V001"])
        await self.live.fragment("User", "Also the date is gone.")
        await self.live.flush_speech()
        await self.live.pause()
        self.assertEqual(self.store.notes["V002"].spoken_feedback, "Also the date is gone.")

    async def test_embedded_command_switches_and_keeps_the_feedback(self):
        self.live.worker = None
        await self.live.fragment("User", "The header is wrong. Let's switch to design review.")
        await self.settle()
        await self.live.fragment("User", "What do you think?")
        await self.settle()
        self.assertEqual(self.live.policy.mode, "design")
        self.assertEqual([n.spoken_feedback for n in self.store.notes.values()], ["The header is wrong."])

    async def test_mode_switches_do_not_create_feedback(self):
        for phrase in ("Switch into design review.", "Just listen for a while."):
            await self.live.fragment("User", phrase)
            await self.settle()
        self.assertEqual(self.live.policy.settings(), {"mode": "design", "frequency": "listen"})
        self.model.json.assert_not_called()
        await self.live.handle({"type": "ask"})
        self.assertTrue(self.live.policy.open)
        await self.live.playback(True)
        await self.live.playback(False)
        self.assertFalse(self.live.policy.open)

    async def test_slow_observer_preserves_time_of_evidence(self):
        async def late_observation(*args, **kwargs):
            self.store.started_monotonic -= 12
            return {"observations": [{"title": "Missing field"}], "decision": "Restore the field"}

        self.model.json.side_effect = late_observation
        self.live.latest_jpeg = b"\xff\xd8example"
        await self.live.fragment("User", "Please restore the field.")
        await self.settle()
        note = self.store.notes["V001"]
        self.assertIn("00-00-00", note.stills[0])
        self.assertEqual(self.store.decisions[0].session_time, "00:00:00")
        self.assertEqual(note.session_time, "00:00:00")
        self.assertEqual(self.store.elapsed_hhmmss(), "00:00:12")

    async def test_delayed_observer_does_not_overwrite_a_manual_correction(self):
        note = self.store.log_feedback_note(title="Selection")
        started, release = asyncio.Event(), asyncio.Event()

        async def late_observation(*args, **kwargs):
            started.set()
            await release.wait()
            return {"observations": [{"note_id": note.note_id, "title": "Superseded"}]}

        self.model.json.side_effect = late_observation
        await self.live.fragment("User", "I meant the selected rows.")
        await self.live.flush_speech()
        await started.wait()
        await self.live.handle(
            {"type": "edit", "id": "V001", "fields": {"title": "Selection on Back"}}
        )
        release.set()
        await self.settle()
        self.assertEqual(note.title, "Selection on Back")

    async def test_still_is_correlated_and_never_sent_without_opt_in(self):
        self.live.sharing = True
        self.model.json.return_value = {"observations": [{"title": "Stuck"}]}
        await self.live.fragment("User", "I am stuck.")
        await self.live.flush_speech()
        await asyncio.sleep(0.01)
        key = next(m["request_id"] for m in self.messages() if m["type"] == "capture")
        png = base64.b64encode(b"\x89PNG\r\n\x1a\nframe").decode()
        await self.live.handle({"type": "still", "request_id": "stale", "data": png})
        self.assertFalse(self.store.note_order)
        await self.live.handle({"type": "still", "request_id": key, "data": png})
        await self.settle()
        self.assertTrue(self.store.notes["V001"].stills)
        self.assertIsNone(self.model.json.await_args.args[2])

    async def test_privacy_discards_frames_and_late_work(self):
        self.live.sharing = True
        await self.live.fragment("User", "A note before stopping.")
        await self.live.flush_speech()
        await asyncio.sleep(0.01)
        await self.live.pause()
        await self.live.handle({"type": "note", "text": "Never store this."})
        await self.live.fragment("User", "Never store this.")
        await self.live.handle({"type": "still", "request_id": "late", "data": "invalid"})
        await self.live.finish()
        self.assertFalse(self.live.sharing)
        self.assertFalse(self.live.policy.open)
        self.assertFalse(list(self.store.frames_dir.iterdir()))
        self.assertEqual(len(self.store.excluded_segments), 1)
        self.assertNotIn("Never store this", self.store.events_path.read_text())

    async def test_close_includes_final_input_but_does_not_start_a_reply(self):
        provider = OpenAILive(self.live)
        self.live.provider = provider

        async def close():
            await provider.event(
                {"type": "session.input_transcript.delta", "delta": " stay selected."}
            )
            await provider.event(
                {"type": "session.output_transcript.delta", "delta": "Not played."}
            )
            await provider.event(
                {"type": "session.closed", "reason": "close_requested", "usage": {"seconds": 2}}
            )

        provider.close = close
        await self.live.fragment("User", "I want these rows to")
        await self.live.finish()
        transcript = self.store.transcript_path.read_text()
        self.assertIn("I want these rows to stay selected.", transcript)
        self.assertNotIn("Not played.", transcript)
        self.assertNotIn("permission", [msg["type"] for msg in self.messages()])

    async def test_save_drains_observer_and_is_idempotent(self):
        self.model.json.return_value = {"observations": [{"title": "Final thought"}]}
        await self.live.fragment("User", "Keep the last observation.")
        await self.live.finish()
        await self.live.finish()
        self.assertIn("Final thought", self.store.observations_path.read_text())
        self.assertEqual(self.store.events_path.read_text().count('"session_finished"'), 1)
        self.assertNotIn(
            "fixture-key",
            str([p.read_text() for p in self.store.output_dir.iterdir() if p.is_file()]),
        )
        with self.assertRaises(FileExistsError):
            LiveSessionStore(
                self.store.output_dir, product="Test", model="local", allow_existing=True
            )

    async def test_stale_research_cannot_reopen_speech(self):
        event = asyncio.Event()

        async def late(*args, **kwargs):
            await event.wait()
            return {"answer": "Old news", "references": [1]}

        self.model.json.side_effect = late
        job = asyncio.create_task(self.live.lookup("selection button"))
        await asyncio.sleep(0.01)
        await self.live.fragment("User", "Next, new issue.")
        event.set()
        self.assertFalse(await job)
        self.assertFalse(self.live.retrievals)
        self.assertFalse(self.live.policy.open)
        self.model.json.side_effect = None

    async def test_manual_edits_and_malformed_tool_calls(self):
        await self.live.execute_tool(
            "log_feedback_note", {"title": "Original", "open_questions": "Question"}
        )
        result, _ = await self.live.safe_tool(
            "update_feedback_note", {"note_id": "v001", "open_questions": "", "title": "Corrected"}
        )
        self.assertTrue(result["ok"])
        self.assertEqual(self.store.notes["V001"].title, "Corrected")
        self.assertFalse(self.store.notes["V001"].open_questions)
        for args in ({"note_id": "V099"}, None, {"note_id": 2}, {}):
            result, _ = await self.live.safe_tool("update_feedback_note", args)
            self.assertIn("error", result)

    async def test_gemini_interim_tool_errors_and_duplicate_delivery(self):
        conn = AsyncMock()
        gemini = GeminiLive(self.live)
        await gemini.event(
            conn,
            SimpleNamespace(event_type="output.transcript.start", source="user", transcript_id="t"),
        )
        for typ in ("interim", "final"):
            await gemini.event(
                conn,
                SimpleNamespace(
                    event_type="output.transcript.delta",
                    text=typ,
                    transcription_type=typ,
                    transcript_id="t",
                ),
            )
        self.assertEqual(self.live.pending, "final")
        for _ in range(2):
            await gemini.event(
                conn,
                SimpleNamespace(
                    event_type="function_call", call_id="1", name="lookup_product", arguments=None
                ),
            )
        await asyncio.gather(*self.live.bg_tasks)
        conn.send.assert_awaited_once()
        self.assertTrue(conn.send.await_args.args[0]["is_error"])
        self.assertEqual(conn.send.await_args.args[0]["call_id"], "1")

    async def test_openai_sideband_replay_and_silent_results(self):
        provider = OpenAILive(self.live)
        self.live.provider = provider
        provider.socket = AsyncMock()
        provider.ready = True
        for _ in range(2):
            await provider.event(
                {
                    "type": "session.input_transcript.delta",
                    "event_id": "u",
                    "delta": "selection button",
                }
            )
            await provider.event(
                {
                    "type": "session.delegation.created",
                    "event_id": "d",
                    "delegation": {"id": "a", "target": "client"},
                }
            )
        self.assertEqual(self.live.pending, "selection button")
        self.model.json.return_value = {"answer": "Keep selection.", "references": [1]}
        await asyncio.gather(*self.live.bg_tasks)
        messages = [json.loads(c.args[0]) for c in provider.socket.send.await_args_list]
        self.assertEqual([m["type"] for m in messages], ["session.thinking.append"] * 2)
        self.assertTrue(all(m["delegation_id"] == "a" for m in messages))
        self.assertFalse(self.live.policy.open)
        provider.closed.set()
        self.model.json.return_value = {"observations": []}

    async def test_explicit_source_request_does_not_depend_on_delegation(self):
        provider = OpenAILive(self.live)
        self.live.provider = provider
        provider.socket = AsyncMock()
        provider.ready = True
        self.model.json.return_value = {"answer": "Selection is retained.", "references": [1]}
        await self.live.fragment("User", "Can you check the documents for me? ")
        await self.live.fragment("User", "Should the selection persist?")
        await asyncio.gather(*self.live.bg_tasks)
        self.assertEqual(len(self.live.retrievals), 1)
        self.model.json.assert_awaited_once()
        data = json.loads(provider.socket.send.await_args.args[0])
        self.assertEqual(data["type"], "session.commentary.append")
        self.assertIsNone(data["delegation_id"])
        self.assertIn("baseline.md", data["content"])
        self.model.json.return_value = {"observations": []}
        provider.closed.set()

    async def test_failed_worker_preserves_raw_words(self):
        self.model.json.side_effect = ProviderError("Model failed")
        await self.live.fragment("User", "Missing header")
        await self.settle()
        self.assertEqual(self.store.notes["V001"].spoken_feedback, "Missing header")
        self.assertTrue(self.store.limitations)

    async def test_text_model_body_is_isolated_and_storage_off(self):
        worker = TextModel("openai", "text", "synthetic")
        result = {
            "output": [
                {
                    "type": "message",
                    "content": [{"type": "output_text", "text": '{"observations":[]}'}],
                }
            ]
        }
        with patch("live.workers.openai_post", new=AsyncMock(return_value=result)) as client:
            response = await worker.json("JSON", {"goal": "test"}, schema="observation")
            self.assertEqual(response, {"observations": []})
            endpoint, key, body = client.await_args.args
            self.assertEqual(endpoint, "responses")
            self.assertFalse(body["store"])
            self.assertEqual(body["text"]["format"]["type"], "json_schema")
            self.assertTrue(body["text"]["format"]["strict"])
            self.assertNotIn(key, str(body))
            self.assertNotIn("tools", body)
