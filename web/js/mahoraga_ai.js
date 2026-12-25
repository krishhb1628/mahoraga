import * as config from "./config.js";
import { rustCore, MOVE_TO_ID, ID_TO_MOVE, TECH_TO_ID, ATK_ID_TO_NAME } from "./wasm_bridge.js";

const MEMORY_KEY = "mahoraga_memory_v1";

export class MahoragaAdapter {
  constructor() {
    this.TECHNIQUES = ["BLACK_FLASH", "CLEAVE", "HOLLOW_PURPLE", "DOMAIN"];
    this._transitions = new Map();
    this._unigrams = new Map();
    this._recentMoves = [];
    this._comboHistory = [];
    this.replicatedCombo = [];
    this._learnedPatterns = new Set();

    this.predictedMove = null;
    this.predictionConfidence = 0.0;

    this.moveResistance = {};
    this._moveMilestonesHit = {};
    for (const tok of Object.keys(config.MOVE_DAMAGE)) {
      this.moveResistance[tok] = 0.0;
      this._moveMilestonesHit[tok] = 0;
    }

    this.techniqueResistance = {};
    for (const tech of this.TECHNIQUES) {
      this.techniqueResistance[tech] = 0.0;
    }

    this.leftHits = 0;
    this.rightHits = 0;
    this._adaptedHand = null;
    this._guardSamples = [];
    this._elapsedTime = 0.0;
    this._antiTurtleCooldown = 0.0;
    this._pendingSpins = [];
    this.maxRes = config.MAX_RESISTANCE;
    this.resGain = config.RESISTANCE_GAIN_PER_HIT;
    this.wheelSpins = 0;
    this.wheelFrozenTimer = 0.0;
    this.adaptationLog = [];

    this._loadMemory();
  }

  get totalAdaptation() {
    const allBasic =
      (this.moveResistance.L || 0) >= 0.75 &&
      (this.moveResistance.R || 0) >= 0.75 &&
      Math.max(this.moveResistance.H_L || 0, this.moveResistance.H_R || 0) >= 0.75 &&
      (this.moveResistance.U || 0) >= 0.75;
    return this.wheelSpins >= config.TOTAL_ADAPTATION_SPINS || allBasic;
  }

  topAdaptedMove() {
    let bestTok = "L";
    let bestVal = -1;
    for (const [k, v] of Object.entries(this.moveResistance)) {
      if (v > bestVal) {
        bestVal = v;
        bestTok = k;
      }
    }
    return [config.MOVE_NAMES[bestTok] || bestTok, Math.max(0, bestVal)];
  }

  _syncFromRust() {
    if (!rustCore.ready) return;
    rustCore.exports.adapter_sync_state();
    const st = rustCore.f32State();
    ID_TO_MOVE.forEach((tok, i) => { this.moveResistance[tok] = st[i]; });
    this.TECHNIQUES.forEach((tech, i) => { this.techniqueResistance[tech] = st[5 + i]; });
    this.predictedMove = st[9] >= 0 ? (ID_TO_MOVE[Math.round(st[9])] || null) : null;
    this.predictionConfidence = st[10];
    this.wheelSpins = Math.round(st[11]);
    this.wheelFrozenTimer = st[12];
    this.leftHits = Math.round(st[13]);
    this.rightHits = Math.round(st[14]);
    const repLen = Math.round(st[18]);
    const rep = [];
    for (let i = 0; i < repLen && i < 3; i++) {
      const m = ID_TO_MOVE[Math.round(st[19 + i])];
      if (m) rep.push(m);
    }
    this.replicatedCombo = rep;
  }

  freezeWheel(duration = config.DOMAIN_WHEEL_FREEZE) {
    if (rustCore.ready) {
      rustCore.exports.adapter_freeze_wheel(duration);
      this._syncFromRust();
      return;
    }
    this.wheelFrozenTimer = Math.max(this.wheelFrozenTimer, duration);
  }

  stripResistances() {
    if (rustCore.ready) {
      rustCore.exports.adapter_strip_resistances();
      this._syncFromRust();
      return;
    }
    for (const tok of Object.keys(this.moveResistance)) {
      this.moveResistance[tok] = 0.0;
      this._moveMilestonesHit[tok] = 0;
    }
    for (const tech of this.TECHNIQUES) {
      this.techniqueResistance[tech] = 0.0;
    }
    this.wheelSpins = 0;
  }

  configureLevel(maxRes, resGain) {
    this.maxRes = maxRes;
    this.resGain = resGain;
    if (rustCore.ready) {
      rustCore.exports.adapter_configure_level(maxRes, resGain);
      this._syncFromRust();
      return;
    }
    for (const tok of Object.keys(this.moveResistance)) {
      this.moveResistance[tok] = Math.min(this.maxRes, this.moveResistance[tok]);
      this._moveMilestonesHit[tok] = Math.floor(this.moveResistance[tok] / config.ADAPTATION_MILESTONE_STEP);
    }
    for (const tech of this.TECHNIQUES) {
      this.techniqueResistance[tech] = Math.min(this.maxRes, this.techniqueResistance[tech]);
    }
  }

  reset(clearMemory = false) {
    if (rustCore.ready) {
      rustCore.exports.adapter_reset(clearMemory ? 1 : 0);
      this._syncFromRust();
    }
    this._recentMoves = [];
    this._comboHistory = [];
    this.replicatedCombo = [];
    this._guardSamples = [];
    this._elapsedTime = 0.0;
    this._antiTurtleCooldown = 0.0;
    this._pendingSpins = [];
    this.wheelSpins = 0;
    this.wheelFrozenTimer = 0.0;
    this.adaptationLog = [];

    if (clearMemory) {
      this._transitions.clear();
      this._unigrams.clear();
      this._learnedPatterns.clear();
      this.predictedMove = null;
      this.predictionConfidence = 0.0;
      for (const tok of Object.keys(config.MOVE_DAMAGE)) {
        this.moveResistance[tok] = 0.0;
        this._moveMilestonesHit[tok] = 0;
      }
      for (const tech of this.TECHNIQUES) {
        this.techniqueResistance[tech] = 0.0;
      }
      this.leftHits = 0;
      this.rightHits = 0;
      this._adaptedHand = null;
      try { localStorage.removeItem(MEMORY_KEY); } catch {}
    }
  }

  _saveMemory() {
    try {
      const transitions = {};
      for (const [k, v] of this._transitions.entries()) transitions[k] = v;
      const unigrams = {};
      for (const [k, v] of this._unigrams.entries()) unigrams[k] = v;
      localStorage.setItem(MEMORY_KEY, JSON.stringify({
        transitions,
        unigrams,
        moveResistance: this.moveResistance,
        techniqueResistance: this.techniqueResistance,
        leftHits: this.leftHits,
        rightHits: this.rightHits,
      }));
    } catch {}
  }

  _loadMemory() {
    try {
      const raw = localStorage.getItem(MEMORY_KEY);
      if (!raw) return;
      const data = JSON.parse(raw);
      for (const [k, v] of Object.entries(data.transitions || {})) this._transitions.set(k, v);
      for (const [k, v] of Object.entries(data.unigrams || {})) this._unigrams.set(k, v);
      for (const [tok, val] of Object.entries(data.moveResistance || {})) {
        if (tok in this.moveResistance) {
          this.moveResistance[tok] = Math.min(config.MAX_RESISTANCE, Number(val));
          this._moveMilestonesHit[tok] = Math.floor(this.moveResistance[tok] / config.ADAPTATION_MILESTONE_STEP);
        }
      }
      for (const [tech, val] of Object.entries(data.techniqueResistance || {})) {
        if (tech in this.techniqueResistance) {
          this.techniqueResistance[tech] = Math.min(config.MAX_RESISTANCE, Number(val));
        }
      }
      this.leftHits = Number(data.leftHits || 0);
      this.rightHits = Number(data.rightHits || 0);
    } catch {}
  }

  popWheelSpins() {
    if (rustCore.ready) {
      const out = [];
      while (rustCore.exports.adapter_pop_spin() !== 0) {
        const spin = rustCore.readBanner();
        out.push(spin);
        this.adaptationLog.push([this._elapsedTime, spin.bannerText.replace("WHEEL SPIN: ", ""), Math.round(this.wheelSpins * 12.5)]);
      }
      return out;
    }
    const out = this._pendingSpins.slice();
    this._pendingSpins = [];
    return out;
  }

  update(dt, isGuarding) {
    this._elapsedTime += dt;
    if (rustCore.ready) {
      const triggered = rustCore.exports.adapter_update(dt, isGuarding ? 1 : 0) !== 0;
      this._syncFromRust();
      return triggered;
    }
    if (this.wheelFrozenTimer > 0.0) this.wheelFrozenTimer = Math.max(0.0, this.wheelFrozenTimer - dt);
    if (this._antiTurtleCooldown > 0.0) this._antiTurtleCooldown = Math.max(0.0, this._antiTurtleCooldown - dt);
    if (isGuarding) this._guardSamples.push([this._elapsedTime, dt]);

    const cutoff = this._elapsedTime - config.ANTI_TURTLE_WINDOW;
    while (this._guardSamples.length && this._guardSamples[0][0] < cutoff) this._guardSamples.shift();

    if (this.getGuardWindowSeconds() > config.ANTI_TURTLE_GUARD_LIMIT && this._antiTurtleCooldown <= 0.0) {
      this._antiTurtleCooldown = 4.2;
      this._guardSamples = [];
      this._pendingSpins.push({ bannerText: "WHEEL SPIN: ANTI-TURTLE OVERHEAD SLAM", reason: "anti_turtle" });
      return true;
    }
    return false;
  }

  getGuardWindowSeconds() {
    let s = 0;
    for (const [, dur] of this._guardSamples) s += dur;
    return s;
  }

  getHandBias() {
    const total = this.leftHits + this.rightHits;
    if (total === 0) return ["NEUTRAL", 0.5];
    const leftRatio = this.leftHits / total;
    return leftRatio >= 0.5 ? ["LEFT", leftRatio] : ["RIGHT", 1.0 - leftRatio];
  }

  registerTechnique(techName, baseDamage) {
    if (rustCore.ready && techName in TECH_TO_ID) {
      rustCore.exports.adapter_register_technique(TECH_TO_ID[techName], baseDamage);
      const st = rustCore.f32State();
      const out = {
        parried: st[0] > 0.5,
        immune: st[1] > 0.5,
        damageDealt: st[2],
        resistanceApplied: st[3],
        counterTriggered: st[4] > 0.5,
      };
      this._syncFromRust();
      return out;
    }
    const curRes = this.techniqueResistance[techName] || 0.0;
    const immune = curRes >= 0.999;
    const damageDealt = immune ? 0.0 : baseDamage * (1.0 - curRes);

    if (techName in this.techniqueResistance && curRes < this.maxRes && this.wheelFrozenTimer <= 0.0) {
      const newRes = Math.min(this.maxRes, curRes + config.TECHNIQUE_RESISTANCE_STEP);
      this.techniqueResistance[techName] = newRes;
      const pct = Math.round(newRes * 100);
      const label = techName.replace(/_/g, " ");
      const msg = newRes >= 0.999 ? `WHEEL SPIN: IMMUNE TO ${label}!` : `WHEEL SPIN: ADAPTING TO ${label} (${pct}%)`;
      this.wheelSpins = Math.min(config.TOTAL_ADAPTATION_SPINS, this.wheelSpins + 1);
      this.adaptationLog.push([this._elapsedTime, label, pct]);
      this._pendingSpins.push({ bannerText: msg, reason: "technique" });
      this._saveMemory();
    }
    return { parried: false, immune, damageDealt, resistanceApplied: curRes, counterTriggered: immune };
  }

  registerStrike(token, baseDamage) {
    if (rustCore.ready && token in MOVE_TO_ID) {
      rustCore.exports.adapter_register_strike(MOVE_TO_ID[token], baseDamage);
      const st = rustCore.f32State();
      const out = {
        parried: st[0] > 0.5,
        immune: st[1] > 0.5,
        damageDealt: st[2],
        resistanceApplied: st[3],
        counterTriggered: st[4] > 0.5,
      };
      this._syncFromRust();
      return out;
    }
    const parried = this.predictedMove === token && this.predictionConfidence > config.NGRAM_CONFIDENCE_THRESHOLD;
    const moveRes = this.moveResistance[token] || 0.0;
    const handBonus = this._getHandResistanceBonus(token);
    let totalRes = Math.min(this.maxRes, moveRes + handBonus);
    if (this.totalAdaptation) totalRes = Math.max(totalRes, config.TOTAL_ADAPTATION_DR);
    const immune = totalRes >= 0.999;
    const damageDealt = (parried || immune) ? 0.0 : baseDamage * (1.0 - totalRes);

    if (this._recentMoves.length >= 1) {
      const prev = this._recentMoves[this._recentMoves.length - 1];
      const u = this._unigrams.get(prev) || {};
      u[token] = (u[token] || 0) + 1;
      this._unigrams.set(prev, u);
    }
    if (this._recentMoves.length === 2) {
      const key = `${this._recentMoves[0]}|${this._recentMoves[1]}`;
      const c = this._transitions.get(key) || {};
      c[token] = (c[token] || 0) + 1;
      this._transitions.set(key, c);
      this._checkNgramAdaptation(key, token);
    }

    this._recentMoves.push(token);
    if (this._recentMoves.length > 2) this._recentMoves.shift();

    this._comboHistory.push(token);
    if (this._comboHistory.length > 3) this._comboHistory.shift();
    this.replicatedCombo = this._comboHistory.length >= 2 ? [...this._comboHistory] : [token];

    this._refreshNextPrediction();
    if (this.wheelFrozenTimer <= 0.0) this._updateResistances(token);
    this._saveMemory();

    return { parried, immune, damageDealt, resistanceApplied: totalRes, counterTriggered: parried || immune };
  }

  _getHandResistanceBonus(token) {
    const [side, ratio] = this.getHandBias();
    if (ratio < config.HAND_BIAS_THRESHOLD) return 0.0;
    if (side === "LEFT" && (token === "L" || token === "H_L")) return 0.15;
    if (side === "RIGHT" && (token === "R" || token === "H_R")) return 0.15;
    return 0.0;
  }

  _checkNgramAdaptation(bigramKey, nextToken) {
    const counts = this._transitions.get(bigramKey) || {};
    const total = Object.values(counts).reduce((a, b) => a + b, 0);
    if (total < 2) return;
    const prob = (counts[nextToken] || 0) / total;
    const pat = `${bigramKey}|${nextToken}`;
    if (prob > config.NGRAM_CONFIDENCE_THRESHOLD && !this._learnedPatterns.has(pat)) {
      this._learnedPatterns.add(pat);
      const lbl = config.MOVE_NAMES[nextToken] || nextToken;
      this._pendingSpins.push({ bannerText: `WHEEL SPIN: REMEMBERED ${lbl}`, reason: "ngram" });
    }
  }

  _refreshNextPrediction() {
    if (this._recentMoves.length >= 2) {
      const key = `${this._recentMoves[0]}|${this._recentMoves[1]}`;
      const counts = this._transitions.get(key);
      if (counts) {
        const total = Object.values(counts).reduce((a, b) => a + b, 0);
        if (total >= 2) {
          let bestMove = null;
          let bestCount = -1;
          for (const [m, c] of Object.entries(counts)) {
            if (c > bestCount) { bestCount = c; bestMove = m; }
          }
          const conf = bestCount / total;
          this.predictionConfidence = conf;
          this.predictedMove = conf > config.NGRAM_CONFIDENCE_THRESHOLD ? bestMove : null;
          if (this.predictedMove) return;
        }
      }
    }
    if (this._recentMoves.length >= 1) {
      const last = this._recentMoves[this._recentMoves.length - 1];
      const counts = this._unigrams.get(last);
      if (counts) {
        const total = Object.values(counts).reduce((a, b) => a + b, 0);
        if (total >= 2) {
          let bestMove = null;
          let bestCount = -1;
          for (const [m, c] of Object.entries(counts)) {
            if (c > bestCount) { bestCount = c; bestMove = m; }
          }
          const conf = bestCount / total;
          this.predictionConfidence = conf;
          this.predictedMove = conf > config.NGRAM_CONFIDENCE_THRESHOLD ? bestMove : null;
          return;
        }
      }
    }
    this.predictedMove = null;
    this.predictionConfidence = 0.0;
  }

  _updateResistances(token) {
    if (token in this.moveResistance) {
      const newVal = Math.min(this.maxRes, this.moveResistance[token] + this.resGain);
      this.moveResistance[token] = newVal;
      const milestone = Math.floor(newVal / config.ADAPTATION_MILESTONE_STEP);
      if (milestone > this._moveMilestonesHit[token]) {
        this._moveMilestonesHit[token] = milestone;
        const lbl = config.MOVE_NAMES[token] || token;
        const pct = Math.round(newVal * 100);
        const msg = newVal >= 0.999 ? `WHEEL SPIN: IMMUNE TO ${lbl}!` : `WHEEL SPIN: ADAPTED TO ${lbl} (${pct}%)`;
        this.wheelSpins = Math.min(config.TOTAL_ADAPTATION_SPINS, this.wheelSpins + 1);
        this.adaptationLog.push([this._elapsedTime, lbl, pct]);
        this._pendingSpins.push({ bannerText: msg, reason: "resistance" });
      }
    }
    if (token === "L" || token === "H_L") this.leftHits += 1;
    else if (token === "R" || token === "H_R") this.rightHits += 1;

    if (this.leftHits + this.rightHits >= 5) {
      const [side, ratio] = this.getHandBias();
      if (ratio >= config.HAND_BIAS_THRESHOLD && (side === "LEFT" || side === "RIGHT") && this._adaptedHand !== side) {
        this._adaptedHand = side;
        this._pendingSpins.push({ bannerText: `WHEEL SPIN: ADAPTED TO ${side} HAND BIAS`, reason: "handedness" });
      }
    }
  }

  getReplicatedCombo() {
    return [...this.replicatedCombo];
  }

  chooseAttackStrategy(isGuarding, dist, roll) {
    if (rustCore.ready) {
      const packed = rustCore.exports.adapter_choose_attack(isGuarding ? 1 : 0, dist, roll);
      const atk = ATK_ID_TO_NAME[(packed >> 8) & 0xff] || "BLUE";
      const arm = (packed & 0xff) === 1 ? "LEFT" : "RIGHT";
      return [atk, arm];
    }
    const guardSec = this.getGuardWindowSeconds();
    const [side, ratio] = this.getHandBias();
    const preferredArm = (side === "LEFT" && ratio >= config.HAND_BIAS_THRESHOLD)
      ? "RIGHT"
      : (side === "RIGHT" && ratio >= config.HAND_BIAS_THRESHOLD)
        ? "LEFT"
        : (roll < 0.55 ? "RIGHT" : "LEFT");

    if (isGuarding || guardSec > 0.75) {
      return roll < 0.42 ? ["OVERHEAD_TELEGRAPH", "RIGHT"] : ["GOLD", "RIGHT"];
    }
    if (this.wheelSpins >= 4 && (dist > 205.0 || this.predictionConfidence > 0.55) && roll < 0.28) {
      return ["WORLD_SLASH", "RIGHT"];
    }
    return roll < 0.48 ? ["GOLD", "RIGHT"] : ["BLUE", preferredArm];
  }
}
