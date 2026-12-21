import asyncio
import json
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import live_context
import live_session
import live_store


class LiveContextTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

        # Synthetic product baseline
        self.baseline = self.root / "baseline.md"
        self.baseline.write_text(
            "# ExampleApp Product Baseline\n\n"
            "ExampleApp prepares organized review packets before a reviewer signs off.\n"
            "Missing items must stay visible and requestable in the same workspace.\n",
            encoding="utf-8",
        )

        # Synthetic milestones (active + archived)
        self.specs_dir = self.root / "specs"
        self.specs_dir.mkdir()
        (self.specs_dir / "priority-index.md").write_text(
            "# Priority Document Index\n\n"
            "Adds a Primary and Blocked-by list at the top of each check card.\n",
            encoding="utf-8",
        )
        arch = self.specs_dir / "archive" / "2026-11-01"
        arch.mkdir(parents=True)
        (arch / "initial-upload.md").write_text(
            "# Initial Upload Flow\n\nBasic drag-and-drop PDF uploader.\n",
            encoding="utf-8",
        )

        # Synthetic tickets (markdown headings + table + JSON)
        self.tickets_dir = self.root / "prior"
        self.tickets_dir.mkdir()
        (self.tickets_dir / "issues-by-priority-2026-12-01.md").write_text(
            "# Issues by Priority\n\n"
            "| # | ID | Issue | Priority |\n"
            "|---|---|---|---|\n"
            "| 1 | FB-008 | Checks stay blocked until all rows confirmed | P0 |\n"
            "| 2 | FB-033 | Client statement saved as manually entered | P1 |\n\n"
            "### FB-033 — Client statement saved as manually entered\n\n"
            "Tracked as APP-33. Expected client statements to stay distinct from documents.\n",
            encoding="utf-8",
        )
        (self.tickets_dir / "extra-tickets.json").write_text(
            json.dumps(
                [
                    {
                        "id": "APP-99",
                        "title": "Export audit log as CSV",
                        "priority": "Medium",
                        "description": "Allow downloading reviewer sign-off history.",
                    }
                ]
            ),
            encoding="utf-8",
        )

        # Blocked secret file inside docs dir should never be indexed
        self.docs_dir = self.root / "docs"
        self.docs_dir.mkdir()
        (self.docs_dir / ".env.local").write_text(
            "GEMINI_API_KEY=FAKE_TEST_SECRET_VALUE\n", encoding="utf-8"
        )
        (self.docs_dir / "architecture.md").write_text(
            "# Architecture\n\nThe check runner updates banner counts via SSE.\n",
            encoding="utf-8",
        )

        # Manifest file
        self.manifest = self.root / "context.json"
        self.manifest.write_text(
            json.dumps(
                {
                    "product": "ExampleApp",
                    "session_notes": "Reviewing branch priority-index on staging.",
                    "baseline": ["baseline.md"],
                    "milestones": ["specs"],
                    "tickets": ["prior"],
                    "docs": ["docs"],
                }
            ),
            encoding="utf-8",
        )

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_manifest_loads_all_scopes_and_skips_secrets(self) -> None:
        cfg = live_context.ContextConfig.from_manifest(self.manifest)
        idx = live_context.ProductContextIndex(cfg)
        stats = idx.summary_stats()

        self.assertEqual(stats["product"], "ExampleApp")
        self.assertEqual(stats["milestones_indexed"], 2)
        self.assertGreaterEqual(stats["tickets_indexed"], 3)
        # Ensure .env.local was never indexed
        for doc in idx.documents.values():
            self.assertNotIn(".env", doc.display_path)
            self.assertNotIn("FAKE_TEST_SECRET_VALUE", doc.text)

    def test_startup_brief_excludes_catalogues_but_keeps_product_and_goal(self) -> None:
        cfg = live_context.ContextConfig.from_manifest(self.manifest)
        idx = live_context.ProductContextIndex(cfg)
        brief = idx.build_startup_brief()

        self.assertIn("ExampleApp", brief)
        self.assertIn("Reviewing branch priority-index", brief)
        self.assertNotIn("priority-index (active [", brief)
        self.assertIn("review packets", brief)
        self.assertNotIn("FB-033", brief)
        self.assertNotIn("FB-008", brief)

    def test_ticket_milestone_and_search_tools(self) -> None:
        cfg = live_context.ContextConfig.from_manifest(self.manifest)
        idx = live_context.ProductContextIndex(cfg)

        t = idx.get_ticket("FB-033")
        self.assertTrue(t["found"])
        self.assertIn("APP-33", t["external_refs"])
        self.assertTrue(t["sections"])

        # Lookup by external ref resolves to FB-033
        t_ext = idx.get_ticket("APP-33")
        self.assertTrue(t_ext["found"])
        self.assertEqual(t_ext["ticket_id"], "FB-033")

        m = idx.get_milestone("priority-index")
        self.assertTrue(m["found"])
        self.assertFalse(m["archived"])
        self.assertIn("Blocked-by", m["content"])

        s = idx.search_context("banner counts SSE", scope="docs")
        self.assertGreaterEqual(s["count"], 1)
        self.assertIn("architecture.md", s["results"][0]["source"])

    def test_read_context_file_blocks_outside_paths(self) -> None:
        cfg = live_context.ContextConfig.from_manifest(self.manifest)
        idx = live_context.ProductContextIndex(cfg)

        res = idx.read_context_file("/etc/passwd")
        self.assertFalse(res["found"])

        ok = idx.read_context_file("architecture.md", start_line=1, end_line=10)
        self.assertTrue(ok["found"])
        self.assertIn("SSE", ok["content"])

    def test_foundations_subproject_specs_recency_and_code_search(self) -> None:
        import os

        # Create subproject spec, newer spec, INDEX.md, foundation doc, and source code
        subproj = self.specs_dir / "feedback-review"
        subproj.mkdir()
        newer = subproj / "facts-per-person.md"
        newer.write_text("# Facts Per Person\n\nNew active spec in subproject.\n", encoding="utf-8")
        older = self.specs_dir / "old-spec.md"
        older.write_text("# Old Spec\n\nOlder root spec.\n", encoding="utf-8")
        os.utime(older, (1700000000, 1700000000))
        os.utime(newer, (1800000000, 1800000000))

        (self.specs_dir / "INDEX.md").write_text(
            "## Project — feedback-review\n- [feedback-review/facts-per-person.md](feedback-review/facts-per-person.md) — Updated 2026-12-08.\n\n"
            "## Archived\n- [archive/old.md](archive/old.md)\n",
            encoding="utf-8",
        )
        foundation = self.root / "charter.md"
        foundation.write_text("# Product Charter\n\nCore foundation goals.\n", encoding="utf-8")

        src_dir = self.root / "src"
        src_dir.mkdir()
        (src_dir / "checks.ts").write_text(
            "export function renderCheckBanner(pendingCount: number) {\n"
            "  return `Updating checks (${pendingCount})`;\n"
            "}\n",
            encoding="utf-8",
        )

        cfg = live_context.ContextConfig(
            product="ExampleApp",
            baseline_paths=[self.baseline],
            foundation_paths=[foundation],
            milestone_paths=[self.specs_dir],
            ticket_paths=[self.tickets_dir],
            code_paths=[src_dir],
        )
        idx = live_context.ProductContextIndex(cfg)
        brief = idx.build_startup_brief()
        self.assertIn("Core foundation goals", brief)
        self.assertNotIn("Active Specs & Projects Map", brief)
        self.assertNotIn("archive/old.md", brief)
        self.assertNotIn("Source code indexed", brief)

        recent = idx.list_recent_specs(limit=10)
        self.assertIn("feedback-review", recent["projects"])
        self.assertEqual(recent["specs"][0]["project"], "feedback-review")
        self.assertIn("facts-per-person", recent["specs"][0]["slug"])

        filtered = idx.list_recent_specs(project="feedback-review")
        self.assertEqual(filtered["count"], 1)

        code_hits = idx.search_code("renderCheckBanner", path_prefix="src/")
        self.assertEqual(code_hits["count"], 1)
        self.assertEqual(code_hits["matches"][0]["line"], 1)
        self.assertIn("checks.ts", code_hits["matches"][0]["source"])


class LiveStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.out_dir = Path(self.tmp.name) / "session-01"

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_notes_decisions_stills_and_markdown_export(self) -> None:
        store = live_store.LiveSessionStore(
            self.out_dir,
            product="ExampleApp",
            model="gemini-4-live",
            context_stats={"documents_total": 4, "milestones_indexed": 2, "tickets_indexed": 10},
        )
        still_name = store.save_still(b"\x89PNG\r\n\x1a\nfake", label="V001", ext="png")
        self.assertIsNotNone(still_name)
        self.assertIsNotNone(store.resolve_frame_path(still_name))
        self.assertIsNone(store.resolve_frame_path("../secret.txt"))

        note = store.log_feedback_note(
            title="Filter drawer closes unexpectedly",
            ui_location="Cases -> Step 4 -> Filter toolbar",
            observed_evidence="Drawer collapsed when clicking second tag.",
            spoken_feedback="I wanted to select two tags without reopening.",
            requested_change="Keep drawer open until Apply is clicked.",
            category="usability",
            priority_hint="P1",
            related_ticket_id="FB-033",
            still_filename=still_name,
        )
        self.assertEqual(note.note_id, "V001")

        updated = store.update_feedback_note(
            "V001", priority_hint="P0", open_questions="Confirm Escape key behavior."
        )
        self.assertIsNotNone(updated)
        self.assertEqual(updated.priority_hint, "P0")

        store.record_decision(
            topic="Filter apply button",
            decision="Add explicit Apply button",
            related_note_id="V001",
        )
        store.record_excluded_segment(reason="Opened terminal", time_range="00:02:10-00:02:40")
        store.append_transcript("User", "Let's look at Step 4.")
        store.append_transcript("User", "The filter drawer keeps closing.")
        store.append_transcript("Interviewer", "Should it stay open until you click Apply?")
        files = store.finish_session()

        obs = Path(files["observations"]).read_text(encoding="utf-8")
        self.assertIn("## 1. COVERAGE AND LIMITATIONS", obs)
        self.assertIn("### V001 — Filter drawer closes unexpectedly", obs)
        self.assertIn("`FB-033`", obs)
        self.assertIn("D001", obs)
        self.assertIn("Opened terminal", obs)
        self.assertIn(still_name, obs)

        tr = Path(files["transcript"]).read_text(encoding="utf-8")
        self.assertIn("Let's look at Step 4. The filter drawer keeps closing.", tr)
        self.assertIn("Interviewer:", tr)

    def test_refuses_existing_session_without_allow_existing(self) -> None:
        live_store.LiveSessionStore(self.out_dir, product="ExampleApp", model="gemini-4-live")
        with self.assertRaises(FileExistsError):
            live_store.LiveSessionStore(self.out_dir, product="ExampleApp", model="gemini-4-live")


class LiveSessionHelperTests(unittest.TestCase):
    def test_redact_secret_and_env_parsing(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            env_file = Path(td) / ".env.test"
            env_file.write_text(
                "# comment\nexport GEMINI_API_KEY='test-key-value-999'\n",
                encoding="utf-8",
            )
            parsed = live_session.load_env_file(env_file)
            self.assertEqual(parsed["GEMINI_API_KEY"], "test-key-value-999")
            self.assertEqual(
                live_session.redact_secret("failed with test-key-value-999!", "test-key-value-999"),
                "failed with [REDACTED]!",
            )

    def test_bridge_tool_execution_offline(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            baseline = root / "base.md"
            baseline.write_text("# Demo\nPromise: fast triage.\n", encoding="utf-8")
            cfg = live_context.ContextConfig(product="Demo", baseline_paths=[baseline])
            idx = live_context.ProductContextIndex(cfg)
            store = live_store.LiveSessionStore(root / "out", product="Demo", model="gemini-4-live")
            bridge = live_session.LiveInterviewBridge(
                api_key="dummy-key",
                model="gemini-4-live",
                voice=None,
                system_instruction="Test",
                context_index=idx,
                store=store,
            )
            bridge.latest_jpeg = b"\xff\xd8\xff\xe0fakejpeg"

            async def _run() -> None:
                res, sched = await bridge.execute_tool("search_context", {"query": "fast triage"})
                self.assertEqual(sched, "WHEN_IDLE")
                self.assertGreaterEqual(res["count"], 1)

                res2, sched2 = await bridge.execute_tool(
                    "log_feedback_note",
                    {"title": "Slow spinner", "spoken_feedback": "Takes too long."},
                )
                self.assertEqual(sched2, "SILENT")
                self.assertEqual(res2["note_id"], "V001")
                self.assertTrue(res2["still_captured"].endswith(".jpg"))

            asyncio.run(_run())

    def test_protocol_selection_defaults_to_openai_and_preserves_gemini(self) -> None:
        self.assertEqual(live_session.DEFAULT_LIVE_MODEL, "gpt-live-1.2")
        self.assertEqual(live_session.select_protocol("gpt-live-1.2"), "webrtc")
        self.assertEqual(live_session.select_protocol("gemini-live-duplex-1"), "interactions")
        self.assertEqual(live_session.select_protocol("gemini-live-1"), "interactions")
        self.assertEqual(live_session.select_protocol("gemini-4-live"), "bidi")
        self.assertFalse(
            live_session.supports_discrete_text_input("gemini-live-duplex-1", "interactions")
        )
        self.assertTrue(live_session.supports_discrete_text_input("gemini-4-live", "bidi"))
        tools = live_session.build_interactions_tools()
        names = {t["name"] for t in tools}
        self.assertEqual({"lookup_product", "recall_session"}, names)

    def test_interactions_event_handler_handles_transcripts_and_function_calls(self) -> None:
        class DummyEvent:
            def __init__(self, **kw):
                self.__dict__.update(kw)

        class DummyConn:
            def __init__(self):
                self.sent = []

            async def send(self, payload):
                self.sent.append(payload)

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            baseline = root / "base.md"
            baseline.write_text("# Demo\nPromise: reliable triage.\n", encoding="utf-8")
            cfg = live_context.ContextConfig(product="Demo", baseline_paths=[baseline])
            idx = live_context.ProductContextIndex(cfg)
            store = live_store.LiveSessionStore(
                root / "out", product="Demo", model="gemini-live-duplex-1"
            )
            bridge = live_session.LiveInterviewBridge(
                api_key="dummy-key",
                model="gemini-live-duplex-1",
                system_instruction="Test",
                context_index=idx,
                store=store,
            )
            bridge.latest_jpeg = b"\xff\xd8\xff\xe0fakejpeg"
            conn = DummyConn()

            async def _run() -> None:
                await bridge._handle_interactions_event(
                    conn,
                    DummyEvent(
                        event_type="output.transcript.start", transcript_id="tr_0", source="user"
                    ),
                )
                await bridge._handle_interactions_event(
                    conn,
                    DummyEvent(
                        event_type="output.transcript.delta",
                        transcript_id="tr_0",
                        text="Checking step 4.",
                        transcription_type="final",
                    ),
                )
                await bridge._handle_interactions_event(
                    conn,
                    DummyEvent(
                        event_type="function_call",
                        call_id="call_1",
                        name="log_feedback_note",
                        arguments={"title": "Missing badge", "spoken_feedback": "No badge shown."},
                    ),
                )
                if bridge.bg_tasks:
                    await asyncio.gather(*list(bridge.bg_tasks))

            asyncio.run(_run())
            self.assertEqual(len(store.note_order), 1)
            self.assertEqual(len(conn.sent), 1)
            self.assertEqual(conn.sent[0]["event_type"], "function_result")
            self.assertEqual(conn.sent[0]["call_id"], "call_1")
            self.assertTrue(conn.sent[0]["result"]["ok"])

    def test_start_live_script_syntax(self) -> None:
        import subprocess

        script = SCRIPTS_DIR / "start_live.sh"
        self.assertTrue(script.is_file())
        proc = subprocess.run(["bash", "-n", str(script)], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)


if __name__ == "__main__":
    unittest.main()
