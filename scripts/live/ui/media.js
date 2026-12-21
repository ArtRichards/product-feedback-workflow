// Media stays in the browser except for the selected provider and requested evidence.
function stop(stream) {
  stream?.getTracks().forEach((track) => track.stop());
}

function gathered(pc) {
  if (pc.iceGatheringState === "complete") return Promise.resolve();
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => {
      if (pc.localDescription?.sdp.includes("a=candidate:")) resolve();
      else reject(new Error("Network negotiation timed out. Try again."));
    }, 5000);
    pc.addEventListener("icegatheringstatechange", () => {
      if (pc.iceGatheringState === "complete") {
        clearTimeout(timer);
        resolve();
      }
    });
  });
}

export class Media {
  constructor(send, notify, sync, held) {
    this.held = held;
    this.send = send;
    this.notify = notify;
    this.sync = sync;
    this.video = document.querySelector("#screen");
    this.sources = new Set();
    this.generation = 0;
    this.active = false;
    this.muted = false;
    this.sharing = false;
    this.gateID = 0;
  }
  async prepare(provider, frequency) {
    this.stop();
    const generation = this.generation;
    this.provider = provider;
    if (provider === "local") return "";
    if (!navigator.mediaDevices?.getUserMedia || !window.AudioWorkletNode)
      throw new Error("Open this page in Chromium on localhost with microphone access.");
    this.ctx = new AudioContext();
    await this.ctx.resume();
    const stream = await navigator.mediaDevices.getUserMedia({
      video: false,
      audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 },
    });
    if (generation !== this.generation) {
      stop(stream);
      throw new Error("Microphone request cancelled.");
    }
    this.mic = stream;
    this.mic.getAudioTracks()[0].onended = () => this.failed();
    await this.ctx.audioWorklet.addModule("/audio.js");
    if (generation !== this.generation) throw new Error("Session closed.");
    this.gate = new AudioWorkletNode(this.ctx, "interview-audio", {
      numberOfInputs: 2,
      numberOfOutputs: 1,
      outputChannelCount: [1],
      channelCount: 1,
      channelCountMode: "explicit",
    });
    this.gate.onprocessorerror = () => this.failed();
    this.gate.port.onmessage = ({ data }) => {
      if (!this.active || this.generation !== generation) return;
      if (data.kind === "pcm") this.send(data.pcm);
      if (data.kind === "level") document.querySelector("#meter").value = Math.min(1, data.rms * 6);
      if (data.kind === "muted") this.held("muted");
      if (["playback", "reply", "progress", "replay_unavailable"].includes(data.kind)) {
        const { kind, ...event } = data;
        if (kind === "reply" && data.active) {
          this.replyId = data.reply_id;
          this.held("new");
        }
        this.send({ type: kind, ...event });
      }
      if (data.kind === "replay_unavailable") this.notify("That reply has expired.");
      if (data.kind === "playback") {
        if (data.interrupted) this.held("interrupted");
        this.sync(data.active);
      }
    };
    this.ctx.createMediaStreamSource(this.mic).connect(this.gate, 0, 0);
    this.gate.connect(this.ctx.destination);
    this.configure(frequency);
    this.interrupt(this.gateID);
    if (provider === "gemini") return "";

    const pc = (this.pc = new RTCPeerConnection());
    pc.addTrack(stream.getAudioTracks()[0], stream);
    this.videoSender = pc.addTransceiver("video", { direction: "sendonly" }).sender;
    pc.ontrack = ({ track }) => {
      if (pc !== this.pc || track.kind !== "audio") return;
      const incoming = new MediaStream([track]);
      // Chromium needs the remote track attached to a media element for playout.
      this.remote = new Audio();
      this.remote.muted = true;
      this.remote.srcObject = incoming;
      this.remote.play().catch(() => this.notify("Check the browser’s audio playback permission."));
      this.ctx.createMediaStreamSource(incoming).connect(this.gate, 0, 1);
    };
    pc.onconnectionstatechange = () => {
      if (this.pc !== pc) return;
      if (pc.connectionState === "failed" || pc.connectionState === "closed") this.failed();
      if (pc.connectionState === "disconnected") {
        setTimeout(() => {
          if (this.pc === pc && pc.connectionState === "disconnected") this.failed();
        }, 4000);
      }
    };
    const channel = pc.createDataChannel("oai-events");
    channel.onmessage = ({ data }) => {
      if (pc !== this.pc) return;
      const event = JSON.parse(data);
      if (event.type === "session.started") this.send({ type: "rtc_ready" });
      // The sideband owns storage. These captions are ephemeral.
      if (event.type === "session.input_transcript.delta" && this.active)
        document.querySelector("#caption").textContent = event.delta;
      if (event.type === "session.closed" && this.active) this.failed();
    };
    await pc.setLocalDescription(await pc.createOffer());
    await gathered(pc);
    return pc.localDescription.sdp;
  }
  configure(frequency) {
    this.gate?.port.postMessage({ kind: "configure", frequency, gemini: this.provider === "gemini" });
  }
  async answer(sdp) {
    const pc = this.pc;
    if (!pc) return;
    try {
      await pc.setRemoteDescription({ type: "answer", sdp });
    } catch {
      if (pc === this.pc) this.failed();
    }
  }
  failed() {
    this.stop();
    this.send({ type: "disconnected" });
    this.sync(false);
  }
  permit(id, held, replay, replyId) {
    this.gateID = id;
    this.gate?.port.postMessage({ kind: replay ? "replay" : "permission", id, held, replyId });
  }
  interrupt(id) {
    this.gateID = id;
    this.gate?.port.postMessage({ kind: "interrupt", id });
    this.flush();
  }
  flush() {
    this.sources.forEach((node) => node.stop());
    this.sources.clear();
    this.nextTime = 0;
  }
  playGemini(bytes) {
    if (!this.active || !this.gate || !this.ctx || !bytes.byteLength || bytes.byteLength % 2) return;
    const pcm = new Int16Array(bytes);
    const buf = this.ctx.createBuffer(1, pcm.length, 24000);
    const data = buf.getChannelData(0);
    for (let i = 0; i < pcm.length; i++) data[i] = pcm[i] / 32768;
    const src = this.ctx.createBufferSource();
    src.buffer = buf;
    src.connect(this.gate, 0, 1);
    const at = Math.max(this.ctx.currentTime + 0.008, this.nextTime || 0);
    this.nextTime = at + buf.duration;
    this.sources.add(src);
    src.onended = () => this.sources.delete(src);
    src.start(at);
  }
  mute() {
    if (!this.mic) return;
    this.muted = !this.muted;
    this.mic.getAudioTracks()[0].enabled = !this.muted;
    this.sync();
  }
  async toggleShare() {
    if (this.display) {
      this.stopShare();
      return;
    }
    const generation = this.generation;
    const stream = await navigator.mediaDevices.getDisplayMedia({
      video: { frameRate: { ideal: 8, max: 15 } },
      audio: false,
    });
    if (generation !== this.generation || !this.active) {
      stop(stream);
      return;
    }
    this.display = stream;
    const track = stream.getVideoTracks()[0];
    track.onended = () => {
      if (this.display === stream) this.stopShare();
    };
    this.video.srcObject = stream;
    try {
      await this.video.play();
      if (this.display !== stream) return;
      await this.videoSender?.replaceTrack(track);
      if (this.display !== stream) return;
      this.sharing = true;
      this.send({ type: "sharing", enabled: true });
      if (this.provider === "gemini") {
        this.frameTimer = setInterval(() => {
          if (!this.active || !this.sharing) return;
          const frame = this.capture("image/jpeg", 1024);
          if (frame) this.send({ type: "video", data: frame });
        }, 1000);
      }
      this.sync();
    } catch (error) {
      this.stopShare();
      throw error;
    }
  }
  capture(type, maxWidth = Infinity) {
    const video = this.video;
    if (
      !this.sharing ||
      !this.active ||
      !video.videoWidth ||
      !video.videoHeight ||
      video.readyState < 2
    )
      return "";
    const canvas = document.createElement("canvas");
    const scale = Math.min(1, maxWidth / video.videoWidth);
    canvas.width = Math.round(video.videoWidth * scale);
    canvas.height = Math.round(video.videoHeight * scale);
    canvas.getContext("2d").drawImage(video, 0, 0, canvas.width, canvas.height);
    const data = canvas.toDataURL(type, 0.72).split(",")[1];
    if (data.length > 30 * 1024 * 1024) {
      this.notify("The frame is too large to save. Try sharing a smaller window.");
      return "";
    }
    return data;
  }
  stopShare() {
    clearInterval(this.frameTimer);
    this.sharing = false;
    stop(this.display);
    this.display = null;
    this.video.srcObject = null;
    this.videoSender?.replaceTrack(null).catch(() => {});
    if (this.active) this.send({ type: "sharing", enabled: false });
    this.sync();
  }
  stopCapture() {
    this.generation++;
    this.replyId = null;
    this.active = false;
    this.muted = false;
    stop(this.mic);
    this.mic = null;
    this.stopShare();
    this.flush();
    if (this.remote) this.remote.srcObject = null;
    this.remote = null;
    this.gate?.disconnect();
    this.gate = null;
    this.ctx?.close().catch(() => {});
    this.ctx = null;
    document.querySelector("#meter").value = 0;
  }
  stop() {
    this.stopCapture();
    const pc = this.pc;
    this.pc = null;
    pc?.close();
    this.videoSender = null;
  }
}
