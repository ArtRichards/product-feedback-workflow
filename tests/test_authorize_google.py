"""Offline shell smoke tests: the gcloud executable is always a local stub."""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "authorize_google.sh"
SCOPES = [
    "https://www.googleapis.com/auth/cloud-platform",
    "https://www.googleapis.com/auth/devstorage.read_only",
]


class AuthorizeGoogleTests(unittest.TestCase):
    def setUp(self):
        temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(temporary_directory.cleanup)
        self.directory = Path(temporary_directory.name)
        stub = self.directory / "gcloud"
        stub.write_text(
            '#!/usr/bin/env bash\nprintf \'%s\\0\' "$@"\n'
            'exit "${GCLOUD_STUB_EXIT:-0}"\n',
            encoding="utf-8",
        )
        stub.chmod(0o755)
        # Do not inherit account, token, key, or gcloud configuration variables.
        self.environment = {
            "PATH": f"{self.directory}{os.pathsep}{os.defpath}",
            "GOOGLE_CLOUD_PROJECT": "test-project-123",
        }

    def run_helper(self, *arguments):
        return subprocess.run(
            ["bash", str(SCRIPT), *arguments],
            env=self.environment,
            capture_output=True,
            check=False,
            timeout=5,
        )

    def command_arguments(self, result):
        self.assertEqual(result.returncode, 0, result.stderr.decode())
        self.assertTrue(result.stdout.endswith(b"\0"))
        arguments = result.stdout.decode("utf-8").split("\0")[:-1]
        self.assertEqual(arguments[:3], ["auth", "application-default", "login"])
        scope_arguments = [arg for arg in arguments if arg.startswith("--scopes=")]
        self.assertEqual(len(scope_arguments), 1)
        scope_values = scope_arguments[0].removeprefix("--scopes=").split(",")
        self.assertEqual(scope_values, SCOPES)
        self.assertNotIn("https://www.googleapis.com/auth/", scope_values)
        self.assertNotIn("generative-language.retriever", scope_arguments[0])
        self.assertEqual(len([arg for arg in arguments if arg.startswith("--project=")]), 1)
        return arguments

    def test_default_project_and_complete_gcs_scopes(self):
        arguments = self.command_arguments(self.run_helper())
        self.assertEqual(
            arguments,
            [
                "auth", "application-default", "login",
                "--project=test-project-123", "--scopes=" + ",".join(SCOPES),
            ],
        )

    def test_client_file_and_no_browser_options_pass_through_unchanged(self):
        extra_arguments = [
            "--no-launch-browser", "--client-id-file", "/tmp/approved OAuth client.json"
        ]
        arguments = self.command_arguments(self.run_helper(*extra_arguments))
        self.assertEqual(arguments[-len(extra_arguments):], extra_arguments)

    def test_both_project_override_forms(self):
        for project_arguments in (
            ["--project", "another-project-123"],
            ["--project=another-project-123"],
        ):
            with self.subTest(project_arguments=project_arguments):
                arguments = self.command_arguments(
                    self.run_helper("--no-launch-browser", *project_arguments)
                )
                self.assertIn("--project=another-project-123", arguments)
                self.assertNotIn("--project=test-project-123", arguments)
                self.assertEqual(arguments[-1], "--no-launch-browser")

    def test_last_explicit_project_override_wins(self):
        arguments = self.command_arguments(
            self.run_helper("--project=first-project", "--project", "second-project")
        )
        self.assertIn("--project=second-project", arguments)
        self.assertNotIn("--project=first-project", arguments)

    def test_missing_project_value_stops_before_gcloud(self):
        for arguments in (
            ["--project"], ["--project", ""], ["--project="],
            ["--project", "--no-launch-browser"],
        ):
            with self.subTest(arguments=arguments):
                result = self.run_helper(*arguments)
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stdout, b"")
                self.assertIn(b"requires a project ID", result.stderr)

    def test_scope_overrides_cannot_reintroduce_truncated_or_retriever_scopes(self):
        for arguments in (
            ["--scopes", "https://www.googleapis.com/auth/"],
            ["--scopes=https://www.googleapis.com/auth/generative-language.retriever"],
        ):
            with self.subTest(arguments=arguments):
                result = self.run_helper(*arguments)
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stdout, b"")
                self.assertIn(b"omit --scopes", result.stderr)

    def test_gcloud_exit_status_is_preserved(self):
        self.environment["GCLOUD_STUB_EXIT"] = "17"
        result = self.run_helper()
        self.assertEqual(result.returncode, 17)
        self.assertTrue(result.stdout.startswith(b"auth\0application-default\0login\0"))

    def test_missing_project_env_and_argument_is_rejected(self):
        self.environment.pop("GOOGLE_CLOUD_PROJECT")
        result = self.run_helper()
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, b"")
        self.assertIn(b"GOOGLE_CLOUD_PROJECT", result.stderr)

    def test_bash_syntax(self):
        result = subprocess.run(
            ["bash", "-n", str(SCRIPT)],
            env=self.environment,
            capture_output=True,
            check=False,
            timeout=5,
        )
        self.assertEqual(result.returncode, 0, result.stderr.decode())


if __name__ == "__main__":
    unittest.main()
