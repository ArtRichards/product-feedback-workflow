"""Optional Chromium walkthrough. No provider, real microphone, or desktop capture.

Run with an isolated Python environment containing requirements-live.txt and playwright.
Set CHROMIUM to a system Chromium executable. Set LIVE_SCREENSHOTS to an external
directory to keep synthetic screenshots for visual review.
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from playwright.async_api import async_playwright
from websockets.asyncio.server import serve

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from live.gemini import GeminiLive
from live.server import LocalApp
from live_session import UI, Settings, Workspace, parse_args

SYNTHETIC_MEDIA = """
window.microphones = [];
window.displays = [];
window.played = [];
navigator.mediaDevices.getUserMedia = async () => {
    window.synthetic = new AudioContext();
    const out = synthetic.createMediaStreamDestination();
    const source = synthetic.createOscillator();
    window.micGain = synthetic.createGain();
    micGain.gain.value = 0;
    source.connect(micGain).connect(out);
    source.start();
    microphones.push(out.stream);
    return out.stream;
};
navigator.mediaDevices.getDisplayMedia = async () => {
    const canvas = document.createElement('canvas');
    canvas.width = 800; canvas.height = 450;
    const c = canvas.getContext("2d");
    function paint() {
        c.fillStyle = '#e9e9ff'; c.fillRect(0,0,800,450);
        c.fillStyle = '#322452'; c.font = '32px sans-serif'; c.fillText('Daymark · Approvals',58,73);
        c.fillStyle = '#fff'; c.fillRect(55,120,680,246);
        c.fillStyle = '#432957'; c.font = '21px sans-serif'; c.fillText('Waiting for review',83,170);
        c.fillText('Cover art      /      Artwork v2      /      Ready',83,238);
        c.fillText('Chapter 1     /      Layout v1         /      Changes needed',83,301);
    }
    const timer = setInterval(paint,100);
    const stream = canvas.captureStream(10);
    paint();
    displays.push(stream);
    return stream;
};
// Sample the real worklet output. Route it to an in-memory destination, not the speakers.
const connect = AudioWorkletNode.prototype.connect;
AudioWorkletNode.prototype.connect = function(target,...args){
    if (target !== this.context.destination) return connect.call(this,target,...args);
    const meter = this.context.createAnalyser();
    meter.fftSize = 1024;
    connect.call(this,meter);
    const out = this.context.createMediaStreamDestination();
    meter.connect(out);
    const frame = new Float32Array(1024);
    setInterval(() => { meter.getFloatTimeDomainData(frame); played.push(Math.max(...frame)); }, 20);
    return target;
};
// A second local peer stands in for the provider's WebRTC endpoint.
window.acceptOffer = async sdp => {
    const pc = window.peer = new RTCPeerConnection();
    pc.ondatachannel = ({channel}) => {
        channel.onopen = () => channel.send(JSON.stringify({type:"session.started"}));
    };
    const source = synthetic.createOscillator();
    const audio = synthetic.createMediaStreamDestination();
    window.voice = synthetic.createGain();
    voice.gain.value=0;
    source.connect(voice).connect(audio);
    source.start();
    pc.addTrack(audio.stream.getAudioTracks()[0],audio.stream);
    await pc.setRemoteDescription({type:"offer",sdp});
    await pc.setLocalDescription(await pc.createAnswer());
    if(pc.iceGatheringState!=="complete") await new Promise(resolve=>{
        pc.onicegatheringstatechange=()=>{if(pc.iceGatheringState==="complete")resolve();};
    });
    return pc.localDescription.sdp;
};
"""


class Sideband:
    def __init__(self):
        self.events = asyncio.Queue()
        self.sent = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        return False

    def __aiter__(self):
        return self

    async def __anext__(self):
        return json.dumps(await self.events.get())

    async def send(self, raw):
        msg = json.loads(raw)
        self.sent.append(msg)
        if msg["type"] == "session.close":
            await self.events.put({"type": "session.closed"})


class BrowserTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        manifest = self.root / "manifest.json"
        manifest.write_text(
            json.dumps(
                {
                    "product": "Daymark",
                    "baseline": ["baseline.md"],
                    "milestones": ["queue.md"],
                    "code": ["queue.js"],
                    "session_notes": "Review the approvals queue as a first-time studio member.",
                }
            )
        )
        (self.root / "baseline.md").write_text(
            "# Daymark\nStudio teams share a single queue for client approvals.\n"
        )
        (self.root / "queue.md").write_text("The approvals queue retains the last selected filter.")
        (self.root / "queue.js").write_text("const queue = [];")
        args = parse_args(["--context-manifest", str(manifest), "--text-provider", "local"])
        with patch.dict(os.environ, {"OPENAI_API_KEY": "synthetic-only"}, clear=True):
            settings = Settings(args)
        self.app = LocalApp(args, settings, [Workspace(args, manifest)], UI)
        self.server = await serve(
            self.app.handle,
            "127.0.0.1",
            0,
            process_request=self.app.http,
            max_size=32 * 1024 * 1024,
        )
        self.app.port = self.server.sockets[0].getsockname()[1]
        self.url = f"http://127.0.0.1:{self.app.port}/"
        playwright = await async_playwright().start()
        self.addAsyncCleanup(playwright.stop)
        browser = await playwright.chromium.launch(
            executable_path=os.getenv("CHROMIUM") or shutil.which("chromium"),
            args=[
                "--autoplay-policy=no-user-gesture-required",
                "--disable-dev-shm-usage",
                "--use-fake-device-for-media-stream",
                "--use-fake-ui-for-media-stream",
            ],
        )
        self.addAsyncCleanup(browser.close)
        page = self.page = await browser.new_page(viewport={"width": 1366, "height": 900})
        page.set_default_timeout(5000)
        self.errors = []
        page.on("pageerror", lambda error: self.errors.append(str(error)))
        page.on("console", lambda m: self.errors.append(m.text) if m.type == "error" else None)
        page.on(
            "request",
            lambda req: self.errors.append(req.url) if not req.url.startswith(self.url) else None,
        )
        await page.add_init_script(SYNTHETIC_MEDIA)
        await page.goto(self.url)
        await page.wait_for_selector(".brief")

    async def wait_for(self, expression):
        async with asyncio.timeout(6):
            while not await self.page.evaluate(expression):
                await asyncio.sleep(0.05)

    async def asyncTearDown(self):
        if os.getenv("LIVE_DEBUG"):
            print(await self.page.locator("body").inner_text(), flush=True)
            print(
                await self.page.evaluate(
                    "({peer:window.peer?.connectionState, mic:window.synthetic?.state})"
                ),
                flush=True,
            )
        await self.page.close()
        self.server.close()
        await self.server.wait_closed()
        self.assertEqual(self.errors, [])

    async def snapshot(self, name):
        if folder := os.getenv("LIVE_SCREENSHOTS"):
            dest = Path(folder).resolve()
            self.assertNotIn(ROOT, dest.parents)
            await self.page.screenshot(path=dest / f"{name}.png", full_page=True)

    async def test_code_permission_is_opt_in_and_can_be_unchecked(self):
        p = self.page
        code = p.get_by_role("checkbox", name="Source code")
        self.assertFalse(await code.is_checked())
        manifest = self.root / "manifest.json"
        manifest.write_text(json.dumps({**json.loads(manifest.read_text()), "include_code": True}))
        self.app.spaces[0] = Workspace(self.app.args, manifest)
        await p.reload()
        await p.wait_for_selector(".brief")
        self.assertTrue(await code.is_checked())
        await code.uncheck()
        await p.click("#refresh")
        await p.wait_for_selector("#toast")
        self.assertFalse(await code.is_checked())

    async def test_sonnet_is_a_separate_notes_choice(self):
        p = self.page
        self.assertEqual(await p.locator('#provider option[value="anthropic"]').count(), 0)
        await p.select_option("#textProvider", label="Anthropic · Claude Sonnet 5.6")
        self.assertEqual(await p.input_value("#provider"), "openai")
        self.assertIn("ANTHROPIC_API_KEY", await p.inner_text("#missing"))
        self.assertTrue(await p.is_disabled("#start"))

        self.app.settings.anthropic_key = "synthetic-only"
        await p.reload()
        await p.wait_for_selector(".brief")
        await p.select_option("#textProvider", "anthropic")
        self.assertTrue(await p.is_enabled("#start"))
        self.assertIn("claude-sonnet-5-6", await p.inner_text("#routing"))
        self.assertTrue(await p.is_hidden("#missing"))
        await p.select_option("#provider", "local")
        self.assertEqual(await p.input_value("#textProvider"), "local")
        self.assertTrue(await p.is_disabled("#textProvider"))

    async def test_stop_choices_history_and_fresh_consent(self):
        p = self.page
        await p.select_option("#provider", "local")
        await p.fill("#objective", "Investigate the approval queue")
        await p.click("#start")
        await p.wait_for_selector("text=Recording notes")
        await p.fill("#text", "The approvals queue drops the selected filter.")
        await p.press("#text", "Enter")
        await p.wait_for_selector("text=V001")
        await p.click("#showInvestigations")
        await p.wait_for_selector("#investigationPanel .job")
        await p.click("#holdResearch")
        await p.wait_for_selector("#investigationPanel .job-paused")
        await p.click("#holdResearch")
        await p.wait_for_selector("#investigationPanel .job-completed")
        await p.click("#actionLog summary")
        await self.snapshot("investigations")
        await p.click("#endMenu")
        await self.snapshot("end-options")
        await p.click("#end-graceful")
        await p.wait_for_selector("#wrapup button")
        await p.get_by_role("button", name="View report-v001.md").click()
        self.assertIn("The approvals queue drops", await p.inner_text(".reportText"))
        await p.click("#close")
        await p.get_by_role("button", name="View session and activity").click()
        await p.wait_for_selector("#sessionDetail .job-completed")
        await self.snapshot("history")
        await p.set_viewport_size({"width": 390, "height": 844})
        self.assertTrue(await p.evaluate("document.body.scrollWidth <= innerWidth"))
        await self.snapshot("history-mobile")
        await p.set_viewport_size({"width": 1366, "height": 900})
        await p.fill("#memoryTerm", "approvals")
        await p.press("#memoryTerm", "Enter")
        await p.wait_for_selector("#dialog[open]")
        self.assertIn("approvals queue", await p.inner_text("#body"))
        await p.click("#close")
        path = self.app.session.store.output_dir
        original = (path / "reports/report-v001.md").read_bytes()
        async with p.expect_navigation():
            await p.get_by_role("button", name="Resume session").click()
        await p.wait_for_selector("#continuation:visible")
        self.assertEqual(await p.evaluate("microphones.length"), 0)
        self.assertEqual(await p.evaluate("displays.length"), 0)
        self.assertEqual(await p.input_value("#provider"), "local")
        self.assertEqual(await p.input_value("#objective"), "Investigate the approval queue")
        await p.click("#start")
        await p.wait_for_selector("text=V001")
        await p.fill("#text", "Filters should remain selected.")
        await p.press("#text", "Enter")
        await p.wait_for_selector("text=V002")
        await p.click("#stopNow")
        await p.wait_for_selector("text=Interview stopped")
        self.assertEqual(path, self.app.session.store.output_dir)
        self.assertEqual(original, (path / "reports/report-v001.md").read_bytes())
        self.assertFalse((path / "reports/report-v002.md").exists())

    async def test_finish_in_background_and_review_after_reload(self):
        p = self.page
        await p.select_option("#provider", "local")
        await p.click("#start")
        await p.wait_for_selector("text=Recording notes")
        await p.fill("#text", "The approvals queue loses my filter")
        await p.press("#text", "Enter")
        await p.wait_for_selector("text=V001")
        owner = self.app.session.coordinator
        await p.click("#endMenu")
        await p.click("#end-background")
        await p.wait_for_selector("#wrapup button")
        await p.reload()
        await p.wait_for_selector(".brief")
        await p.click("#history")
        await asyncio.wait_for(owner.done.wait(), 5)
        await p.wait_for_selector("#sessionDetail .job-completed")
        await p.get_by_role("button", name="Follow-up interview").click()
        await p.wait_for_selector("#continuation:visible")
        await p.click("#start")
        await p.wait_for_selector("text=Recording notes")
        self.assertEqual(self.app.session.coordinator.state["parent"], owner.directory.name)
        self.assertNotEqual(self.app.session.store.output_dir, owner.directory)
        self.assertFalse(self.app.session.store.notes)
        await p.click("#finish")
        await p.wait_for_selector("#wrapup button")

    async def test_terminal_stop_releases_media_while_notes_are_still_saving(self):
        from live.library_actions import request_control

        p = self.page
        self.app.settings.has_google = True

        async def service(adapter, _):
            adapter.conn = AsyncMock()
            await adapter.session.connected()
            await asyncio.Future()

        with (
            patch.object(self.app.settings, "key", AsyncMock(return_value="fake")),
            patch.object(GeminiLive, "run", service),
        ):
            await p.reload()
            await p.wait_for_selector(".brief")
            await p.select_option("#provider", "gemini")
            await p.select_option("#textProvider", "local")
            await p.click("#start")
            await p.wait_for_selector("text=Listening")
            await p.click("#share")
            await p.wait_for_selector("#screen:visible")
            session = self.app.session
            hold = asyncio.Event()
            try:
                with patch.object(session.recorder, "drain", hold.wait):
                    request_control(session.store.output_dir, "graceful")
                    await self.wait_for(
                        "microphones[0].getAudioTracks()[0].readyState==='ended' && displays[0].getVideoTracks()[0].readyState==='ended'"
                    )
                    self.assertEqual(session.status, "saving")
                    hold.set()
                    await p.wait_for_selector("#wrapup button")
            finally:
                hold.set()

    async def test_read_only_connector_and_preliminary_report(self):
        p = self.page
        args = self.app.args
        args.connector = ROOT / "examples/purchasing/connector.py"
        manifest = self.root / "purchasing.json"
        manifest.write_text(json.dumps({"product": "Purchasing", "baseline": ["baseline.md"]}))
        self.app.spaces[0] = Workspace(args, manifest)
        await p.reload()
        await p.wait_for_selector(".brief")
        await p.select_option("#provider", "local")
        await p.fill("#target", "104")
        await p.click("#start")
        await p.wait_for_selector("text=Recording notes")
        await p.click("#showInvestigations")
        await p.get_by_role("button", name="Product tools").click()
        await p.get_by_role("button", name="Inspect", exact=True).click()
        await p.wait_for_selector("#investigationPanel .job-completed")
        self.assertIn("Oak", await p.inner_text("#investigationPanel"))
        await p.get_by_role("button", name="Activity and evidence").click()
        await p.locator("#body details").first.locator("summary").click()
        self.assertIn("Oak", await p.inner_text("#body"))
        await p.click("#close")
        await p.get_by_role("button", name="Preliminary report").click()
        self.assertIn("Preliminary", await p.inner_text(".reportText"))
        self.assertNotIn("Oak", await p.inner_text(".reportText"))
        await p.click("#close")
        await p.get_by_role("button", name="Follow record").click()
        await p.fill("#body input", "205")
        await p.click("#actions .primary")
        await self.wait_for(
            "document.querySelector('#investigationPanel').innerText.includes('Order 205')"
        )
        await p.get_by_role("button", name="Product tools").click()
        await p.select_option("#body select", "query_quotes")
        await p.fill("#body textarea", "SELECT supplier FROM quotes")
        await p.get_by_role("button", name="Inspect", exact=True).click()
        await p.wait_for_selector("text=/.*Birch.*/")
        await p.set_viewport_size({"width": 390, "height": 844})
        self.assertTrue(await p.evaluate("document.body.scrollWidth <= innerWidth"))
        await self.snapshot("tools-mobile")
        await p.set_viewport_size({"width": 1366, "height": 900})
        await p.click("#finish")
        await p.wait_for_selector("#wrapup button")
        self.assertIn("report-v002", await p.inner_text("#wrapup"))

    async def test_preparation_and_silent_walkthrough(self):
        p = self.page
        await self.snapshot("preparation")
        await p.set_viewport_size({"width": 390, "height": 844})
        self.assertTrue(await p.evaluate("document.body.scrollWidth <= innerWidth"))
        await p.set_viewport_size({"width": 1366, "height": 900})
        await p.select_option("#provider", "local")
        await p.click("#new")
        await p.fill("#body input", "Queue review")
        await p.click("#actions .primary")
        await self.wait_for("document.querySelector('#profile').value==='queue-review'")
        await p.fill("#objective", "Review queue navigation")
        await p.click("#save")
        await p.wait_for_selector("#toast")
        await p.locator(".brief button").first.click()
        await p.fill("#body textarea", "Keep this manual product description.")
        await p.click("#actions .primary")
        await p.click("#save")
        await p.wait_for_selector("text=Manual edits")
        (self.root / "baseline.md").write_text(
            "Studio reviewers can collaborate in the same project."
        )
        await p.click("#refresh")
        await p.wait_for_selector("text=Changes found")
        await p.locator(".brief button").first.click()
        self.assertIn("manual product", await p.input_value("#body textarea"))
        await self.snapshot("brief-review")
        await p.click("#close")
        await p.locator(".brief input").first.uncheck()
        await p.click("#start")
        await p.wait_for_selector("text=Recording notes")
        await p.click("#share")
        await p.wait_for_selector("#screen:visible")
        for text in [
            "Filters reset on return",
            "Changes have no date",
            "I cannot find the reviewer",
        ]:
            await p.fill("#text", text)
            await p.press("#text", "Enter")
        await p.wait_for_selector("text=V003")
        await p.wait_for_selector("#activity img")
        await p.locator("#activity button").first.click()
        await p.locator("#body textarea").last.fill("Which field should show the reviewer?")
        await p.click("#actions .primary")
        await p.wait_for_selector("text=Which field should show the reviewer?")
        await self.snapshot("local")
        await p.click('[data-view="context"]')
        await p.fill("#text", "approvals queue")
        await p.press("#text", "Enter")
        await p.wait_for_selector("text=The approvals queue retains")
        if await p.is_visible("#mini"):
            await p.click("#mini")
            await self.wait_for(
                "documentPictureInPicture.window?.document.querySelector('#counts')?.textContent.includes('3 notes')"
            )
            await p.evaluate(
                "documentPictureInPicture.window.document.querySelector('[data-control=pause]').click()"
            )
        else:
            await p.click("#pause")
        await p.wait_for_selector("text=Capture paused")
        self.assertTrue(await p.evaluate('displays[0].getVideoTracks()[0].readyState==="ended"'))
        await p.click("#pause")
        await p.wait_for_selector("text=Recording notes")
        await p.click("#finish")
        await p.wait_for_selector("text=Interview saved")
        await self.snapshot("end")
        directory = Path(await p.inner_text("#directory"))
        meta = json.loads((directory / "session.json").read_text())
        self.assertEqual(list(meta["briefs"]), ["session"])
        self.assertIn("Review queue navigation", meta["briefs"]["session"]["text"])
        notes = json.loads((directory / "live-notes.json").read_text())
        self.assertEqual(len(notes["notes"]), 3)
        self.assertEqual(len(notes["excluded_segments"]), 1)
        self.assertTrue(notes["notes"][2]["open_questions"])
        self.assertTrue((directory / "frames" / notes["notes"][0]["stills"][0]).is_file())

    async def test_gemini_reconnect_and_pcm(self):
        p = self.page
        settings = self.app.settings
        calls = []

        async def service(adapter, _):
            adapter.conn = AsyncMock()
            calls.append(adapter)
            await adapter.session.connected()
            await asyncio.Future()

        async def speech(phrase, tid):
            adapter = calls[-1]
            await adapter.event(
                adapter.conn,
                SimpleNamespace(
                    event_type="output.transcript.start", source="user", transcript_id=tid
                ),
            )
            await adapter.event(
                adapter.conn,
                SimpleNamespace(
                    event_type="output.transcript.delta", text=phrase, transcript_id=tid
                ),
            )

        with (
            patch.object(settings, "key", AsyncMock(return_value="fake")),
            patch.object(GeminiLive, "run", service),
        ):
            settings.has_google = True
            await p.reload()
            await p.wait_for_selector(".brief")
            await p.select_option("#provider", "gemini")
            await p.select_option("#textProvider", "local")
            await p.click("#start")
            await p.wait_for_selector("text=Listening")
            await p.click("#share")
            await p.wait_for_selector("#screen:visible")
            await speech("Filter selection is gone.", "t1")
            await p.wait_for_selector("text=V001")
            kinds = [c.args[0]["event_type"] for c in calls[0].conn.send.await_args_list]
            self.assertIn("input.audio.append", kinds)
            self.assertIn("input.video.append", kinds)
            pcm = struct.pack("<hh", 12000, -12000) * 6000
            await self.app.session.send_audio(pcm)
            await p.wait_for_timeout(380)
            self.assertLess(await p.evaluate("Math.max(0,...played)"), 0.005)
            await speech("Switch to design review.", "t2")
            await p.wait_for_selector("#applySettings:visible")
            await p.click("#applySettings")
            async with asyncio.timeout(5):
                while len(calls) < 2:
                    await asyncio.sleep(0.05)
            await p.wait_for_selector("text=Listening")
            self.assertEqual(len(calls), 2)
            self.assertIn("V001", self.app.session.instructions())
            self.assertEqual(await p.input_value("#mode"), "design")
            self.assertEqual(await p.input_value("#frequency"), "quiet")
            self.assertTrue(
                await p.evaluate("displays[0].getVideoTracks()[0].readyState==='ended'")
            )
            await p.click("#ask")
            await p.wait_for_selector("text=Ask now")
            await self.app.session.send_audio(
                struct.pack("<hhhh", 10500, 10500, -10500, -10500) * 3000
            )
            await self.wait_for("Math.max(0,...played)>.02")
            await p.click("#finish")
            await p.wait_for_selector("text=Interview saved")

    async def test_openai_peer_and_speaker_gate(self):
        p = self.page
        sideband = Sideband()
        offers = []

        async def handshake(endpoint, key, body):
            offers.append(body)
            sdp = await p.evaluate("sdp=>acceptOffer(sdp)", body["transport"]["sdp"])
            return {"session": {"id": "test-sdk"}, "transport": {"sdp": sdp}}

        with (
            patch("live.openai_live.openai_post", handshake),
            patch("websockets.asyncio.client.connect", return_value=sideband),
        ):
            await p.click("#start")
            await p.wait_for_selector("text=Listening", timeout=12000)
            self.assertEqual(offers[0]["session"]["speech_eagerness"], "low")
            self.assertEqual(
                offers[0]["session"]["delegation"],
                {"type": "client", "acknowledgement_delay_ms": 800},
            )
            self.assertIn("m=video", offers[0]["transport"]["sdp"])
            await p.click("#share")
            await p.wait_for_selector("#screen:visible")
            await p.evaluate("voice.gain.value=.5")
            await p.wait_for_timeout(60_000 if os.getenv("LIVE_LONG") else 600)
            if os.getenv("LIVE_LONG"):
                await sideband.events.put(
                    {"type": "session.input_transcript.delta", "delta": "The list is missing..."}
                )
                await p.wait_for_timeout(10_000)
                await sideband.events.put(
                    {"type": "session.input_transcript.delta", "delta": "my selection."}
                )
                await p.wait_for_selector("text=V001")
                notes = self.app.session.store.notes
                self.assertEqual(len(notes), 1)
                self.assertEqual(
                    notes["V001"].spoken_feedback, "The list is missing... my selection."
                )
            self.assertLess(await p.evaluate("Math.max(0,...played)"), 0.005)
            await p.evaluate("voice.gain.value=0")
            # End the minute-long synthetic reply so later steps start a new one.
            await p.wait_for_timeout(1000)
            # The operator's actual voice disqualifies a previous muted reply.
            await p.evaluate("micGain.gain.value=.5")
            await p.wait_for_timeout(180)
            await p.evaluate("micGain.gain.value=0")
            await sideband.events.put(
                {"type": "session.input_transcript.delta", "delta": "What do you think?"}
            )
            await p.wait_for_selector("text=What do you think?")
            await p.evaluate("voice.gain.value=.4")
            await self.wait_for("Math.max(...played)>.02")
            await sideband.events.put(
                {
                    "type": "session.output_transcript.delta",
                    "delta": "I would keep it.",
                    "start_ms": 1000,
                    "end_ms": 1080,
                }
            )
            await p.wait_for_timeout(100)
            await p.evaluate("micGain.gain.value=.55")
            await p.wait_for_timeout(300)
            self.assertLess(await p.evaluate("Math.max(...played.slice(-5))"), 0.005)
            await p.evaluate("micGain.gain.value=0;voice.gain.value=0")
            await p.click("#listen")
            await self.wait_for("document.querySelector('#frequency').value==='listen'")
            await p.wait_for_timeout(1000)
            await p.evaluate("played.length=0;voice.gain.value=.55")
            await sideband.events.put(
                {
                    "type": "session.output_transcript.delta",
                    "delta": "Filler speech.",
                    "start_ms": 2000,
                    "end_ms": 2140,
                }
            )
            await sideband.events.put(
                {
                    "type": "session.output_transcript.delta",
                    "delta": " Only audible on the second replay.",
                    "start_ms": 2140,
                    "end_ms": 3370,
                }
            )
            await p.wait_for_timeout(1700)
            self.assertLess(await p.evaluate("Math.max(0,...played)"), 0.005)
            # A muted reply stays on screen and the operator can choose to hear it.
            await p.wait_for_selector("#muted:visible")
            self.assertIn("Filler speech.", await p.inner_text("#mutedText"))
            await self.snapshot("listening")
            await p.evaluate("voice.gain.value=0")
            await p.wait_for_timeout(1000)
            self.assertLess(await p.evaluate("Math.max(0,...played)"), 0.005)
            await p.click("#replay")
            await self.wait_for("Math.max(0,...played)>.02")
            await p.wait_for_selector("#muted", state="hidden")
            await p.wait_for_timeout(220)
            await p.evaluate("micGain.gain.value=.55")
            await p.wait_for_selector("#muted:visible")
            await p.evaluate("micGain.gain.value=0")
            await p.wait_for_selector("text=Listening")
            store = self.app.session.store
            self.assertNotIn("Only audible", store.transcript_path.read_text())
            self.assertNotIn("Only audible", store.events_path.read_text())
            await p.wait_for_timeout(300)
            await p.evaluate("played.length=0")
            await p.click("#replay")
            await self.wait_for("Math.max(0,...played)>.02")
            await p.wait_for_selector("text=Listening")
            self.assertIn("Only audible on the second replay.", store.transcript_path.read_text())
            await p.wait_for_timeout(600)
            await p.evaluate("played.length=0;voice.gain.value=.55")
            await sideband.events.put(
                {"type": "session.output_transcript.delta", "delta": "Second remark."}
            )
            await p.wait_for_selector("#muted:visible")
            self.assertLess(await p.evaluate("Math.max(0,...played)"), 0.005)
            await p.evaluate("voice.gain.value=0")
            await p.wait_for_timeout(1000)
            # A permit that arrives after the reply began plays it from its first word.
            await p.evaluate("played.length=0;voice.gain.value=.5")
            await p.wait_for_timeout(500)
            await sideband.events.put(
                {"type": "session.output_transcript.delta", "delta": "Late but whole."}
            )
            await p.evaluate("voice.gain.value=0")
            self.assertLess(await p.evaluate("Math.max(0,...played)"), 0.005)
            await sideband.events.put(
                {"type": "session.input_transcript.delta", "delta": "Any thoughts?"}
            )
            await self.wait_for("Math.max(0,...played)>.02")
            await p.wait_for_selector("text=Listening")
            await p.click("#pause")
            await p.wait_for_selector("text=Capture paused")
            self.assertTrue(
                await p.evaluate(
                    "[...displays,...microphones].every(s=>s.getTracks().every(t=>t.readyState==='ended'))"
                )
            )
            await p.click("#finish")
            await p.wait_for_selector("text=Interview saved")
            folder = Path(await p.inner_text("#directory"))
            text = (folder / "live-transcript.md").read_text()
            self.assertIn("I would keep it.", text)
            self.assertIn("Filler speech.", text)
            self.assertEqual(text.count("Only audible on the second replay."), 1)
            self.assertIn("Late but whole.", text)
            self.assertNotIn("Second remark.", text)


if __name__ == "__main__":
    unittest.main()
