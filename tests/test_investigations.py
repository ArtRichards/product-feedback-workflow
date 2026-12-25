"""Control and recovery scenarios using real local data and an isolated adapter."""

from __future__ import annotations

import asyncio
import json
import os
import signal
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from live.connectors import (
    Capability,
    Connector,
    SourcePage,
    Tool,
    Unavailable,
    normalize_settings,
)
from live.history import Library, details, events, summary
from live.library_actions import make_report, recheck, request_control
from live.sources import select_rows
from live_session import UI, Settings, Workspace, parse_args


class Sources(unittest.TestCase):
    @unittest.skipUnless(sys.version_info >= (3, 11), "SQL limits require Python 3.11")
    def test_select_accepts_joins_and_rejects_escape_writes_and_costly_functions(self):
        tables = {
            "items": {"columns": ["id", "name"], "rows": [[1, "tent"], [2, "anchor"]]},
            "values_read": {"columns": ["item_id", "price"], "rows": [[1, 2], [1, 8], [2, 1]]},
        }
        self.assertEqual(
            select_rows(
                tables,
                "SELECT name,sum(price) FROM items JOIN values_read ON id=item_id GROUP BY name ORDER BY name",
            )["rows"],
            [["anchor", 1], ["tent", 10]],
        )
        self.assertTrue(select_rows(tables, "SELECT * FROM items", row_limit=1)["truncated"])
        for sql in (
            "UPDATE items SET name='x'",
            "SELECT * FROM sqlite_schema",
            "SELECT 1; DELETE FROM items",
            "SELECT load_extension('file')",
            "SELECT randomblob(9999999)",
            "PRAGMA database_list",
            "SELECT * FROM pragma_database_list",
            "SELECT price FROM values_read UNION SELECT name FROM sqlite_master",
        ):
            with self.subTest(sql=sql), self.assertRaises(Unavailable):
                select_rows(tables, sql)


class Fixture(Connector):
    id = "fixture"
    environment = "test"
    label = "Fixture"
    allows_experiments = True
    offline = True
    capabilities = {
        "inspect": Capability("Inspect", "Read the fixture"),
        "sandbox": Capability("Experiment", "Isolated changes"),
    }
    tools = (
        Tool("get_item", "inspect", "Get the current item"),
        Tool("compare", "sandbox", "Compare displayed costs", kind="experiment"),
    )

    def __init__(self):
        self.items = {"1": 100, "2": 200}
        self.copies = {}
        self.started = asyncio.Event()
        self.finish = asyncio.Event()
        self.executions = 0
        self.reads = []
        self.revision = "a"

    def bind(self, location):
        if not location:
            return {}
        if location not in self.items:
            raise Unavailable("Select a fixture.")
        return {"id": location, "location": location, "label": "Item " + location}

    async def inspect(self, tool, args, target):
        self.reads.append(target["id"])
        return {"price": self.items[target["id"]]}

    async def snapshot(self, target, groups):
        return {"revision": self.revision}

    def plan(self, tool, args, target):
        return "Vary the cost in a temporary copy"

    async def experiment(self, tool, args, operation):
        operation.check()
        self.executions += 1
        self.copies[operation.id] = self.items[operation.target["id"]] + 5
        operation.activity("modify", "Changed the copy")
        self.started.set()
        await self.finish.wait()
        return {"summary": "Price increased by 5"}

    async def reconcile(self, operation):
        return {
            "status": "completed" if self.finish.is_set() else "unknown",
            "summary": "Found the existing result.",
        }

    async def cleanup(self, operation):
        self.copies.pop(operation.id, None)
        return True


@unittest.skipUnless(
    __import__("importlib").util.find_spec("websockets"), "requires live dependencies"
)
class RunTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        from live.server import LocalApp

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.manifest = self.root / "sample.json"
        self.manifest.write_text(json.dumps({"product": "Example", "docs": ["docs.md"]}))
        (self.root / "docs.md").write_text("The approval screen shows two prices.")
        args = parse_args(["--provider", "local", "--context-manifest", str(self.manifest)])
        self.workspace = Workspace(args, self.manifest)
        self.fixture = Fixture()
        self.workspace.connectors["fixture"] = self.fixture
        self.library = Library(self.workspace)
        with patch.dict(os.environ, {}, clear=True):
            settings = Settings(args)
        self.app = LocalApp(args, settings, [self.workspace], UI)
        self.addAsyncCleanup(self.app.shutdown)
        self.config = {
            "environment": "fixture",
            "groups": ["inspect", "sandbox"],
            "location": "1",
            "automatic": False,
        }
        self.plan = patch("live.investigations.PLAN_SECONDS", 0.002)
        self.plan.start()
        self.addCleanup(self.plan.stop)

    async def start(self, **extra):
        await self.app.route(
            {"type": "preview", "product": 0, "profile": "general", "objective": "Approve prices"}
        )
        await self.app.route(
            {
                "type": "start",
                "provider": "local",
                "text_provider": "local",
                "mode": "feedback",
                "frequency": "listen",
                "scopes": ["docs"],
                "texts": {"session": "Review approval rules."},
                "include": ["session"],
                "investigations": self.config,
                **extra,
            }
        )
        return self.app.session.coordinator

    async def stop(self, mode):
        await self.app.route({"type": "finish", "mode": mode})
        await asyncio.wait_for(self.app.close(), 4)

    async def experiment(self):
        await self.app.route({"type": "live_tool", "name": "compare", "args": {}})
        await asyncio.wait_for(self.fixture.started.wait(), 2)

    async def test_preserve_original_compare_cleanup_and_report(self):
        run = await self.start()
        await self.experiment()
        self.fixture.finish.set()
        await asyncio.gather(*run.tasks.values())
        await self.stop("graceful")
        self.assertEqual(self.fixture.items, {"1": 100, "2": 200})
        self.assertFalse(self.fixture.copies)
        self.assertFalse(run.outstanding())
        actions = [e["kind"] for e in events(run.journal)]
        self.assertLess(actions.index("plan"), actions.index("modify"))
        self.assertLess(actions.index("modify"), actions.index("cleanup"))
        directory = run.directory
        info = details(directory)
        self.assertEqual(info["status"], "finished")
        report = (directory / "reports" / info["report"]).read_text()
        self.assertIn("Price increased by 5", report)
        self.assertNotIn("unconfirmed", info["outstanding"])

    async def test_stop_now_preserves_existing_evidence_does_not_make_report(self):
        run = await self.start()
        await self.app.session.recorder.manual("One finding", {}, capture=False)
        await self.experiment()
        await self.stop("now")
        self.assertTrue(run.closed)
        self.assertEqual(run.state["status"], "stopped")
        self.assertEqual(details(run.directory)["reports"], [])
        self.assertEqual(details(run.directory)["notes"], 1)
        self.assertTrue(run.outstanding())
        self.assertFalse(self.fixture.finish.is_set())

    async def test_immediate_stop_interrupts_stalled_final_observer(self):
        run = await self.start()
        waiting = asyncio.Event()

        async def drain():
            waiting.set()
            await asyncio.Future()

        with patch.object(self.app.session.recorder, "drain", drain):
            self.app.end("graceful")
            await asyncio.wait_for(waiting.wait(), 1)
            self.app.end("now")
            await asyncio.wait_for(self.app.close(), 1)
        self.assertEqual(summary(run.directory)["status"], "stopped")
        self.assertFalse((run.directory / "reports").exists())

    async def test_direct_delegation_follows_model_tools_and_retains_late_evidence(self):
        run = await self.start()
        from live.workers import TextModel

        run.worker = self.app.session.worker = TextModel("anthropic", "synthetic", "not-a-key")
        started = asyncio.Event()
        proceed = asyncio.Event()

        async def replies(*args):
            data = args[-1]
            if len(data["messages"]) == 1:
                self.assertIn("get_item", [d["name"] for d in data["tools"]])
                started.set()
                await proceed.wait()
                return {
                    "stop_reason": "tool_use",
                    "content": [
                        {"type": "tool_use", "name": "get_item", "input": {}, "id": "call1"}
                    ],
                }
            evidence = json.loads(data["messages"][-1]["content"][0]["content"])
            self.assertIn("100", evidence[0]["excerpt"])
            return {
                "stop_reason": "end_turn",
                "content": [
                    {
                        "type": "text",
                        "text": json.dumps(
                            {
                                "answer": "Observed cost.",
                                "references": [1],
                                "verified": "Read the selected item.",
                                "hypothesis": "",
                                "unresolved": "",
                            }
                        ),
                    }
                ],
            }

        with patch("live.workers._post_json", side_effect=replies):
            pending = asyncio.create_task(run.session.lookup("Which cost is used?"))
            await asyncio.wait_for(started.wait(), 1)
            run.session.revision += 1
            run.bind("2")
            proceed.set()
            self.assertEqual(await pending, {})
        self.assertEqual(run.jobs[-1]["answer"], "Observed cost.")
        self.assertEqual(self.fixture.reads, ["1"])
        self.assertFalse(run.session.retrievals)
        run.session.worker = None

    async def test_experiment_disabled_even_if_a_model_requests_it(self):
        self.config["experiments"] = 0
        run = await self.start()
        await self.app.route({"type": "live_tool", "name": "compare", "args": {}})
        await asyncio.gather(*run.tasks.values())
        self.assertEqual(self.fixture.executions, 0)
        self.assertEqual(run.jobs[-1]["status"], "blocked")

    async def test_cancel_during_plan_prevents_every_mutation(self):
        run = await self.start()
        with patch("live.investigations.PLAN_SECONDS", 15):
            await self.app.route({"type": "live_tool", "name": "compare", "args": {}})
            await asyncio.sleep(0.02)
            self.assertEqual(run.jobs[-1]["status"], "planned")
            run.command("cancel", run.jobs[-1]["id"])
            await asyncio.gather(*run.tasks.values(), return_exceptions=True)
        self.assertEqual(self.fixture.executions, 0)
        self.assertFalse(run.outstanding())

    async def test_source_image_is_budgeted_and_not_stored(self):
        run = await self.start()
        run.worker = AsyncMock()
        run.worker.model = "vision"
        run.worker.json.return_value = {"reading": "Sample entry"}
        tool = Tool("view_page", "inspect", "Read one selected page", kind="image")
        png = b"\x89PNG\r\n\x1a\nprivate-page-data"
        with (
            patch.object(self.fixture, "tools", (tool,)),
            patch.object(
                self.fixture,
                "inspect",
                return_value=SourcePage(png, {"source": "test-page"}, "Read the example"),
            ),
        ):
            run.submit("Inspect source", action={"name": "view_page", "args": {}})
            await asyncio.gather(*run.tasks.values())
        self.assertEqual(run.used["requests"], 1)
        self.assertIn("Sample entry", run.jobs[-1]["answer"])
        self.assertEqual(run.worker.json.await_args.args[2], {1: png})
        self.assertNotIn("tools", run.worker.json.await_args.kwargs)
        for path in run.directory.rglob("*"):
            if path.is_file():
                self.assertNotIn(b"private-page-data", path.read_bytes())

    async def test_launcher_drains_on_hangup_without_the_browser(self):
        from websockets.asyncio.client import connect

        env = self.root / "no-provider.env"
        env.touch()
        command = [
            str(ROOT / "scripts/start_live.sh"),
            str(self.manifest),
            "--no-open",
            "--port",
            "0",
            "--env-file",
            str(env),
            "--provider",
            "local",
        ]
        server = await asyncio.create_subprocess_exec(
            *command,
            env={
                "HOME": str(self.root),
                "PRODUCT_FEEDBACK_PYTHON": sys.executable,
                "PATH": os.environ["PATH"],
                "PYTHONDONTWRITEBYTECODE": "1",
            },
            stdout=asyncio.subprocess.PIPE,
            start_new_session=True,
        )
        try:
            ready = await asyncio.wait_for(server.stdout.readline(), 8)
            origin = ready.decode().split(" at ")[1].strip().rstrip("/")
            async with connect(origin.replace("http://", "ws://") + "/ws", origin=origin) as ws:
                await ws.recv()

                async def call(kind, **args):
                    await ws.send(json.dumps(dict(type=kind, request=kind, **args)))
                    for _ in range(50):
                        msg = json.loads(await asyncio.wait_for(ws.recv(), 5))
                        self.assertNotEqual(msg["type"], "error")
                        if msg.get("request") == kind:
                            return
                    self.fail("Command did not return")

                await call("preview")
                await call(
                    "start",
                    provider="local",
                    text_provider="local",
                    scopes=["docs"],
                    mode="feedback",
                    frequency="listen",
                    texts={},
                    include=[],
                )
                await call("rehearse", text="Two prices at approval.")
                await asyncio.wait_for(ws.recv(), 5)
                await call("finish", mode="background")
            server.send_signal(signal.SIGHUP)
            self.assertEqual(await asyncio.wait_for(server.wait(), 10), 0)
            run = details(self.library.get("latest"))
            self.assertEqual(run["jobs"], {"completed": 1})
            self.assertEqual(run["reports"], ["report-v001.md"])
        finally:
            if server.returncode is None:
                server.kill()
                await server.wait()

    async def test_delegation_and_automatic_research_do_not_duplicate_an_experiment(self):
        run = await self.start()
        self.fixture.finish.set()
        first = run.submit("Compare the values", delay=20)
        second = run.submit("Investigate the same issue", delay=20)
        tool = self.fixture.tools[1]
        result = await run.experiment(first, tool, {})
        reused = await run.experiment(second, tool, {})
        self.assertEqual(self.fixture.executions, 1)
        self.assertEqual(reused["earlier_investigation"], first["id"])
        self.assertEqual(reused["summary"], result["summary"])
        self.assertTrue(reused["historical"])

    async def test_budget_stops_additional_provider_calls(self):
        from live.workers import TextModel

        self.config["requests"] = 1
        run = await self.start()
        run.worker = TextModel("anthropic", "synthetic", "not-a-key")
        first = {
            "stop_reason": "tool_use",
            "content": [{"type": "tool_use", "name": "get_item", "input": {}, "id": "first"}],
        }
        with patch("live.workers._post_json", return_value=first) as post:
            job = run.submit("What is the status?")
            await asyncio.gather(*run.tasks.values())
        self.assertEqual(post.await_count, 1)
        self.assertEqual(job["status"], "blocked")
        self.assertEqual(job["evidence_count"], 1)
        self.assertIn("limit", job["reason"])

    async def test_openai_text_worker_selects_the_same_scoped_tools(self):
        from live.workers import TextModel

        run = await self.start()
        run.worker = TextModel("openai", "synthetic", "not-a-key")

        def result(data):
            return {
                "output": [
                    {
                        "type": "message",
                        "content": [{"type": "output_text", "text": json.dumps(data)}],
                    }
                ]
            }

        with patch(
            "live.workers.openai_post",
            side_effect=[
                result({"calls": [{"name": "get_item", "arguments_json": "{}"}]}),
                result({"calls": []}),
                result(
                    {
                        "answer": "Saved price is 100",
                        "references": [1],
                        "impact": "Check selections",
                        "priority": "P1",
                        "rationale": "Frequent friction",
                        "proposal": "Show the selected price",
                        "verification": "Compare two quotes.",
                    }
                ),
            ],
        ) as post:
            note, _ = await run.session.recorder.manual("Two quotes", {}, capture=False)
            job = run.submit("What is saved?", note_id=note.note_id)
            await asyncio.gather(*run.tasks.values())
        self.assertEqual(post.await_count, 3)
        self.assertEqual(job["status"], "completed")
        self.assertIn("100", job["answer"])
        self.assertTrue(job["references"])
        report = run.preliminary_report()
        text = (run.directory / "reports" / report).read_text()
        self.assertIn("P1", text)
        self.assertIn("Show the selected price", text)
        self.assertIn("Compare two quotes", text)

    async def test_start_local_refuses_remote_connector_and_reports_omit_raw_inspection(self):
        with patch.object(self.fixture, "offline", False):
            with self.assertRaisesRegex(ValueError, "Local walkthroughs"):
                await self.start()
        run = await self.start()
        await self.app.route({"type": "live_tool", "name": "get_item", "args": {}})
        await asyncio.gather(*run.tasks.values())
        self.assertIn("100", run.jobs[0]["answer"])
        await self.stop("graceful")
        report = (run.directory / "reports" / run.state["report"]).read_text()
        self.assertNotIn('"price": 100', report)
        self.assertEqual(self.library.memory("price"), [])

    async def test_manual_control_limits_types_and_never_uses_an_unchecked_group(self):
        self.config["groups"] = ["inspect"]
        await self.start()
        with self.assertRaises(ValueError):
            await self.app.route({"type": "live_tool", "name": "compare", "args": {}})
        with self.assertRaises(Unavailable):
            await self.app.route({"type": "live_tool", "name": "get_item", "args": {"target": "2"}})
        self.assertFalse(self.fixture.reads)
        self.assertEqual(self.fixture.executions, 0)

    async def test_reader_handles_interrupted_event_stream(self):
        first = await self.start()
        await first.session.handle({"type": "rehearse", "text": "Earlier issue"})
        await asyncio.sleep(0.01)
        await self.stop("now")
        with (first.directory / "live-events.jsonl").open("a") as out:
            out.write('{"event_type":')
        next_session = await self.start(resume=first.directory.name)
        self.assertEqual(next_session.session.store.notes["V001"].title, "Earlier issue")
        self.assertTrue(next_session.session.store.limitations)
        self.assertIn(
            "session_resumed",
            [e["event_type"] for e in events(first.directory / "live-events.jsonl")],
        )

    async def test_background_retains_work_after_browser_close_then_can_downgrade(self):
        run = await self.start()
        await self.experiment()
        await self.app.route({"type": "live_tool", "name": "get_item", "args": {}})
        await self.stop("background")
        self.assertFalse(run.closed)
        self.assertEqual(summary(run.directory)["status"], "background")
        self.assertIsNone(run.submit("unrelated task"))
        request_control(run.directory, "graceful")
        await asyncio.wait_for(run.done.wait(), 4)
        self.assertEqual(run.state["stop"], "graceful")
        self.assertTrue(run.outstanding())
        self.assertFalse(self.fixture.reads)
        self.assertEqual(summary(run.directory)["status"], "finished")
        self.assertTrue(run.state["report"])

    async def test_background_finishes_only_the_frozen_queue(self):
        run = await self.start()
        await self.experiment()
        await self.app.route({"type": "live_tool", "name": "get_item", "args": {}})
        await self.stop("background")
        self.fixture.finish.set()
        await asyncio.wait_for(run.done.wait(), 4)
        self.assertEqual(self.fixture.reads, ["1"])
        self.assertEqual([j["status"] for j in run.jobs], ["completed", "completed"])
        self.assertFalse(self.fixture.copies)
        self.assertEqual(summary(run.directory)["report"], "report-v001.md")

    async def test_resume_reconciles_job_without_repeating_and_preserves_versions(self):
        run = await self.start()
        await self.app.session.handle({"type": "rehearse", "text": "Which approval price is used?"})
        await asyncio.sleep(0.01)
        await self.experiment()
        await self.stop("graceful")
        self.fixture.finish.set()
        self.fixture.revision = "b"
        path = run.directory
        report = path / "reports/report-v001.md"
        prior = report.read_bytes()
        (self.root / "docs.md").write_text("The updated approval view.")
        current = await self.start(resume=path.name)
        await current.recovery
        self.assertEqual(self.fixture.executions, 1)
        self.assertFalse(self.fixture.copies)
        self.assertFalse(current.outstanding())
        self.assertIn("Which approval price", self.app.session.store.transcript[0].text)
        self.assertIn("revision changed from a to b", current.state["changes"])
        self.assertTrue(any("docs changed" in c for c in current.state["changes"]))
        self.assertIn("V001", self.app.session.store.notes)
        await self.app.session.recorder.manual("New note", {}, capture=False)
        await self.stop("graceful")
        self.assertEqual(report.read_bytes(), prior)
        self.assertEqual(details(path)["notes"], 2)
        self.assertEqual(summary(path)["report"], "report-v002.md")
        self.assertIn("Added V002", (path / "reports/report-v002.md").read_text())

    async def test_pause_no_further_reads_or_automatic_replay_of_experiment(self):
        run = await self.start()
        await self.experiment()
        await self.app.session.pause()
        self.assertTrue(run.privacy)
        self.assertIsNone(run.submit("hidden private notes"))
        self.assertFalse(self.fixture.reads)
        await self.app.session.handle({"type": "reconnect"})
        await asyncio.sleep(0.05)
        self.assertEqual(self.fixture.executions, 1)
        self.assertTrue(run.outstanding())
        with self.assertRaisesRegex(ValueError, "outstanding"):
            run.command("retry", run.jobs[0]["id"])

    async def test_silent_automatic_job_survives_topic_change(self):
        self.config["automatic"] = True
        run = await self.start()
        note, _ = await self.app.session.recorder.manual("Approval prices", {}, capture=False)
        self.app.session.revision += 1
        run.bind("2")
        await self.stop("background")
        await asyncio.wait_for(run.done.wait(), 4)
        self.assertEqual(run.jobs[0]["target"]["id"], "1")
        self.assertEqual(run.jobs[0]["note_id"], note.note_id)
        self.assertIn("approval screen", run.jobs[0]["answer"])
        self.assertFalse(self.app.session.policy.open)

    async def test_history_research_only_followup_and_workspace_isolation(self):
        first = await self.start()
        await self.app.session.recorder.manual("Approval prices", {}, capture=False)
        with self.assertRaisesRegex(ValueError, "already running"):
            make_report(self.library, first.directory.name)
        await self.stop("graceful")
        result = await recheck(self.library, self.app.settings, first.directory.name)
        self.assertEqual(result["report"], "report-v002.md")
        self.assertEqual(self.library.memory("prices")[0]["scope"], "memory")
        second = await self.start(follow_up=first.directory.name)
        self.assertNotEqual(second.directory, first.directory)
        self.assertEqual(second.state["parent"], first.directory.name)
        self.assertFalse(second.session.store.notes)
        other = self.root / "unrelated.json"
        other.write_text(self.manifest.read_text())
        foreign = Library(Workspace(self.workspace.args, other))
        self.assertEqual(foreign.list(), [])
        with self.assertRaises(ValueError):
            foreign.get(first.directory.name)
        with self.assertRaises(ValueError):
            self.library.get("../" + first.directory.name)
        with self.assertRaises(ValueError):
            normalize_settings(
                self.workspace,
                {"environment": "unknown", "groups": ["sandbox"]},
                "openai",
                "anthropic",
            )
