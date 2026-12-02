"""Offline tests for the Deepgram helper: no network, key, ffmpeg, or media needed."""

import importlib.util
import io
import json
import os
import tempfile
import unittest
import urllib.error
from contextlib import redirect_stderr
from pathlib import Path
from unittest import mock

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "transcribe_deepgram.py"
spec = importlib.util.spec_from_file_location("transcribe_deepgram", SCRIPT)
td = importlib.util.module_from_spec(spec)
spec.loader.exec_module(td)

FAKE_KEY = "dg_test_key_0123456789"


def response(paragraphs, confidence=0.99, duration=65.0):
    return {
        "metadata": {"duration": duration},
        "results": {"channels": [{"alternatives": [{
            "confidence": confidence,
            "paragraphs": {"paragraphs": [
                {"speaker": s, "start": t, "sentences": [{"text": x}]}
                for s, t, x in paragraphs
            ]},
        }]}]},
    }


SAMPLE = response([
    (0, 0.0, "Hello."), (0, 4.2, "Still me."), (1, 12.9, "My turn."), (2, 61.5, "Who?"),
])


class FormatTests(unittest.TestCase):
    def test_merges_consecutive_turns_and_maps_names(self):
        turns = td.format_turns(SAMPLE, {0: "Alice", 1: "Designer"})
        self.assertEqual(turns, [
            "**[00:00:00] Alice:** Hello. Still me.",
            "**[00:00:12] Designer:** My turn.",
            "**[00:01:01] Speaker 2:** Who?",
        ])

    def test_parse_speakers_rejects_malformed_pairs(self):
        self.assertEqual(td.parse_speakers(["0=Alice", "1= Designer "]),
                         {0: "Alice", 1: "Designer"})
        for bad in ["Alice", "x=Alice", "0="]:
            with self.assertRaises(ValueError):
                td.parse_speakers([bad])


class KeyTests(unittest.TestCase):
    def test_key_file_wins_and_is_stripped(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "key")
            path.write_text(FAKE_KEY + "\n")
            with mock.patch.dict(os.environ, {"DEEPGRAM_API_KEY": "other"}):
                self.assertEqual(td.load_key(str(path)), FAKE_KEY)

    def test_missing_or_malformed_key_never_echoes_value(self):
        with mock.patch.dict(os.environ, {"DEEPGRAM_API_KEY": "two words"}, clear=True):
            with self.assertRaises(RuntimeError) as caught:
                td.load_key()
        self.assertNotIn("two words", str(caught.exception))
        with mock.patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(RuntimeError):
                td.load_key("/nonexistent/key")

    def test_http_error_body_is_redacted(self):
        error = urllib.error.HTTPError(
            td.LISTEN_URL, 401, "Unauthorized", {},
            io.BytesIO(f'{{"err":"bad token {FAKE_KEY}"}}'.encode()),
        )
        with tempfile.TemporaryDirectory() as tmp:
            flac = Path(tmp, "a.flac")
            flac.write_bytes(b"fLaC")
            with mock.patch.object(td.urllib.request, "urlopen", side_effect=error):
                with self.assertRaises(RuntimeError) as caught:
                    td.transcribe(flac, FAKE_KEY, "nova-3", "en")
        self.assertIn("401", str(caught.exception))
        self.assertNotIn(FAKE_KEY, str(caught.exception))


class MainTests(unittest.TestCase):
    def run_main(self, args):
        with redirect_stderr(io.StringIO()) as err:
            code = td.main(args)
        return code, err.getvalue()

    def test_saved_json_rebuilds_without_a_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            saved = Path(tmp, "dg.json")
            saved.write_text(json.dumps(SAMPLE))
            out = Path(tmp, "t.md")
            with mock.patch.object(td, "load_key", side_effect=AssertionError("no key needed")):
                code, _ = self.run_main(["--work-dir", tmp, "--output", str(out),
                                         "--speaker", "0=Alice", str(saved)])
            self.assertEqual(code, 0)
            text = out.read_text()
            self.assertIn("| Recording 1 |", text)
            self.assertIn("01:05", text)
            self.assertIn("**[00:00:00] Alice:** Hello. Still me.", text)

    def test_media_input_saves_raw_response_and_refuses_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp, "t.md")
            with mock.patch.object(td, "load_key", return_value=FAKE_KEY), \
                 mock.patch.object(td, "extract_audio"), \
                 mock.patch.object(td, "media_duration", return_value=65.0), \
                 mock.patch.object(td, "transcribe", return_value=SAMPLE) as call:
                code, err = self.run_main(["--work-dir", tmp, "--output", str(out), "rec.mkv"])
                self.assertEqual(code, 0)
                self.assertEqual(call.call_args.args[1], FAKE_KEY)
                self.assertTrue(Path(tmp, "deepgram-01.json").exists())
                self.assertNotIn(FAKE_KEY, err + out.read_text())
                code, err = self.run_main(["--work-dir", tmp, "--output", str(out), "rec.mkv"])
            self.assertEqual(code, 1)
            self.assertIn("already exists", err)


if __name__ == "__main__":
    unittest.main()
