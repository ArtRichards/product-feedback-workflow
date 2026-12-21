// Input 0 is the microphone. Input 1 is provider speech (WebRTC or decoded PCM).
// Keep the gate on the audio thread so it also operates in a background tab.
class InterviewAudio extends AudioWorkletProcessor {
  constructor() {
    super();
    this.samples = new Int16Array(1600);
    this.filled = 0;
    this.position = 0;
    this.ratio = sampleRate / 16000;
    this.delay = new Float32Array(Math.ceil(sampleRate * 0.14));
    this.cursor = 0;
    this.lastSpeech = -10;
    this.lastSound = -10;
    this.lastMeter = -10;
    this.expiry = 0;
    this.id = 0;
    this.frames = 0;
    this.playing = false;
    this.port.onmessage = ({ data }) => {
      if (data.kind === "configure") {
        this.frequency = data.frequency;
        this.gemini = data.gemini;
      }
      if (data.kind === "permission") {
        this.id = data.id;
        this.expiry = currentTime + 20;
      }
      if (data.kind === "interrupt") {
        this.stop(true);
        this.id = data.id;
        this.delay.fill(0);
        this.expiry = 0;
      }
    };
  }
  stop(interrupted) {
    if (!this.playing) return;
    this.playing = false;
    this.expiry = 0;
    this.port.postMessage({ kind: "playback", active: false, interrupted, id: this.id });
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
    // Bound the speech detector's release time even after a long, loud sentence.
    this.frames = rms > 0.028 ? Math.min(12, this.frames + 1) : Math.max(0, this.frames - 2);
    if (this.frames >= 12) {
      this.lastSpeech = currentTime;
      if (this.playing) {
        this.stop(true);
        this.delay.fill(0);
      }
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
    const open =
      this.frequency === "conversational" ||
      this.frequency === "proactive" ||
      this.playing ||
      currentTime < this.expiry;
    const allowed = open && currentTime - this.lastSpeech > 0.11;
    let peak = 0;
    for (let i = 0; i < out.length; i++) {
      const delayed = this.delay[this.cursor];
      this.delay[this.cursor] = speech ? speech[i] : 0;
      this.cursor = (this.cursor + 1) % this.delay.length;
      if (allowed) {
        out[i] = delayed;
        peak = Math.max(peak, Math.abs(delayed));
      }
    }
    if (peak > 0.004) {
      this.lastSound = currentTime;
      if (!this.playing) {
        this.playing = true;
        this.port.postMessage({ kind: "playback", active: true, id: this.id });
      }
    }
    if (this.playing && currentTime - this.lastSound > 0.8) this.stop(false);
    return true;
  }
}
registerProcessor("interview-audio", InterviewAudio);
