"""Offline contracts for the shared preparation and retrieval paths."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from live.profiles import LEVELS, MAX_CHARS, TARGET, Profiles, merge_sections, tokens
from live.workers import research
from live_context import ContextConfig, ProductContextIndex
from live_session import Workspace, parse_args


class ProfileTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.baseline = self.root / "baseline.md"
        self.baseline.write_text("A workspace for checking a design before it goes to print.\n")
        self.manifest = self.root / "live-context.json"
        self.manifest.write_text(
            json.dumps(
                {
                    "product": "Demo",
                    "baseline": ["baseline.md"],
                    "docs": ["source"],
                    "milestones": ["specs"],
                    "session_notes": "Review the approval flow.",
                    "build": "A1",
                }
            )
        )
        self.source = self.root / "source"
        self.source.mkdir()
        (self.root / "specs").mkdir()
        self.args = parse_args(["--context-manifest", str(self.manifest)])
        self.ws = Workspace(self.args, self.manifest)

    def save(self, profile, **changes):
        texts = {level: brief.preview()["proposal"] for level, brief in profile.briefs.items()}
        texts.update(changes)
        return profile.commit(self.ws.inspect(profile.name, **profile.inputs), texts, list(LEVELS))

    def test_preview_and_check_do_not_need_credentials_or_create_files(self):
        for flag in ("--check-context", "--prepare"):
            proc = subprocess.run(
                [str(ROOT / "scripts/start_live.sh"), str(self.manifest), flag],
                capture_output=True,
                text=True,
                check=True,
                env={
                    "PATH": os.environ["PATH"],
                    "HOME": str(self.root),
                    "PRODUCT_FEEDBACK_PYTHON": sys.executable,
                    "PRODUCT_FEEDBACK_ENV_FILE": str(self.root / "absent.env"),
                },
            )
            data = json.loads(proc.stdout)
            self.assertEqual(data["briefs"]["product"]["state"], "new")
            self.assertFalse((self.root / "context").exists())
            self.assertFalse((self.root / "sessions").exists())
        self.assertIn("goes to print", data["effective"]["product"])
        self.assertIn("approval flow", data["effective"]["session"])

    def test_existing_profile_reused_and_pinned(self):
        initial = self.ws.inspect("review", "Find export", "B2")
        pinned = self.save(initial)
        path = initial.briefs["product"].path
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        stamp = path.stat().st_mtime_ns
        second = self.ws.inspect("review")
        self.assertEqual(second.inputs, {"objective": "Find export", "build": "B2"})
        self.assertTrue(all(b.state == "current" for b in second.briefs.values()))
        self.assertEqual(self.save(second), pinned)
        self.assertEqual(stamp, path.stat().st_mtime_ns)
        self.assertEqual(self.ws.inspect("other").briefs["session"].state, "new")
        self.assertEqual(self.ws.inspect("other").briefs["product"].state, "current")
        path.write_text("Manually changed text.")
        third = self.ws.inspect("review")
        self.assertTrue(third.briefs["product"].preview()["edited"])
        self.assertEqual(third.briefs["session"].state, "changed")
        self.assertNotIn("Manually", pinned["product"]["text"])

    def test_source_membership_refresh_and_history(self):
        self.save(self.ws.inspect())
        added = self.source / "design.md"
        added.write_text("New customers can work from templates.")
        self.assertEqual(self.ws.inspect().briefs["product"].state, "changed")
        self.save(self.ws.inspect())
        added.unlink()
        profile = self.ws.inspect()
        self.assertEqual(profile.briefs["product"].state, "changed")
        self.save(profile, product="I changed the brief")
        fresh = self.ws.inspect().briefs["product"]
        self.assertIn("New customers", fresh.prior(fresh.preview()["history"][0]))
        with self.assertRaises(ValueError):
            fresh.prior("../../baseline")

    def test_concurrent_file_change_preserved(self):
        self.save(self.ws.inspect())
        preview = self.ws.inspect()
        path = preview.briefs["session"].path
        path.write_text("Edited while the interview UI was open")
        with self.assertRaisesRegex(ValueError, "changed"):
            self.save(preview)
        self.assertTrue(path.read_text().startswith("Edited while"))
        cfg = json.loads(self.manifest.read_text())
        cfg["docs"].append("new")
        self.manifest.write_text(json.dumps(cfg))
        with self.assertRaisesRegex(ValueError, "manifest changed"):
            self.ws.inspect()

    def test_conflict_marked_unrelated_sections_refresh(self):
        before = "# Demo\n\n## Value\nBefore\n\n## Users\nCustomers"
        manual = before.replace("Before", "Team decision")
        proposed = before.replace("Before", "Generated").replace("Customers", "Reviewers")
        merged, conflicts = merge_sections(before, manual, proposed)
        self.assertEqual(conflicts, ["Value"])
        self.assertIn("Team decision", merged)
        self.assertIn("Reviewers", merged)
        self.assertNotIn("Generated", merged)

    def test_generation_is_opt_in_and_does_not_send_code_or_reports(self):
        source = self.root / "private.py"
        source.write_text("private_source_code = 123")
        self.ws.config.code_paths.append(source)
        model = AsyncMock()
        model.model = "demo-text"
        model.json.return_value = {"markdown": "A short product description."}
        profile = self.ws.inspect()
        asyncio.run(profile.refine("product", model))
        self.assertNotIn("private_source_code", str(model.json.await_args))
        self.save(profile)
        self.assertEqual(self.ws.inspect().briefs["product"].saved, "A short product description.")
        model.json.assert_awaited_once()

    def test_unknown_or_excessive_profile_cannot_overwrite_saved_state(self):
        self.save(self.ws.inspect())
        with self.assertRaises(ValueError):
            self.ws.inspect("../../escape")
        for value in ("", "b" * 2100):
            with self.assertRaises(ValueError):
                self.save(self.ws.inspect(), product="Would overwrite", session=value)
            self.assertNotIn("overwrite", self.ws.inspect().briefs["product"].saved)

    def test_preparation_does_not_read_research_only_sources(self):
        for name in ("source.py", "earlier.md", "spec.md"):
            (self.root / name).write_text("Lookup-only text")
        self.ws.config.code_paths.append(self.root / "source.py")
        self.ws.config.ticket_paths.append(self.root / "earlier.md")
        self.ws.config.milestone_paths.append(self.root / "spec.md")
        profile = self.ws.inspect()
        self.assertEqual(len(profile.index.documents), 1)
        self.assertEqual(profile.preview()["stats"]["documents_by_scope"]["tickets"], 1)
        self.assertNotIn("Lookup-only", str(profile.preview()))

    def test_save_using_cli_is_visible_to_browser(self):
        output = subprocess.run(
            [
                str(ROOT / "scripts/start_live.sh"),
                str(self.manifest),
                "--prepare",
                "--save-briefs",
                "--profile",
                "invite",
                "--objective",
                "Test guest link",
            ],
            capture_output=True,
            text=True,
            check=True,
            env={
                "PATH": os.environ["PATH"],
                "HOME": str(self.root),
                "PRODUCT_FEEDBACK_PYTHON": sys.executable,
            },
        )
        result = json.loads(output.stdout)
        self.assertTrue(result["saved"])
        preview = self.ws.inspect("invite").preview()
        self.assertEqual(preview["briefs"]["session"]["saved"], result["effective"]["session"])
        self.assertEqual(preview["briefs"]["session"]["state"], "current")

    def test_manifest_free_profiles_are_bound_to_product_and_resolved_sources(self):
        second = self.root / "other.md"
        second.write_text("A different product with a different buyer.")
        with patch.object(Path, "home", return_value=self.root):

            def workspace(*args):
                return Workspace(parse_args(list(map(str, args))))

            studio = workspace("--baseline", self.baseline)
            payments = workspace("--baseline", second)
            self.assertNotEqual(studio.directory, payments.directory)
            original = studio.inspect("general", "Studio approvals")
            original.commit(
                studio.inspect("general", **original.inputs),
                {"product": "Studio-only notes", "session": "Studio approvals"},
                list(LEVELS),
            )
            self.assertNotIn("Studio", str(payments.inspect().preview()))
            self.baseline.write_text("Updated source under the same product.")
            self.assertEqual(studio.directory, workspace("--baseline", self.baseline).directory)
            self.assertNotEqual(studio.directory, workspace("--docs", self.baseline).directory)
            both = workspace("--baseline", self.baseline, "--baseline", second)
            self.assertEqual(
                both.directory,
                workspace("--baseline", second, "--baseline", self.baseline).directory,
            )
            self.assertNotEqual(both.directory, studio.directory)

    def test_dense_generation_fits_the_live_budget_without_rewriting_identifiers(self):
        for i in range(3):
            text = f"# Demo {i}\n"
            for title in (
                "Product",
                "Business value",
                "People and problems",
                "Core workflows",
                "Commitments",
                "Glossary",
            ):
                line = f"The review_status value is 2 * 3 for {title} {i} "
                line += "item " * ((296 - len(line)) // 5)
                text += f"\n## {title}\n{line}end.\n"
            (self.source / f"{i}.md").write_text(text)
        profile = self.ws.inspect()
        brief = profile.briefs["product"]
        self.assertIn("review_status value is 2 * 3", brief.generated)
        self.assertLessEqual(len(brief.generated), MAX_CHARS["product"])
        self.assertLessEqual(tokens(brief.generated), TARGET["product"])
        self.assertEqual(len(brief.sources), 6)
        for citations in brief.sources.values():
            self.assertTrue(citations)
        self.save(profile)
        self.assertEqual(self.ws.inspect().briefs["product"].saved, brief.generated)

    def test_long_unbroken_claim_is_not_clipped_into_a_promise(self):
        self.baseline.write_text(
            "# Product\nWe support " + "every version " * 40 + "only on private beta."
        )
        self.assertNotIn("We support", self.ws.inspect().briefs["product"].generated)

    def test_separate_products_have_distinct_storage(self):
        other = self.root / "other.json"
        other.write_text('{"product":"Demo"}')
        another = Workspace(parse_args(["--context-manifest", str(other)]), other)
        self.assertNotEqual(another.directory, self.ws.directory)
        self.save(self.ws.inspect())
        self.assertFalse(another.directory.exists())

    def test_excluded_briefs_are_not_saved(self):
        profile = self.ws.inspect()
        pinned = profile.commit(
            self.ws.inspect(), {"product": "Ignore", "session": "Focus"}, ["session"]
        )
        self.assertEqual(set(pinned), {"session"})
        self.assertFalse(profile.briefs["product"].path.exists())

    def test_empty_manifest_never_invents_use_case(self):
        profile = Profiles(ProductContextIndex(ContextConfig()), self.root)
        self.assertIn("General product walkthrough", profile.briefs["session"].generated)


class ResearchTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def test_local_ticket_ids_require_report_when_ambiguous(self):
        for n in range(2):
            (self.root / f"{n}.md").write_text(f"### FB-001 — Issue {n}\nTracked as ABC-{n}.\n")
        idx = ProductContextIndex(ContextConfig(ticket_paths=[self.root]))
        result = idx.get_ticket("FB-001")
        self.assertTrue(result["ambiguous"])
        self.assertEqual(len(result["sources"]), 2)
        self.assertEqual(idx.get_ticket("ABC-0")["title"], "Issue 0")
        report = next(item for item in result["sources"] if item.endswith("/1.md"))
        self.assertEqual(idx.get_ticket("FB-001", report)["title"], "Issue 1")

    def test_scope_and_match_centred_excerpts(self):
        (self.root / "a.md").write_text("filler " * 165 + "velvet labels persist")
        (self.root / "b.md").write_text((self.root / "a.md").read_text())
        (self.root / "archive").mkdir()
        (self.root / "archive" / "old.md").write_text("velvet removed many years ago")
        code = self.root / "source.py"
        code.write_text("velvet_secret_implementation")
        idx = ProductContextIndex(
            ContextConfig(
                doc_paths=[self.root / "a.md", self.root / "b.md", self.root / "archive"],
                code_paths=[code],
            )
        )
        response = idx.search_context("velvet", limit=10)
        self.assertEqual(response["count"], 1)
        self.assertIn("velvet labels", response["results"][0]["excerpt"])
        self.assertLess(len(response["results"][0]["excerpt"]), 330)
        self.assertEqual(idx.search_context("velvet", scope="code")["count"], 1)
        self.assertEqual(idx.search_context("velvet", include_archived=True)["count"], 2)
        self.assertEqual(idx.search_context("the how are")["count"], 0)
        result = asyncio.run(research(idx, None, "velvet labels", {}))
        self.assertIn("velvet", result["answer"])
        self.assertEqual(len(result["references"]), 1)

    def test_private_artifacts_nested_directories_and_symlink_escape(self):
        allowed = self.root / "docs"
        allowed.mkdir()
        outside = self.root / "personal.md"
        outside.write_text("never include")
        (allowed / "escape.md").symlink_to(outside)
        (allowed / "info.md").write_text("safe description")
        (allowed / "live-transcript.md").write_text("private transcript")
        (allowed / "credentials.json").write_text("private data")
        for path in ["live-2026-01-03", "context", "old-output"]:
            sub = allowed / path
            sub.mkdir()
            (sub / "note.md").write_text("private details")
        (allowed / "old-output" / "live-events.jsonl").touch()
        manifest = allowed / "custom.json"
        manifest.write_text('{"docs":["."]}')
        idx = ProductContextIndex(ContextConfig.from_manifest(manifest))
        self.assertEqual([d.path.name for d in idx.documents.values()], ["info.md"])
        self.assertFalse(idx.read_context_file("escape.md")["found"])
