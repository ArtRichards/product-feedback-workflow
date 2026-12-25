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
from live.recording import Frame
from live.research import ResearchTools
from live.workers import SCHEMAS, ProviderError, TextModel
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
            "Please check the saved order and tell me which price the order uses and why",
            "Could you inspect the revision and explain what changed",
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
            "The popup says check the card and tell me which amount to use",
            "I check the numbers and the two values don't match",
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

    def test_ordinary_product_language_is_neither_a_command_nor_a_request(self):
        for phrase in (
            "I need your email field to accept a plus sign.",
            "The form never saves your feedback.",
            "The survey never shows any questions.",
            "A team member can't submit any feedback.",
            "The tooltip says “Do you want to delete this?”",
            "The tooltip says Do you want to delete this?",
            "I want to go back to design.",
            "Where did my filters go?",
        ):
            with self.subTest(phrase=phrase):
                self.assertFalse(invited(phrase, strict=True))
                self.assertFalse(invited(phrase))
                self.assertEqual(split_command(phrase), (None, phrase))
        self.assertFalse(invited("Can you stop talking?", strict=True))
        self.assertFalse(invited("Can you make this button easier to find?", strict=True))
        self.assertFalse(invited("Can you", strict=True))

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


class AnthropicTests(unittest.IsolatedAsyncioTestCase):
    async def test_private_key_file_is_optional_and_stays_server_side(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict("os.environ", {}, clear=True):
            path = Path(tmp) / "private-token"
            env = Path(tmp) / ".env"
            env.write_text(f"ANTHROPIC_KEY_FILE={path}\n")
            args = parse_args(["--env-file", str(env)])
            self.assertFalse(Settings(args).public()["available"]["anthropic"])
            path.write_text("test-only-secret\n")
            settings = Settings(args)
            self.assertEqual(await settings.key("anthropic"), "test-only-secret")
            self.assertNotIn(str(path), str(settings.public()))
            self.assertNotIn("test-only-secret", str(settings.public()))
            path.write_text("malformed\nsecond-line")
            self.assertFalse(Settings(args).public()["available"]["anthropic"])
            with patch.dict("os.environ", {"ANTHROPIC_API_KEY": "override"}):
                self.assertEqual(await Settings(args).key("anthropic"), "override")

    async def test_text_only_settings_and_key_isolation(self):
        args = parse_args(["--text-provider", "anthropic"])
        with patch.dict("os.environ", {}, clear=True):
            settings = Settings(args)
            self.assertFalse(settings.public()["available"]["anthropic"])
            with self.assertRaisesRegex(ValueError, "ANTHROPIC_API_KEY"):
                await settings.key("anthropic")
        with patch.dict("os.environ", {"ANTHROPIC_API_KEY": "private-key"}, clear=True):
            settings = Settings(args)
            public = settings.public()
            self.assertNotIn("private-key", str(public))
            self.assertEqual(await settings.key("anthropic"), "private-key")
            self.assertTrue(public["available"]["anthropic"])
            self.assertNotIn("anthropic", public["live"])
            self.assertEqual(public["text_provider"], "anthropic")
            self.assertEqual(public["text"]["anthropic"], "claude-sonnet-5-6")

    async def test_messages_with_structured_results_and_optional_stills(self):
        worker = TextModel("anthropic", "claude-sonnet-5-6", "private-key")
        for schema, expected in (
            ("observation", {"observations": []}),
            ("brief", {"markdown": "Test"}),
            ("research", {"answer": "Test", "references": [1]}),
        ):
            images = {3: b"\x89PNGtest"} if schema == "observation" else None
            response = {
                "stop_reason": "end_turn",
                "content": [
                    {"type": "thinking", "thinking": "ignored"},
                    {"type": "text", "text": json.dumps(expected)},
                ],
            }
            with patch("live.workers._post_json", return_value=response) as post:
                result = await worker.json("Instructions", {"x": 1}, images, schema=schema)
            self.assertEqual(result, expected)
            _, url, headers, body = post.await_args.args
            self.assertEqual(url, "https://api.anthropic.com/v1/messages")
            self.assertEqual(headers["x-api-key"], "private-key")
            self.assertNotIn("private-key", str(body))
            self.assertEqual(body["model"], worker.model)
            self.assertEqual(body["system"], "Instructions")
            self.assertEqual(body["output_config"]["format"]["schema"], SCHEMAS[schema])
            content = body["messages"][0]["content"]
            self.assertEqual(json.loads(content[0]["text"]), {"x": 1})
            if images:
                self.assertEqual(content[1]["text"], "Screen for speech part 3")
                source = content[2]["source"]
                self.assertEqual(source["media_type"], "image/png")
                self.assertEqual(base64.b64decode(source["data"]), images[3])
            else:
                self.assertEqual(len(content), 1)

    async def test_incomplete_response_is_rejected(self):
        worker = TextModel("anthropic", "claude-sonnet-5-6", "private-key")
        response = {"stop_reason": "max_tokens", "content": [{"type": "text", "text": "{}"}]}
        with (
            patch("live.workers._post_json", return_value=response),
            self.assertRaisesRegex(ProviderError, "did not complete"),
        ):
            await worker.json("Instructions", {}, schema="research")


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
        await self.live.fragment("Interviewer", "Try a ", start_ms=1000, end_ms=1210)
        await self.live.fragment("Interviewer", "clearer label.", start_ms=1210, end_ms=1610)
        await self.live.handle({"type": "progress", "id": self.live.permit_id, "played_ms": 640})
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

    async def test_interrupted_held_reply_commits_only_played_words_then_replays_whole(self):
        adapter = OpenAILive(self.live)
        await self.live.handle({"type": "reply", "reply_id": 7, "active": True})
        for start, end, chunk in [
            (1200, 1400, "First."),
            (1400, 3200, " Second."),
            (3200, 4200, " Third."),
        ]:
            await adapter.event(
                {
                    "type": "session.output_transcript.delta",
                    "delta": chunk,
                    "start_ms": start,
                    "end_ms": end,
                }
            )
        await self.live.handle({"type": "reply", "reply_id": 7, "active": False})
        await self.live.handle({"type": "replay", "reply_id": 7})
        permit = self.live.permit_id
        await self.live.handle(
            {"type": "playback", "active": True, "held": True, "reply_id": 7, "id": permit}
        )
        await self.live.handle(
            {
                "type": "playback",
                "active": False,
                "interrupted": True,
                "reply_id": 7,
                "id": permit,
                "played_ms": 288,
            }
        )
        self.assertIn("First.", self.store.transcript[-1].text)
        self.assertNotIn("Second", self.store.transcript_path.read_text())
        self.assertNotIn("Third", self.store.events_path.read_text())
        self.assertEqual(self.live.last_played, "First.")
        await self.live.handle({"type": "replay", "reply_id": 7})
        permit = self.live.permit_id
        await self.live.handle(
            {"type": "playback", "active": True, "held": True, "reply_id": 7, "id": permit}
        )
        await self.live.handle(
            {
                "type": "playback",
                "active": False,
                "id": permit,
                "reply_id": 7,
                "played_ms": 3000,
                "complete": True,
            }
        )
        self.assertEqual(self.live.last_played, "First. Second. Third.")
        self.assertEqual(self.store.transcript_path.read_text().count("Third."), 1)
        ends = [
            event["payload"]
            for event in map(json.loads, self.store.events_path.read_text().splitlines())
            if event["event_type"] == "playback" and not event["payload"]["playing"]
        ]
        self.assertEqual([e["played_ms"] for e in ends], [288, 3000])
        self.assertEqual(ends[0]["reply_id"], ends[1]["reply_id"])
        self.assertNotEqual(ends[0]["id"], ends[1]["id"])

    async def test_interrupted_untimed_reply_is_marked_uncertain_until_completed(self):
        await self.live.fragment("Interviewer", "Only record on complete replay.")
        await self.live.replay()
        await self.live.playback(True, held=True)
        await self.live.playback(False, interrupted=True)
        self.assertNotIn("Only record", self.store.transcript_path.read_text())
        self.assertIn("interrupted", self.store.transcript_path.read_text())
        self.assertFalse(self.live.last_played)
        await self.live.replay()
        await self.live.playback(True, held=True)
        await self.live.playback(False)
        self.assertEqual(self.live.last_played, "Only record on complete replay.")

    async def test_expired_reply_cannot_replay_or_authorise_the_next_one(self):
        await self.live.handle({"type": "reply", "reply_id": 1, "active": True})
        await self.live.fragment("Interviewer", "Old reply.")
        await self.live.handle({"type": "reply", "reply_id": 1, "active": False})
        await self.live.handle({"type": "reply", "reply_id": 2, "active": True})
        await self.live.handle({"type": "replay", "reply_id": 1})
        self.assertFalse(self.live.policy.open)
        await self.live.fragment("Interviewer", "Next reply.")
        await self.live.handle({"type": "replay", "reply_id": 2})
        await self.live.handle(
            {
                "type": "playback",
                "active": True,
                "held": True,
                "id": self.live.permit_id,
                "reply_id": 2,
            }
        )
        await self.live.handle(
            {
                "type": "playback",
                "active": False,
                "complete": True,
                "id": self.live.permit_id,
                "reply_id": 2,
                "played_ms": 550,
            }
        )
        self.assertEqual(self.live.last_played, "Next reply.")

    async def test_muted_reply_is_shown_and_recorded_only_when_heard(self):
        await self.live.fragment("User", "The export button is hidden.")
        await self.settle()
        await self.live.fragment("Interviewer", "Maybe move it ")
        await self.live.fragment("Interviewer", "to the toolbar.")
        self.assertFalse(self.live.policy.open)
        self.assertEqual(
            self.messages()[-1],
            {"type": "muted", "text": "Maybe move it to the toolbar.", "reply_id": None},
        )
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

    async def test_late_observer_cannot_override_newer_ui_or_reopen_the_gate(self):
        started, release = asyncio.Event(), asyncio.Event()

        async def late(*args, **kwargs):
            started.set()
            await release.wait()
            return {
                "frequency": "proactive",
                "mode": "design",
                "addressed": True,
                "observations": [{"title": "Missing selection"}],
            }

        self.model.json.side_effect = late
        await self.live.fragment("User", "My selection is missing.")
        await self.live.flush_speech()
        self.live.recorder.flush()
        await asyncio.wait_for(started.wait(), 2)
        await self.live.handle({"type": "policy", "frequency": "listen", "mode": "discovery"})
        release.set()
        await self.settle()
        self.assertEqual(self.live.policy.settings(), {"frequency": "listen", "mode": "discovery"})
        self.assertFalse(self.live.policy.open)
        self.assertNotIn("permission", [msg["type"] for msg in self.messages()])
        self.assertEqual(self.store.notes["V001"].title, "Missing selection")

    async def test_ui_choice_during_unsettled_speech_takes_precedence(self):
        self.model.json.return_value = {"addressed": True, "observations": []}
        await self.live.fragment("User", "A second opinion would be helpful.")
        await self.live.handle({"type": "policy", "frequency": "listen"})
        await self.settle()
        self.assertFalse(self.live.policy.open)
        await self.live.fragment("User", "Switch to proactive.")
        await self.live.handle({"type": "policy", "frequency": "quiet"})
        await self.settle()
        self.assertEqual(self.live.policy.frequency, "quiet")

    async def test_mode_change_in_listen_only_keeps_the_prior_frequency(self):
        await self.live.settings(frequency="conversational")
        for text in ("Just listen for a bit.", "Let's do a design review.", "You can talk again."):
            await self.live.fragment("User", text)
            await self.settle()
        self.assertEqual(
            self.live.policy.settings(), {"mode": "design", "frequency": "conversational"}
        )

    async def test_local_product_feedback_is_never_lost_to_invitation_detection(self):
        self.live.worker = None
        await self.live.settings(frequency="listen")
        phrases = [
            "The survey never shows any questions.",
            "I need your email field to accept a plus sign.",
            "The form never saves your feedback.",
            "Can you make this button easier to find?",
            "The tooltip says “Do you want to delete this?”",
            "I want to go back to design.",
        ]
        for text in phrases:
            await self.live.fragment("User", text)
            await self.settle()
        self.assertEqual([n.spoken_feedback for n in self.store.notes.values()], phrases)
        self.assertNotIn("permission", [m["type"] for m in self.messages()])
        self.assertEqual(self.live.policy.mode, "feedback")
        self.live.protocol = "local"
        await self.live.handle({"type": "rehearse", "text": "Any questions?"})
        await self.settle()
        self.assertEqual(self.store.notes["V007"].spoken_feedback, "Any questions?")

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
        await self.live.fragment(
            "User", "For this part treat it as a critique and hold everything."
        )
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

    async def test_continuation_cancels_deadline_before_the_second_segment_settles(self):
        self.live.recorder.delays = (0.05, 0.15)
        await self.live.fragment("User", "The list is missing...")
        await self.live.flush_speech()
        await asyncio.sleep(0.06)
        await self.live.fragment("User", "my")
        # Pass the original deadline while the next phrase is still in flight.
        await asyncio.sleep(0.12)
        self.model.json.assert_not_called()
        await self.live.fragment("User", " selection.")
        await self.settle()
        self.model.json.assert_awaited_once()
        self.assertEqual(
            self.model.json.await_args.args[1]["latest_user_speech"],
            "The list is missing... my selection.",
        )

    async def test_two_views_in_one_thought_keep_their_own_evidence(self):
        self.live.recorder.delays = (2, 10)
        frames = [Frame(b"first-page", "00:00:01"), Frame(b"next-page", "00:00:04")]
        self.live.recorder.frame = AsyncMock(side_effect=frames)
        self.model.json.return_value = {
            "observations": [
                {"title": "Missing logo", "source_part": 2},
                {"title": "Missing header", "source_part": 1},
                {"title": "Ambiguous", "source_part": None},
            ]
        }
        await self.live.fragment("User", "The header is missing from the list.")
        await self.live.flush_speech()
        self.store.started_monotonic -= 3
        await self.live.fragment("User", "The invoice has no logo.")
        await self.settle()
        self.assertEqual(self.live.recorder.frame.await_count, 2)
        self.model.json.assert_awaited_once()
        self.assertIsNone(self.model.json.await_args.args[2])
        for nid, expected, timestamp in (
            ("V001", b"next-page", "00:00:03"),
            ("V002", b"first-page", "00:00:00"),
        ):
            note = self.store.notes[nid]
            self.assertEqual(note.session_time, timestamp)
            self.assertEqual(len(note.stills), 1)
            self.assertEqual(self.store.resolve_frame_path(note.stills[0]).read_bytes(), expected)
        self.assertEqual(self.store.notes["V003"].stills, [])

    async def test_explicitly_unmatched_note_does_not_claim_a_still(self):
        self.live.recorder.send_stills = True
        self.live.recorder.frame = AsyncMock(return_value=Frame(b"unrelated", "00:00:02"))
        self.model.json.return_value = {
            "observations": [
                {"title": "Earlier screen", "source_part": None, "observed_evidence": "Unverified"}
            ]
        }
        await self.live.fragment("User", "The problem happened on a different screen.")
        await self.settle()
        self.assertEqual(self.store.notes["V001"].stills, [])
        self.assertFalse(self.store.notes["V001"].observed_evidence)

    async def test_text_provider_uses_original_screen_numbers_and_never_renumbers_gaps(self):
        worker = TextModel("openai", "fake", "dummy")
        raw = {"output": [{"type": "message", "content": [{"type": "output_text", "text": "{}"}]}]}
        with patch("live.workers.openai_post", new=AsyncMock(return_value=raw)) as post:
            await worker.json("Observer", {}, {1: b"one", 3: b"three"}, schema="observation")
        content = post.await_args.args[2]["input"][0]["content"]
        self.assertEqual(
            [item["text"] for item in content[1::2]],
            ["Screen for speech part 1", "Screen for speech part 3"],
        )
        self.assertEqual(
            [base64.b64decode(item["image_url"].split(",")[1]) for item in content[2::2]],
            [b"one", b"three"],
        )

    async def test_missing_frame_does_not_shift_image_numbers(self):
        self.live.recorder.delays = (2, 10)
        self.live.recorder.send_stills = True
        self.live.recorder.frame = AsyncMock(side_effect=[None, Frame(b"second", "00:00:04")])
        self.model.json.return_value = {
            "observations": [
                {"title": "No frame", "source_part": 1, "observed_evidence": "Not verified"},
                {"title": "Second view", "source_part": 2, "observed_evidence": "Logo"},
                {"title": "No such view", "source_part": 9, "observed_evidence": "Invented"},
            ]
        }
        await self.live.fragment("User", "The header is missing.")
        await self.live.flush_speech()
        await self.live.fragment("User", "I can see the logo.")
        await self.settle()
        self.assertEqual(self.model.json.await_args.args[2], {2: b"second"})
        self.assertEqual(self.store.notes["V002"].observed_evidence, "Logo")
        for nid in ("V001", "V003"):
            self.assertFalse(self.store.notes[nid].stills)
            self.assertFalse(self.store.notes[nid].observed_evidence)

    async def test_embedded_command_switches_and_keeps_the_feedback(self):
        self.live.worker = None
        await self.live.fragment("User", "The header is wrong. Let's switch to design review.")
        await self.settle()
        await self.live.fragment("User", "What do you think?")
        await self.settle()
        self.assertEqual(self.live.policy.mode, "design")
        self.assertEqual(
            [n.spoken_feedback for n in self.store.notes.values()], ["The header is wrong."]
        )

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

    async def test_live_delegation_gives_sonnet_context_and_tools(self):
        source = self.root / "display.ts"
        source.write_text("export const rows = selectedEntries; // visible selections")
        history = self.root / "archive"
        history.mkdir()
        (history / "choice.md").write_text("The selections belong on the review screen.")
        self.live.context = ProductContextIndex(
            ContextConfig(code_paths=[source], milestone_paths=[history])
        )
        self.live.worker = TextModel("anthropic", "claude-sonnet-5-6", "fake")
        provider = OpenAILive(self.live)
        self.live.provider = provider
        provider.socket = AsyncMock()
        provider.ready = True
        self.store.append_transcript("User", "The review screen shows several selections.")
        await self.live.fragment("User", "How does that fit with our earlier decisions?")
        self.assertEqual(provider.requested, -1)

        def tool(name, identifier, **args):
            return {"type": "tool_use", "name": name, "input": args, "id": identifier}

        responses = [
            {
                "stop_reason": "tool_use",
                "content": [
                    {"type": "thinking", "thinking": "test", "signature": "preserve"},
                    tool("search_sources", "a", scope="code", query="selections"),
                    tool(
                        "search_sources",
                        "b",
                        scope="milestones",
                        query="selections",
                        include_archived=True,
                    ),
                ],
            },
            {"stop_reason": "tool_use", "content": [tool("read_match", "c", reference=1)]},
            {
                "stop_reason": "end_turn",
                "content": [
                    {"type": "text", "text": '{"answer":"Supported.","references":[3,2,2,99,0]}'}
                ],
            },
        ]
        with patch("live.workers._post_json", side_effect=responses) as post:
            await provider.event(
                {
                    "type": "session.delegation.created",
                    "delegation": {"id": "delegated", "target": "client"},
                }
            )
            await asyncio.gather(*self.live.bg_tasks)
        self.assertEqual(post.await_count, 3)
        body = post.await_args.args[3]
        self.assertEqual(body["messages"][1]["content"][0]["signature"], "preserve")
        payload = json.loads(body["messages"][0]["content"][0]["text"])
        self.assertEqual(payload["selected_briefs"], {"product": "A small product brief."})
        self.assertIn("review screen shows", body["messages"][0]["content"][0]["text"])
        self.assertEqual([r["tool_use_id"] for r in body["messages"][2]["content"]], ["a", "b"])
        result = self.live.retrievals[-1]["result"]
        self.assertEqual(len(result["references"]), 2)
        self.assertIn("display.ts", result["references"][0])
        self.assertIn("archived", result["references"][1])
        self.assertEqual(result["searches"][1]["archived"], 1)
        self.assertIn("live_delegation", self.store.events_path.read_text())
        self.assertNotIn("selectedEntries", self.store.events_path.read_text())
        sent = json.loads(provider.socket.send.await_args.args[0])
        self.assertEqual(sent["delegation_id"], "delegated")
        self.assertIn("Supported.", sent["content"])
        provider.closed.set()
        self.live.worker = self.model

    async def test_research_tools_stay_in_scope_and_stop_on_pause(self):
        tools = ResearchTools(self.index, "baseline", lambda: not self.live.paused)
        self.assertEqual(tools.scopes, ["baseline"])
        calls = [
            {"name": "search_sources", "input": {"scope": "code", "query": "selection"}, "id": "a"},
            {"name": "read_match", "input": {"reference": 1, "path": "/tmp/outside"}, "id": "b"},
        ]
        self.assertEqual([r["content"] for r in await tools.run(calls)], ["[]", "[]"])
        self.assertEqual(tools.evidence, [])
        self.live.paused = True
        with self.assertRaises(TimeoutError):
            await tools.run(calls)
        self.live.paused = False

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
