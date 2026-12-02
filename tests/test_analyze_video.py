"""Offline CLI tests: no Google SDK, credentials, network, or real video needed."""

import importlib.util
import io
import os
import sys
import tempfile
import types
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock


google_stub = types.ModuleType("google")
genai_stub = types.ModuleType("google.genai")
genai_types_stub = types.ModuleType("google.genai.types")
auth_stub = types.ModuleType("google.auth")
api_key_stub = types.ModuleType("google.auth.api_key")
transport_stub = types.ModuleType("google.auth.transport")
requests_transport_stub = types.ModuleType("google.auth.transport.requests")
google_stub.genai = genai_stub
google_stub.auth = auth_stub
genai_stub.types = genai_types_stub
auth_stub.api_key = api_key_stub
auth_stub.transport = transport_stub
transport_stub.requests = requests_transport_stub


class StubFile:
    @classmethod
    def model_validate(cls, data):
        file = cls()
        file.name = data.get("name")
        file.uri = data.get("uri")
        file.mime_type = data.get("mimeType")
        # Unknown FileState strings are accepted by the SDK; the helper must
        # reject them itself. Missing state is normal for a registered reference.
        file.state = data.get("state")
        return file


class StubPart:
    @staticmethod
    def from_uri(*, file_uri, mime_type):
        return types.SimpleNamespace(
            file_data=types.SimpleNamespace(file_uri=file_uri, mime_type=mime_type)
        )


class StubApiKeyCredentials:
    pass


genai_types_stub.File = StubFile
genai_types_stub.Part = StubPart
api_key_stub.Credentials = StubApiKeyCredentials
requests_transport_stub.AuthorizedSession = mock.Mock()
script_path = Path(__file__).resolve().parents[1] / "scripts" / "analyze_video.py"
spec = importlib.util.spec_from_file_location("analyze_video_under_test", script_path)
analyze_video = importlib.util.module_from_spec(spec)
with mock.patch.dict(sys.modules, {
    "google": google_stub,
    "google.genai": genai_stub,
    "google.genai.types": genai_types_stub,
    "google.auth": auth_stub,
    "google.auth.api_key": api_key_stub,
    "google.auth.transport": transport_stub,
    "google.auth.transport.requests": requests_transport_stub,
}):
    spec.loader.exec_module(analyze_video)


class CliTestCase(unittest.TestCase):
    def setUp(self):
        temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(temporary_directory.cleanup)
        self.directory = Path(temporary_directory.name)
        self.video = self.directory / "session.mp4"
        self.video.write_bytes(b"offline fixture, not a real video")
        self.output = self.directory / "product-feedback.md"
        self.response_text = "# Product feedback\n\n## Header → Search\nDetailed fixes.\n"
        self.uploaded = types.SimpleNamespace(
            name="files/test-video",
            uri="stub://test-video",
            state=types.SimpleNamespace(name="ACTIVE"),
        )
        self.client = types.SimpleNamespace(files=mock.Mock(), models=mock.Mock())
        self.client.files.upload.return_value = self.uploaded
        self.client.models.generate_content.return_value = types.SimpleNamespace(
            text=self.response_text
        )
        client_patch = mock.patch.object(
            genai_stub, "Client", return_value=self.client, create=True
        )
        self.client_constructor = client_patch.start()
        self.addCleanup(client_patch.stop)
        self.credentials = object()
        auth_patch = mock.patch.object(
            auth_stub, "default", return_value=(self.credentials, "unrelated-adc-project"),
            create=True,
        )
        self.auth_default = auth_patch.start()
        self.addCleanup(auth_patch.stop)
        self.session = mock.MagicMock()
        self.session.__enter__.return_value = self.session
        session_patch = mock.patch.object(
            analyze_video, "AuthorizedSession", return_value=self.session
        )
        self.session_constructor = session_patch.start()
        self.addCleanup(session_patch.stop)
        self.gcs_uri = "gs://feedback-recordings/session.mp4"
        self.gcs_file = {
            "name": "files/registered-video",
            "uri": "https://generativelanguage.googleapis.com/v1beta/files/registered-video",
            "mimeType": "video/mp4",
            "state": "ACTIVE",
        }
        self.registration_response = mock.Mock(status_code=200)
        self.registration_response.json.return_value = {"files": [self.gcs_file]}
        self.session.post.return_value = self.registration_response
        self.client.files.get.return_value = StubFile.model_validate(self.gcs_file)

    def run_cli(self, *arguments, environment=None):
        if environment is None:
            environment = {
                "GEMINI_API_KEY": "offline-test-key",
                "GOOGLE_CLOUD_PROJECT": "test-project-123",
            }
        stdout = io.StringIO()
        stderr = io.StringIO()
        with (
            mock.patch.object(sys, "argv", [str(script_path), *map(str, arguments)]),
            mock.patch.dict(os.environ, environment, clear=True),
            redirect_stdout(stdout),
            redirect_stderr(stderr),
        ):
            try:
                code = analyze_video.main()
            except SystemExit as error:
                code = error.code
        return code, stdout.getvalue(), stderr.getvalue()

    def assert_invalid_before_api(self, *arguments, expected_code=1):
        code, _, stderr = self.run_cli(*arguments)
        self.assertEqual(code, expected_code, stderr)
        self.client_constructor.assert_not_called()
        self.client.files.upload.assert_not_called()
        self.client.models.generate_content.assert_not_called()
        self.auth_default.assert_not_called()
        self.session_constructor.assert_not_called()
        self.session.post.assert_not_called()
        self.assertFalse(self.output.exists())
        return stderr


class AnalyzeVideoCliTests(CliTestCase):
    def test_existing_positional_prompt_and_console_response(self):
        code, stdout, stderr = self.run_cli(self.video, "Review this recording")
        self.assertEqual(code, 0, stderr)
        self.client.files.upload.assert_called_once_with(file=str(self.video))
        self.client.models.generate_content.assert_called_once_with(
            model="gemini-3.8-flash",
            contents=[self.uploaded, "Review this recording"],
        )
        self.assertIn("--- Response ---\n" + self.response_text, stdout)
        self.client.files.delete.assert_called_once_with(name=self.uploaded.name)
        self.assertFalse(self.output.exists())
        self.auth_default.assert_not_called()
        self.session_constructor.assert_not_called()

    def test_existing_model_keep_and_google_api_key_options(self):
        code, _, stderr = self.run_cli(
            self.video, "Review", "--model", "test-model", "--keep",
            environment={"GOOGLE_API_KEY": "offline-test-key"},
        )
        self.assertEqual(code, 0, stderr)
        self.assertEqual(
            self.client.models.generate_content.call_args.kwargs["model"], "test-model"
        )
        self.client.files.delete.assert_not_called()
        self.assertIn("Keeping uploaded file: files/test-video", stderr)

    def test_local_prompt_after_options_keeps_original_prompt(self):
        code, _, stderr = self.run_cli(self.video, "--model", "test-model", "Review")
        self.assertEqual(code, 0, stderr)
        self.client.models.generate_content.assert_called_once_with(
            model="test-model", contents=[self.uploaded, "Review"]
        )
        self.auth_default.assert_not_called()

    def test_utf8_prompt_file_and_response_only_output(self):
        prompt_file = self.directory / "prompt.md"
        prompt = "# Review\nDescribe the page’s navigation → search field.\n"
        prompt_file.write_text(prompt, encoding="utf-8")
        code, stdout, stderr = self.run_cli(
            self.video, "--prompt-file", prompt_file, "--output", self.output
        )
        self.assertEqual(code, 0, stderr)
        self.assertEqual(self.output.read_bytes(), self.response_text.encode("utf-8"))
        self.assertEqual(
            self.client.models.generate_content.call_args.kwargs["contents"],
            [self.uploaded, prompt],
        )
        self.assertIn("Uploading", stdout)
        self.assertNotIn("Uploading", self.output.read_text(encoding="utf-8"))
        self.assertNotIn("--- Response ---", self.output.read_text(encoding="utf-8"))
        self.client.files.delete.assert_called_once_with(name=self.uploaded.name)

    def test_positional_prompt_can_save_output(self):
        code, _, stderr = self.run_cli(self.video, "Review", "--output", self.output)
        self.assertEqual(code, 0, stderr)
        self.assertEqual(self.output.read_text(encoding="utf-8"), self.response_text)

    def test_requires_exactly_one_prompt_source(self):
        for arguments in (
            (self.video,),
            (self.video, "Review", "--prompt-file", "irrelevant.md"),
        ):
            with self.subTest(arguments=arguments):
                stderr = self.assert_invalid_before_api(*arguments, expected_code=2)
                self.assertIn("exactly one", stderr)

    def test_help_lists_new_flags_without_api_calls(self):
        code, stdout, stderr = self.run_cli("--help", environment={})
        self.assertEqual(code, 0, stderr)
        self.assertIn("--prompt-file", stdout)
        self.assertIn("--output", stdout)
        self.assertIn("--gcs-project", stdout)
        self.client_constructor.assert_not_called()

    def test_rejects_empty_positional_prompt(self):
        for prompt in ("", " \n\t"):
            with self.subTest(prompt=prompt):
                self.assert_invalid_before_api(self.video, prompt, "--output", self.output)

    def test_rejects_empty_prompt_file(self):
        prompt_file = self.directory / "prompt.md"
        for prompt in ("", " \n\t"):
            with self.subTest(prompt=prompt):
                prompt_file.write_text(prompt, encoding="utf-8")
                self.assert_invalid_before_api(self.video, "--prompt-file", prompt_file)

    def test_rejects_missing_or_directory_video(self):
        for video in (self.directory / "missing.mp4", self.directory):
            with self.subTest(video=video):
                self.assert_invalid_before_api(video, "Review", "--output", self.output)

    def test_rejects_unreadable_video(self):
        with mock.patch.object(Path, "open", side_effect=PermissionError("unreadable video")):
            self.assert_invalid_before_api(self.video, "Review")

    def test_rejects_missing_or_directory_prompt_file(self):
        for prompt_file in (self.directory / "missing.md", self.directory):
            with self.subTest(prompt_file=prompt_file):
                self.assert_invalid_before_api(self.video, "--prompt-file", prompt_file)

    def test_rejects_non_utf8_prompt_file(self):
        prompt_file = self.directory / "prompt.md"
        prompt_file.write_bytes(b"\xff\xfe")
        self.assert_invalid_before_api(self.video, "--prompt-file", prompt_file)

    def test_rejects_unreadable_prompt_file(self):
        prompt_file = self.directory / "prompt.md"
        prompt_file.write_text("Review", encoding="utf-8")
        with mock.patch.object(Path, "read_text", side_effect=PermissionError("unreadable prompt")):
            self.assert_invalid_before_api(self.video, "--prompt-file", prompt_file)

    def test_refuses_existing_output_without_api_calls_or_overwriting(self):
        self.output.write_text("Existing feedback", encoding="utf-8")
        code, _, stderr = self.run_cli(self.video, "Review", "--output", self.output)
        self.assertEqual(code, 1)
        self.assertIn("Output already exists", stderr)
        self.client_constructor.assert_not_called()
        self.assertEqual(self.output.read_text(encoding="utf-8"), "Existing feedback")

    def test_refuses_directory_or_dangling_symlink_output(self):
        dangling_link = self.directory / "dangling.md"
        dangling_link.symlink_to(self.directory / "missing-target.md")
        for output in (self.directory, dangling_link):
            with self.subTest(output=output):
                stderr = self.assert_invalid_before_api(self.video, "Review", "--output", output)
                self.assertIn("Output already exists", stderr)
        self.assertTrue(dangling_link.is_symlink())
        self.assertFalse(dangling_link.exists())

    def test_rejects_missing_or_file_output_parent(self):
        for output in (
            self.directory / "missing-parent" / "feedback.md",
            self.video / "feedback.md",
        ):
            with self.subTest(output=output):
                self.assert_invalid_before_api(self.video, "Review", "--output", output)
                self.assertFalse(output.exists())

    def test_rejects_unwritable_output_parent(self):
        with mock.patch.object(os, "access", return_value=False):
            self.assert_invalid_before_api(self.video, "Review", "--output", self.output)

    def test_missing_api_key_fails_before_client_construction(self):
        code, _, stderr = self.run_cli(self.video, "Review", environment={})
        self.assertEqual(code, 1)
        self.assertIn("GEMINI_API_KEY", stderr)
        self.client_constructor.assert_not_called()

    def test_missing_or_empty_response_fails_without_creating_output(self):
        for response in (
            None,
            types.SimpleNamespace(),
            types.SimpleNamespace(text=None),
            types.SimpleNamespace(text=""),
            types.SimpleNamespace(text=" \n\t"),
            types.SimpleNamespace(text=123),
        ):
            with self.subTest(response=response):
                self.client.models.generate_content.return_value = response
                self.client.files.delete.reset_mock()
                code, stdout, stderr = self.run_cli(
                    self.video, "Review", "--output", self.output
                )
                self.assertEqual(code, 1)
                self.assertIn("no response text", stderr)
                self.assertNotIn("--- Response ---", stdout)
                self.assertFalse(self.output.exists())
                self.client.files.delete.assert_called_once_with(name=self.uploaded.name)

    def test_empty_console_response_also_fails(self):
        self.client.models.generate_content.return_value = types.SimpleNamespace(text="")
        code, stdout, stderr = self.run_cli(self.video, "Review")
        self.assertEqual(code, 1)
        self.assertIn("no response text", stderr)
        self.assertNotIn("--- Response ---", stdout)
        self.client.files.delete.assert_called_once_with(name=self.uploaded.name)

    def test_keep_also_preserves_upload_when_response_is_empty(self):
        self.client.models.generate_content.return_value = types.SimpleNamespace(text=None)
        code, _, stderr = self.run_cli(
            self.video, "Review", "--output", self.output, "--keep"
        )
        self.assertEqual(code, 1)
        self.assertFalse(self.output.exists())
        self.client.files.delete.assert_not_called()
        self.assertIn("Keeping uploaded file", stderr)

    def test_generation_failure_cleans_up_and_creates_no_output(self):
        self.client.models.generate_content.side_effect = RuntimeError("stub API failure")
        code, _, stderr = self.run_cli(self.video, "Review", "--output", self.output)
        self.assertEqual(code, 1)
        self.assertIn("stub API failure", stderr)
        self.assertFalse(self.output.exists())
        self.client.files.delete.assert_called_once_with(name=self.uploaded.name)

    def test_failed_upload_state_cleans_up_without_generating(self):
        self.uploaded.state.name = "FAILED"
        code, _, stderr = self.run_cli(self.video, "Review", "--output", self.output)
        self.assertEqual(code, 1)
        self.assertIn("file state: FAILED", stderr)
        self.assertFalse(self.output.exists())
        self.client.models.generate_content.assert_not_called()
        self.client.files.delete.assert_called_once_with(name=self.uploaded.name)

    def test_processing_upload_is_polled_before_generation(self):
        processing = types.SimpleNamespace(
            name=self.uploaded.name, uri=self.uploaded.uri,
            state=types.SimpleNamespace(name="PROCESSING"),
        )
        self.client.files.upload.return_value = processing
        self.client.files.get.return_value = self.uploaded
        with mock.patch.object(analyze_video.time, "sleep") as sleep:
            code, _, stderr = self.run_cli(self.video, "Review")
        self.assertEqual(code, 0, stderr)
        sleep.assert_called_once_with(2.0)
        self.client.files.get.assert_called_once_with(name=self.uploaded.name)
        self.client.files.delete.assert_called_once_with(name=self.uploaded.name)

    def test_timeout_cleans_up(self):
        self.uploaded.state.name = "PROCESSING"
        with (
            mock.patch.object(analyze_video.time, "monotonic", side_effect=[0, 1]),
            redirect_stdout(io.StringIO()),
            self.assertRaises(TimeoutError),
        ):
            analyze_video.analyze_video(str(self.video), "Review", poll_timeout=0)
        self.client.models.generate_content.assert_not_called()
        self.client.files.delete.assert_called_once_with(name=self.uploaded.name)

    def test_cleanup_warning_does_not_discard_valid_response(self):
        self.client.files.delete.side_effect = RuntimeError("stub delete failure")
        code, _, stderr = self.run_cli(self.video, "Review", "--output", self.output)
        self.assertEqual(code, 0, stderr)
        self.assertEqual(self.output.read_text(encoding="utf-8"), self.response_text)
        self.assertIn("Warning: failed to delete uploaded file", stderr)

    def test_exclusive_create_preserves_output_created_during_api_call(self):
        def competing_writer(**kwargs):
            self.output.write_text("Concurrent feedback", encoding="utf-8")
            return types.SimpleNamespace(text=self.response_text)

        self.client.models.generate_content.side_effect = competing_writer
        code, _, stderr = self.run_cli(self.video, "Review", "--output", self.output)
        self.assertEqual(code, 1)
        self.assertIn("Error:", stderr)
        self.assertEqual(self.output.read_text(encoding="utf-8"), "Concurrent feedback")
        self.client.files.delete.assert_called_once_with(name=self.uploaded.name)


if __name__ == "__main__":
    unittest.main()
