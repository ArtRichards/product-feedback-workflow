// Input 0 is the microphone. Input 1 is provider speech (WebRTC or decoded PCM).
// Keep the gate on the audio thread so it also operates in a background tab.
//
// Keep the latest response in a bounded buffer. Speech that arrives while the speaker is closed
// is held, so a permit that arrives after the first words plays them from the start,
// and the operator can ask to hear a muted or interrupted reply.
const QUIET = 0.004;
class InterviewAudio extends AudioWorkletProcessor {
  constructor() {
    super();
    this.samples = new Int16Array(1600);
    this.filled = 0;
    this.position = 0;
    this.ratio = sampleRate / 16000;
    this.reply = new Float32Array(Math.ceil(sampleRate * 60));
    this.length = 0; // samples of the current reply
    this.voiced = 0; // length at the last audible sample
    this.cursor = 0; // samples already played
    this.active = false; // the provider is speaking
    this.cut = false; // the operator spoke over or after this reply
    this.told = false; // the page knows this reply is muted
    this.startedAt = -100;
    this.endedAt = -100;
    this.lastInput = -100;
    this.lastSpeech = -100;
    this.lastSound = -100;
    this.lastMeter = -100;
    this.expiry = 0;
    this.id = 0; // permission for this playback attempt
    this.replyId = 0; // stable across replays of the same captured audio
    this.partialBuffer = false;
    this.fromStart = true;
    this.delivered = 0;
    this.lastProgress = 0;
    this.frames = 0;
    // About 90 ms of sustained voice. A click or a key press is shorter.
    this.sustain = Math.ceil((0.09 * sampleRate) / 128);
    this.playing = false;
    this.fromHeld = false;
    this.port.onmessage = ({ data }) => {
      if (data.kind === "configure") {
        this.frequency = data.frequency;
        this.gemini = data.gemini;
      }
      if (data.kind === "permission") {
        this.id = data.id;
        this.expiry = currentTime + 20;
        // Release a held reply only if it plausibly answers what was just said.
        const fresh =
          data.held &&
          !this.cut &&
          currentTime - this.startedAt < 8 &&
          (this.active || currentTime - this.endedAt < 5);
        if (!fresh) this.cursor = this.length;
        this.fromHeld = this.cursor < this.length;
      }
      if (data.kind === "replay") {
        if (data.replyId !== this.replyId || !this.voiced || this.playing) {
          this.port.postMessage({ kind: "replay_unavailable", id: data.id });
          return;
        }
        this.id = data.id;
        this.expiry = currentTime + 20;
        this.cursor = 0;
        this.cut = false;
        this.fromHeld = true;
      }
      if (data.kind === "interrupt") {
        if (this.playing) this.cut = true;
        this.stop(true);
        this.id = data.id;
        this.expiry = 0;
        this.cursor = this.length;
      }
    };
  }
  progress(kind, extra = {}) {
    this.port.postMessage({
      kind,
      id: this.id,
      reply_id: this.replyId,
      played_ms: Math.floor((1000 * this.delivered) / sampleRate),
      from_start: this.fromStart,
      ...extra,
    });
    this.lastProgress = currentTime;
  }
  stop(interrupted) {
    if (!this.playing) return;
    this.playing = false;
    this.expiry = 0;
    const complete = !interrupted && !this.active && this.cursor >= this.voiced && this.fromStart;
    this.progress("playback", { active: false, interrupted: !complete, complete });
  }
  process(inputs, outputs) {
    const mic = inputs[0][0];
    const speech = inputs[1][0];
    const out = outputs[0][0];
    let power = 0;
    if (mic) {
      for (let i = 0; i < mic.length; i++) power += mic[i] * mic[i];
    }
    const rms = Math.sqrt(power / out.length);
    // Need a louder voice to interrupt while the reply is audible, in case the
    // speakers leak into the microphone.
    const loud = rms > (this.playing ? 0.06 : 0.028);
    this.frames = loud ? Math.min(this.sustain, this.frames + 1) : Math.max(0, this.frames - 1);
    if (this.frames >= this.sustain) {
      this.lastSpeech = currentTime;
      this.cut = true;
      this.stop(true);
    }
    if (this.gemini) {
      // Duplex expects continuous 16 kHz PCM including silence while muted.
      while (this.position < out.length) {
        const sample = mic ? mic[Math.floor(this.position)] : 0;
        this.samples[this.filled++] = Math.max(-1, Math.min(1, sample)) * 32767;
        this.position += this.ratio;
        if (this.filled === this.samples.length) {
          this.port.postMessage({ kind: "pcm", pcm: this.samples.buffer }, [this.samples.buffer]);
          this.samples = new Int16Array(1600);
          this.filled = 0;
        }
      }
      this.position -= out.length;
    }
    if (currentTime - this.lastMeter > 0.08) {
      this.port.postMessage({ kind: "level", rms });
      this.lastMeter = currentTime;
    }

    let heard = 0;
    if (speech) for (let i = 0; i < speech.length; i++) heard = Math.max(heard, Math.abs(speech[i]));
    if (heard > QUIET) {
      if (!this.active) {
        // A new reply. The previous one stays available until now.
        if (this.playing) this.stop(true);
        this.active = true;
        this.replyId++;
        this.partialBuffer = false;
        this.port.postMessage({ kind: "reply", active: true, reply_id: this.replyId });
        this.length = this.voiced = this.cursor = 0;
        this.cut = false;
        this.told = false;
        this.startedAt = currentTime;
      }
      this.lastInput = currentTime;
    } else if (this.active && currentTime - this.lastInput > 0.8) {
      this.active = false;
      this.port.postMessage({ kind: "reply", active: false, reply_id: this.replyId });
      this.endedAt = currentTime;
      // Drop the trailing silence so a held reply ends promptly.
      this.length = Math.min(this.length, this.voiced + Math.ceil(sampleRate * 0.1));
      this.cursor = Math.min(this.cursor, this.length);
    }
    const open =
      this.frequency === "conversational" ||
      this.frequency === "proactive" ||
      this.playing ||
      currentTime < this.expiry;
    let full = this.length + out.length > this.reply.length;
    if (this.active && full && (!open || this.cursor >= this.length)) {
      // A very long reply. Keep its most recent part available instead of its opening.
      this.length = this.voiced = this.cursor = 0;
      this.startedAt = currentTime;
      this.partialBuffer = true;
      full = false;
    }
    if (this.active && !full) {
      if (speech) this.reply.set(speech, this.length);
      else this.reply.fill(0, this.length, this.length + out.length);
      this.length += out.length;
      if (heard > QUIET) this.voiced = this.length;
    }

    const allowed = open && !this.cut && currentTime - this.lastSpeech > 0.11;
    let peak = 0;
    const before = this.cursor;
    if (allowed) {
      for (let i = 0; i < out.length; i++) {
        if (this.cursor < this.length) out[i] = this.reply[this.cursor++];
        else if (this.active && full && speech) out[i] = speech[i];
        peak = Math.max(peak, Math.abs(out[i]));
      }
    } else if ((!open || this.cut) && !this.told && this.voiced - this.cursor > sampleRate * 0.4) {
      this.told = true;
      this.port.postMessage({ kind: "muted" });
    }
    if (peak > QUIET) {
      this.lastSound = currentTime;
      if (!this.playing) {
        this.playing = true;
        this.fromStart = before === 0 && !this.partialBuffer;
        this.delivered = 0;
        this.progress("playback", { active: true, held: this.fromHeld });
        this.fromHeld = false;
      }
    }
    if (this.playing) {
      this.delivered += this.cursor - before;
      if (currentTime - this.lastSound > 0.8) this.stop(false);
      else if (currentTime - this.lastProgress >= 0.2) this.progress("progress");
    }
    return true;
  }
}
registerProcessor("interview-audio", InterviewAudio);
