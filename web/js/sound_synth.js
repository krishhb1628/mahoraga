export class SoundSynth {
  constructor() {
    this.ctx = null;
    this.buffers = {};
    this.sampleRate = 44100;
    this.muted = false;
    this._unlockBound = () => this.unlock();
    window.addEventListener("pointerdown", this._unlockBound, { once: true });
    window.addEventListener("keydown", this._unlockBound, { once: true });
  }

  get isUnlocked() {
    return !!(this.ctx && this.ctx.state === "running");
  }

  toggleMute() {
    this.muted = !this.muted;
    if (!this.muted) this.unlock();
    return this.muted;
  }

  unlock() {
    if (this.ctx) {
      if (this.ctx.state === "suspended") this.ctx.resume().catch(() => {});
      return;
    }
    const AC = window.AudioContext || window.webkitAudioContext;
    if (!AC) return;
    this.ctx = new AC({ sampleRate: this.sampleRate });
    this._buildAll();
  }

  play(name) {
    if (this.muted || !this.ctx || !this.buffers[name]) return;
    if (this.ctx.state === "suspended") this.ctx.resume().catch(() => {});
    const src = this.ctx.createBufferSource();
    src.buffer = this.buffers[name];
    src.connect(this.ctx.destination);
    src.start();
  }

  _makeBuffer(duration, fn, volume = 0.55) {
    const len = Math.floor(this.sampleRate * duration);
    const buf = this.ctx.createBuffer(1, len, this.sampleRate);
    const data = buf.getChannelData(0);
    for (let i = 0; i < len; i++) {
      const t = i / this.sampleRate;
      const v = fn(t, i, duration) * volume;
      data[i] = Math.max(-1, Math.min(1, v));
    }
    return buf;
  }

  _buildAll() {
    let phase = 0;
    this.buffers.punch_light = this._makeBuffer(0.14, (t) => {
      const freq = 160 * Math.exp(-18 * t) + 45;
      phase += (2 * Math.PI * freq) / this.sampleRate;
      const body = Math.sin(phase);
      const snap = (Math.random() * 2 - 1) * Math.exp(-35 * t);
      return (0.75 * body + 0.35 * snap) * Math.exp(-20 * t);
    }, 0.55);

    phase = 0;
    this.buffers.punch_heavy = this._makeBuffer(0.22, (t) => {
      const freq = 140 * Math.exp(-14 * t) + 38;
      phase += (2 * Math.PI * freq) / this.sampleRate;
      const body = Math.sin(phase);
      const snap = (Math.random() * 2 - 1) * Math.exp(-26 * t);
      return (0.85 * body + 0.45 * snap) * Math.exp(-13 * t);
    }, 0.65);

    this.buffers.combo_finisher = this._makeBuffer(0.42, (t) => {
      const sub = Math.sin(2 * Math.PI * (95 * Math.exp(-6 * t) + 36) * t);
      const ring = 0.4 * Math.sin(2 * Math.PI * 440 * t) + 0.25 * Math.sin(2 * Math.PI * 660 * t);
      const crack = (Math.random() * 2 - 1) * Math.exp(-22 * t);
      return (0.75 * sub + 0.35 * ring + 0.35 * crack) * Math.exp(-6.5 * t);
    }, 0.70);

    this.buffers.parry = this._makeBuffer(0.30, (t) => {
      return (0.5 * Math.sin(2 * Math.PI * 780 * t) + 0.35 * Math.sin(2 * Math.PI * 1190 * t) + 0.25 * Math.sin(2 * Math.PI * 1840 * t)) * Math.exp(-11 * t);
    }, 0.55);

    this.buffers.wheel_spin = this._makeBuffer(0.65, (t) => {
      const atk = Math.min(1, t / 0.025);
      const chime = 0.65 * Math.sin(2 * Math.PI * 110 * t) + 0.4 * Math.sin(2 * Math.PI * 165 * t) + 0.3 * Math.sin(2 * Math.PI * 220 * t) + 0.15 * Math.sin(2 * Math.PI * 330 * t);
      return chime * atk * Math.exp(-4.2 * t);
    }, 0.70);

    this.buffers.guard_block = this._makeBuffer(0.12, (t) => Math.sin(2 * Math.PI * 90 * t) * Math.exp(-24 * t), 0.45);

    phase = 0;
    const warn = this._makeBuffer(0.28, (t) => {
      phase += (2 * Math.PI * (320 + 420 * t)) / this.sampleRate;
      return Math.sin(phase) * Math.exp(-5 * t);
    }, 0.50);
    this.buffers.slam_warning = warn;
    this.buffers.warning_tone = warn;

    this.buffers.slam_hit = this._makeBuffer(0.45, (t) => {
      const boom = Math.sin(2 * Math.PI * (80 * Math.exp(-5 * t) + 30) * t);
      const noise = (Math.random() * 2 - 1) * Math.exp(-12 * t);
      return (0.8 * boom + 0.4 * noise) * Math.exp(-5.5 * t);
    }, 0.72);

    const whoosh = this._makeBuffer(0.18, (t) => {
      const air = (Math.random() * 2 - 1) * Math.sin((Math.PI * t) / 0.18);
      const tone = 0.35 * Math.sin(2 * Math.PI * (240 + 380 * t) * t);
      return (0.65 * air + tone) * Math.exp(-8 * t);
    }, 0.42);
    this.buffers.dodge_whoosh = whoosh;
    this.buffers.dash = whoosh;

    this.buffers.purple_charge = this._makeBuffer(0.35, (t) => {
      return (0.55 * Math.sin(2 * Math.PI * (140 + 260 * t) * t) + 0.3 * Math.sin(2 * Math.PI * 420 * t)) * Math.sin((Math.PI * t) / 0.35);
    }, 0.40);

    this.buffers.mimic_chime = this._makeBuffer(0.24, (t) => {
      return (0.5 * Math.sin(2 * Math.PI * 520 * t) + 0.4 * Math.sin(2 * Math.PI * 780 * t)) * Math.exp(-10 * t);
    }, 0.45);
  }
}
