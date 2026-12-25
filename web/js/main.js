import * as config from "./config.js";
import { MahoragaAdapter } from "./mahoraga_ai.js";
import { CinematicCamera, DrawQueue3D, ParticleSystem, rgba } from "./renderer_3d.js";
import { SoundSynth } from "./sound_synth.js";
import { VisionTracker } from "./vision_tracker.js";
import { initRustCore, rustCore } from "./wasm_bridge.js";

const CALIB_KEY = "calib_profile_v3";
const LEADERBOARD_KEY = "mahoraga_leaderboard_v1";

const MODES = ["BOSS FIGHT", "TRAINING SANDBOX", "TARGET RANGE", "OVERDRIVE POWER", "ENDLESS SURVIVAL"];
const CAM_PRESETS = [
  ["3RD PERSON", 0.35, 0.28, 560.0],
  ["SIDE ARENA", 1.57, 0.22, 680.0],
  ["HIGH TACTICAL", 0.55, 0.68, 780.0],
];
const DRILLS = [
  ["JAB -> CROSS", ["L", "R"]],
  ["1-2-HOOK", ["L", "R", "H_L"]],
  ["HOOK -> HOOK -> UPPER", ["H_L", "H_R", "U"]],
  ["CROSS -> HOOK -> UPPER", ["R", "H_L", "U"]],
];

export class MahoragaArena3DGame {
  constructor() {
    this.canvas = document.getElementById("gameCanvas");
    this.ctx = this.canvas.getContext("2d");
    this.videoEl = document.getElementById("webcamVideo");

    this.camera = new CinematicCamera();
    this.dq = new DrawQueue3D(this.camera);
    this.camPresetIdx = 0;
    this.autoFollowCam = true;
    this.draggingMouse = false;
    this._lastMouse = [0, 0];

    this.sound = new SoundSynth();
    this.tracker = new VisionTracker(this.videoEl);
    this.tracker.start();
    this.adapter = new MahoragaAdapter();
    initRustCore().then((ok) => {
      if (ok) {
        const cfg = this.levelCfg;
        this.adapter.configureLevel(cfg.max_res, cfg.res_gain);
        this.tracker.setSeatMode(this.seatMode);
      }
    });

    this.keyboardMode = false;
    this.autoFallbackNoticed = false;
    this.modeIdx = 0;
    this.bossAggressive = true;
    this.showAiOverlay = false;
    this.showMoveGuide = false;
    this.levelIdx = 0;
    this.totalHits = 0;
    this.seatMode = false;

    this._btnSeatRect = { x: config.WIDTH - 244, y: 94, w: 214, h: 24 };
    this._btnCleaveRect = { x: config.WIDTH - 244, y: 122, w: 214, h: 24 };
    this._btnDashRect = { x: config.WIDTH - 244, y: 150, w: 214, h: 24 };
    this._btnBfRect = { x: config.WIDTH - 244, y: 178, w: 214, h: 24 };
    this._btnSoundRect = { x: config.WIDTH - 244, y: 206, w: 214, h: 24 };
    this._btnGuideRect = { x: config.WIDTH - 244, y: 234, w: 214, h: 24 };
    this._btnModeRect = { x: config.WIDTH / 2 - 150, y: 14, w: 300, h: 22 };
    this._btnStartRect = { x: config.WIDTH / 2 - 190, y: 530, w: 380, h: 52 };
    this._btnIntroSeatRect = { x: config.WIDTH / 2 - 210, y: 482, w: 200, h: 30 };
    this._btnIntroModeRect = { x: config.WIDTH / 2 + 10, y: 482, w: 200, h: 30 };
    this.onTitleScreen = true;

    this.keys = new Set();
    this.profileCalibrated = this._loadCalibProfile();
    this.leaderboard = this._loadLeaderboard();

    this.resetMatch();
    this._bindEvents();
    this._lastFrame = performance.now();
    requestAnimationFrame((t) => this._loop(t));
  }

  get sandboxMode() { return MODES[this.modeIdx]; }
  get levelCfg() { return config.LEVELS[this.levelIdx]; }
  get hasEnergyPowers() { return this.sandboxMode === "OVERDRIVE POWER" || this.levelIdx >= 1 || this.totalHits >= config.UNLOCK_ENERGY_HITS; }
  get hasBlackFlash() { return this.sandboxMode === "OVERDRIVE POWER" || this.levelIdx >= 2 || this.totalHits >= config.UNLOCK_BLACK_FLASH_HITS; }
  get hasDomain() { return this.sandboxMode === "OVERDRIVE POWER" || this.levelIdx >= 3 || this.totalHits >= config.UNLOCK_DOMAIN_HITS; }
  get hasPurple() { return this.sandboxMode === "OVERDRIVE POWER" || this.levelIdx >= 4 || this.totalHits >= config.UNLOCK_PURPLE_HITS; }

  _loadCalibProfile() {
    try {
      const raw = localStorage.getItem(CALIB_KEY);
      if (!raw) return false;
      const d = JSON.parse(raw);
      if (d.calibrated) {
        this.tracker.setBaseline(d.baseline_nose_y, d.baseline_torso_x, d.arm_span, d.shoulder_width, d.torso_height, d.baseline_nose_x);
        return true;
      }
    } catch {}
    return false;
  }

  _saveCalibProfile() {
    this.profileCalibrated = true;
    const base = this.tracker.getBaseline();
    try {
      localStorage.setItem(CALIB_KEY, JSON.stringify({ calibrated: true, ...base, savedAt: Date.now() }));
    } catch {}
  }

  _loadLeaderboard() {
    const def = { bestRank: "-", fastestKo: 999.9, longestCombo: 0, bestEndlessWave: 0 };
    try {
      const raw = localStorage.getItem(LEADERBOARD_KEY);
      if (raw) return { ...def, ...JSON.parse(raw) };
    } catch {}
    return def;
  }

  _recordLeaderboard(rank) {
    const order = { S: 4, A: 3, B: 2, C: 1, D: 0, "-": -1 };
    if ((order[rank] || 0) > (order[this.leaderboard.bestRank] ?? -1)) this.leaderboard.bestRank = rank;
    if (this.matchOver === "VICTORY") {
      this.leaderboard.fastestKo = Number(Math.min(this.leaderboard.fastestKo, this.fightTime).toFixed(2));
    }
    this.leaderboard.longestCombo = Math.max(this.leaderboard.longestCombo, this.maxComboCount);
    if (this.sandboxMode === "ENDLESS SURVIVAL") {
      this.leaderboard.bestEndlessWave = Math.max(this.leaderboard.bestEndlessWave, this.endlessWave);
    }
    try { localStorage.setItem(LEADERBOARD_KEY, JSON.stringify(this.leaderboard)); } catch {}
  }

  resetMatch(keepProgression = false) {
    if (!keepProgression) {
      this.levelIdx = 0;
      this.totalHits = 0;
    }
    this.adapter.reset(!keepProgression);
    const cfg = this.levelCfg;
    this.adapter.configureLevel(cfg.max_res, cfg.res_gain);

    this.playerHp = config.PLAYER_MAX_HP;
    this.playerEnergy = this.hasEnergyPowers ? 50.0 : 0.0;
    this.playerStamina = config.STAMINA_MAX;
    this.bossHp = cfg.boss_hp;
    this.bossEnraged = false;
    this.endlessWave = 1;
    this.guardStartTime = -10.0;
    this.wasGuarding = false;
    this.parryCounterTimer = 0.0;
    this._purpleChargeSoundPlayed = false;

    this.px = 0; this.py = 0; this.pz = -170;
    this.pVx = 0; this.pVy = 0; this.pVz = 0; this.pYaw = 0;
    this.bx = 0; this.by = 0; this.bz = 170;
    this.bVx = 0; this.bVz = 0; this.bYaw = Math.PI;
    this.playerLeanX = 0;
    this._prevSnapshotLeanX = 0;
    this.dodgeCooldown = 0;
    this.autoDashCooldown = 0;

    this.dashTimer = 0; this.dashVx = 0; this.dashVz = 0; this.dashInvulnTimer = 0;
    this.awakenedMode = this.sandboxMode === "OVERDRIVE POWER";
    this.domainTimer = 0; this.domainDomeTimer = 0; this.domainMotesSpawned = false;

    this.bags = this.sandboxMode === "TARGET RANGE"
      ? [
          { x: -180, z: 140, swayX: 0, swayZ: 0, velX: 0, velZ: 0, hits: 0, flashTimer: 0 },
          { x: 0, z: 220, swayX: 0, swayZ: 0, velX: 0, velZ: 0, hits: 0, flashTimer: 0 },
          { x: 180, z: 140, swayX: 0, swayZ: 0, velX: 0, velZ: 0, hits: 0, flashTimer: 0 },
        ]
      : [];

    this.kbCrouching = false;
    this.kbGuarding = false;
    this.kbActiveMove = null;
    this.kbMoveTimer = 0;
    this.kbMoveDuration = 0.22;
    this.webcamPunchAnim = null;
    this.webcamPunchTimer = 0;

    this.comboBuffer = [];
    this.lastDetectedMove = "NONE";
    this.activeComboBanner = "";
    this.activeComboColor = config.GOLD;
    this.activeComboTimer = 0;

    this.bossState = "IDLE";
    this.bossAttackType = "BLUE";
    this.bossStrikeArm = "RIGHT";
    this.bossMoveToken = "R";
    this.bossComboQueue = [];
    this.bossFootworkTimer = 0.35;
    this.bossStrafeDir = 1.0;
    this.playerPunchTimes = [];
    this.bossStateTimer = 0;
    this.bossWindupTotal = 0.55;
    this.bossAttackCooldown = cfg.attack_interval;
    this.bossHitResolved = false;
    this.bossPoise = 100.0;
    this.bossHyperArmor = false;
    this.lastPlayerStrikeTime = -10.0;

    this._bossLEl = [-60, 148, 16];
    this._bossLWr = [-46, 128, 44];
    this._bossREl = [60, 150, 18];
    this._bossRWr = [48, 125, 48];
    this._bossRecoil = 0;

    this.calibrating = this.sandboxMode === "BOSS FIGHT" && !keepProgression && !this.profileCalibrated;
    this.calibPhase = "MARK_BODY";
    this.calibrationTimer = config.CALIBRATION_DURATION;
    this.calibDone = { JAB: false, HOOK: false, UPPER: false, GUARD: false };
    if (this.calibrating) this.tracker.beginBodyMark();
    this.drillIdx = 0;
    this.drillStep = 0;
    this.drillsCompleted = 0;
    this.floorScars = [];

    this.fightTime = 0;
    this.maxComboCount = 0;
    this.blackFlashesLanded = 0;
    this.totalPunchesThrown = 0;
    this.rematchHoldTimer = 0;
    this.wristTrails = { left_wrist: [], right_wrist: [] };
    this.invertFlashTimer = 0;
    this.damageFlashTimer = 0;
    this.lightningCenter = null;
    this.lightningColor = [230, 40, 70];
    this.lightningCore = [10, 10, 15];

    this.wheelAngleDeg = 0;
    this.wheelTargetDeg = 0;
    this.wheelIdleDeg = 0;
    this.wheelFlashTimer = 0;
    this.adaptBannerText = "";
    this.adaptBannerTimer = 0;
    this.arenaPulseColor = config.CYAN_DIM;
    this.arenaPulseTimer = 0;

    this.hitstopTimer = 0;
    this.slowmoTimer = 0;
    this.shakeIntensity = 0;
    this.particleSys = new ParticleSystem();
    this.crossFlares = [];
    this.floatingTexts = [];
    this.shockwaves = [];
    this.projectiles = [];
    this.afterimages = [];
    this.impactBursts = [];
    this.embers = Array.from({ length: 36 }, () => ({
      x: -760 + Math.random() * 1520,
      y: 10 + Math.random() * 330,
      z: -760 + Math.random() * 1520,
      vy: 18 + Math.random() * 28,
      phase: Math.random() * Math.PI * 2,
      color: [config.CYAN, config.CRIMSON, config.GOLD][Math.floor(Math.random() * 3)],
    }));

    this.elapsed = 0;
    this.matchOver = null;
  }

  _canvasPos(e) {
    const r = this.canvas.getBoundingClientRect();
    return [((e.clientX - r.left) / r.width) * config.WIDTH, ((e.clientY - r.top) / r.height) * config.HEIGHT];
  }

  _inRect(pt, rect) {
    return pt[0] >= rect.x && pt[0] <= rect.x + rect.w && pt[1] >= rect.y && pt[1] <= rect.y + rect.h;
  }

  _bindEvents() {
    window.addEventListener("keydown", (e) => {
      if (["Space", "ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight", "Tab"].includes(e.code)) e.preventDefault();
      this.keys.add(e.code);
      if (!e.repeat) this._handleKeyDown(e.code);
    });
    window.addEventListener("keyup", (e) => this.keys.delete(e.code));

    this.canvas.addEventListener("mousedown", (e) => {
      if (e.button !== 0) return;
      this.sound.unlock();
      const pt = this._canvasPos(e);
      if (this.onTitleScreen) {
        if (this._inRect(pt, this._btnStartRect)) this._startFromTitle();
        else if (this._inRect(pt, this._btnIntroSeatRect)) this._toggleSeatMode();
        else if (this._inRect(pt, this._btnIntroModeRect)) {
          this.keyboardMode = !this.keyboardMode;
        }
        return;
      }
      if (this._inRect(pt, this._btnSeatRect)) this._toggleSeatMode();
      else if (this._inRect(pt, this._btnCleaveRect)) this._triggerCursedCleave();
      else if (this._inRect(pt, this._btnDashRect)) this._triggerShadowDash();
      else if (this._inRect(pt, this._btnBfRect)) this._triggerBlackFlash();
      else if (this._inRect(pt, this._btnSoundRect)) {
        const muted = this.sound.toggleMute();
        this.adaptBannerText = muted ? "SOUND MUTED" : "SOUND ENABLED";
        this.adaptBannerTimer = 1.5;
      } else if (this._inRect(pt, this._btnGuideRect)) {
        this.showMoveGuide = !this.showMoveGuide;
      }
      else if (this._inRect(pt, this._btnModeRect)) {
        this.modeIdx = (this.modeIdx + 1) % MODES.length;
        this.resetMatch();
      } else {
        this.draggingMouse = true;
        this._lastMouse = [e.clientX, e.clientY];
      }
    });
    window.addEventListener("mouseup", () => { this.draggingMouse = false; });
    window.addEventListener("mousemove", (e) => {
      if (!this.draggingMouse) return;
      const dx = e.clientX - this._lastMouse[0];
      const dy = e.clientY - this._lastMouse[1];
      this._lastMouse = [e.clientX, e.clientY];
      this.camera.yaw += dx * 0.007;
      this.camera.pitch += dy * 0.007;
      this.autoFollowCam = false;
    });
    this.canvas.addEventListener("wheel", (e) => {
      e.preventDefault();
      this.camera.distance -= (e.deltaY < 0 ? 1 : -1) * 35.0;
    }, { passive: false });
  }

  _toggleSeatMode() {
    this.seatMode = !this.seatMode;
    this.tracker.setSeatMode(this.seatMode);
    this.adaptBannerText = `SEAT MODE: ${this.seatMode ? "ON (DESK/CHAIR)" : "OFF (STANDING)"}`;
    this.adaptBannerTimer = 2.0;
  }

  _startFromTitle() {
    this.sound.unlock();
    this.sound.play("mimic_chime");
    this.onTitleScreen = false;
    this.tracker.popMoves();
    if (!this.keyboardMode && this.sandboxMode === "BOSS FIGHT") {
      this.calibrating = true;
      this.calibPhase = "MARK_BODY";
      this.calibrationTimer = config.CALIBRATION_DURATION;
      this.calibDone = { JAB: false, HOOK: false, UPPER: false, GUARD: false };
      this.tracker.beginBodyMark();
    } else {
      this.calibrating = false;
    }
  }

  _handleKeyDown(code) {
    this.sound.unlock();
    if (this.onTitleScreen) {
      if (code === "Enter" || code === "Space") { this._startFromTitle(); return; }
      if (code === "KeyZ") { this._toggleSeatMode(); return; }
      if (code === "Tab") { this.keyboardMode = !this.keyboardMode; return; }
      return;
    }
    if (code === "Tab") {
      this.keyboardMode = !this.keyboardMode;
      this.adaptBannerText = `SWITCHED TO ${this.keyboardMode ? "KEYBOARD" : "WEBCAM"} MODE`;
      this.adaptBannerTimer = 2.0;
      return;
    }
    if (code === "KeyZ") { this._toggleSeatMode(); return; }
    if (code === "KeyH") { this.showAiOverlay = !this.showAiOverlay; return; }
    if (code === "Slash" || code === "F1") { this.showMoveGuide = !this.showMoveGuide; return; }
    if (code === "KeyN") {
      const muted = this.sound.toggleMute();
      this.adaptBannerText = muted ? "SOUND MUTED" : "SOUND ENABLED";
      this.adaptBannerTimer = 1.5;
      return;
    }
    if (code === "Space" && this.calibrating) {
      if (this.calibPhase === "MARK_BODY") {
        this.tracker.finalizeBodyMark();
        this._saveCalibProfile();
        this.calibPhase = "WARMUP";
        this.calibrationTimer = config.CALIBRATION_DURATION;
        this.sound.play("mimic_chime");
        this.adaptBannerText = "BODY MARKED! THROW MOVES OR PRESS [SPACE]";
        this.adaptBannerTimer = 2.0;
      } else {
        this.calibrating = false;
        this._saveCalibProfile();
        this.adaptBannerText = "CALIBRATION COMPLETE — FIGHT!";
        this.adaptBannerTimer = 2.0;
      }
      return;
    }
    if (code === "KeyP") {
      this.calibrating = true;
      this.calibPhase = "MARK_BODY";
      this.calibrationTimer = config.CALIBRATION_DURATION;
      this.calibDone = { JAB: false, HOOK: false, UPPER: false, GUARD: false };
      this.tracker.beginBodyMark();
      this.adaptBannerText = "RECALIBRATING BODY & POSE...";
      this.adaptBannerTimer = 2.0;
      return;
    }
    if (code === "KeyR") {
      if (this.matchOver !== null) this.resetMatch();
      else {
        this.tracker.calibrate();
        this.adaptBannerText = "POSE BASELINE CALIBRATED";
        this.adaptBannerTimer = 1.8;
      }
      return;
    }
    if (code === "KeyM") {
      this.modeIdx = (this.modeIdx + 1) % MODES.length;
      this.resetMatch();
      return;
    }
    if (code === "KeyV") {
      this.camPresetIdx = (this.camPresetIdx + 1) % CAM_PRESETS.length;
      const [, yaw, pitch, dist] = CAM_PRESETS[this.camPresetIdx];
      this.autoFollowCam = this.camPresetIdx === 0;
      this.camera.yaw = yaw; this.camera.pitch = pitch; this.camera.distance = dist;
      return;
    }
    if (code === "KeyX") {
      this.awakenedMode = !this.awakenedMode;
      this.adaptBannerText = this.awakenedMode ? "SIX EYES AWAKENED! (MAX OUTPUT)" : "AWAKENED MODE OFF";
      this.adaptBannerTimer = 2.2;
      return;
    }
    if (code === "KeyT") { this._triggerDomainExpansion(); return; }
    if (code === "KeyY") { this._triggerHollowPurple(); return; }
    if (code === "KeyB") { this._triggerBlackFlash(); return; }
    if (code === "KeyG") { this._triggerCursedCleave(); return; }
    if (code === "ShiftLeft" || code === "ShiftRight") { this._triggerShadowDash(); return; }

    if (this.keyboardMode && this.matchOver === null && !this.calibrating) {
      if (code === "Space" && this.py <= 0.01) {
        this.pVy = config.JUMP_VELOCITY_3D;
        return;
      }
      const map = { KeyJ: "L", KeyK: "R", KeyL: "H_L", KeyI: "H_R", KeyU: "U" };
      if (code in map) {
        const tok = map[code];
        this.kbActiveMove = tok;
        this.kbMoveDuration = ["H_L", "H_R", "U"].includes(tok) ? 0.26 : 0.18;
        this.kbMoveTimer = this.kbMoveDuration;
        this._processPlayerStrike(tok);
      }
    }
  }

  _loop(nowMs) {
    const rawDt = (nowMs - this._lastFrame) / 1000.0;
    this._lastFrame = nowMs;
    const dt = Math.min(0.05, Math.max(0.001, rawDt));

    const snapshot = this.tracker.getSnapshot();
    if (!snapshot.cameraInitializing && !snapshot.cameraAvailable && !this.keyboardMode) {
      this.keyboardMode = true;
      if (!this.autoFallbackNoticed) {
        this.autoFallbackNoticed = true;
        this.adaptBannerText = snapshot.statusMessage.toUpperCase();
        this.adaptBannerTimer = 3.5;
      }
    }

    if (this.hitstopTimer > 0.0) {
      this.hitstopTimer = Math.max(0.0, this.hitstopTimer - dt);
      this.camera.updateCinematics(dt);
    } else if (this.onTitleScreen) {
      this.elapsed += dt;
      this.camera.yaw += 0.22 * dt;
      this.camera.target = [0, 105, 0];
      this._updateVisualsOnly(dt);
      this.tracker.popMoves();
    } else if (this.matchOver === null) {
      if (this.calibrating) {
        this._updateCalibration(dt, snapshot);
      } else {
        let simDt = dt;
        if (this.slowmoTimer > 0.0) {
          this.slowmoTimer = Math.max(0.0, this.slowmoTimer - dt);
          simDt = dt * 0.25;
        }
        this._update(simDt, snapshot, dt);
      }
    } else {
      this._updateVisualsOnly(dt);
      this.tracker.popMoves();
      if (snapshot.bothHandsRaised) {
        this.rematchHoldTimer += dt;
        if (this.rematchHoldTimer >= 1.5) this.resetMatch();
      } else {
        this.rematchHoldTimer = Math.max(0.0, this.rematchHoldTimer - dt * 2.0);
      }
    }

    this._render(snapshot);
    requestAnimationFrame((t) => this._loop(t));
  }

  _updateCalibration(dt, snapshot) {
    this.elapsed += dt;
    this.camera.target = [0, 95, 0];
    this._updateVisualsOnly(dt);

    if (this.calibPhase === "MARK_BODY") {
      if (!snapshot.cameraAvailable && !snapshot.cameraInitializing) {
        this.calibrating = false;
        this.keyboardMode = true;
        this.adaptBannerText = "NO WEBCAM — KEYBOARD MODE ACTIVE";
        this.adaptBannerTimer = 2.2;
        return;
      }
      const prog = this.tracker.getBodyMarkProgress();
      if (prog.progress >= 1.0) {
        this.tracker.finalizeBodyMark();
        this._saveCalibProfile();
        this.calibPhase = "WARMUP";
        this.calibrationTimer = config.CALIBRATION_DURATION;
        this.tracker.popMoves();
        this.sound.play("mimic_chime");
        this.adaptBannerText = "BODY MARKED! QUICK MOVE CHECK (OR [SPACE])";
        this.adaptBannerTimer = 2.2;
      }
      return;
    }

    this.calibrationTimer -= dt;
    if (snapshot.isGuarding || (this.keyboardMode && this.keys.has("KeyF"))) this.calibDone.GUARD = true;
    for (const tok of this.tracker.popMoves()) {
      if (tok === "L" || tok === "R") this.calibDone.JAB = true;
      else if (tok === "H_L" || tok === "H_R") this.calibDone.HOOK = true;
      else if (tok === "U") this.calibDone.UPPER = true;
    }
    if (Object.values(this.calibDone).every(Boolean) || this.calibrationTimer <= 0.0) {
      this.calibrating = false;
      this._saveCalibProfile();
      this.sound.play("wheel_spin");
      this.adaptBannerText = "DOJO CALIBRATION COMPLETE — MAHORAGA AWAKENS!";
      this.adaptBannerTimer = 2.4;
    }
  }

  _triggerShadowDash() {
    if (!this.hasEnergyPowers || this.playerEnergy < config.DASH_COST || this.dashTimer > 0.0) return;
    this.playerStamina = Math.max(0.0, this.playerStamina - config.STAMINA_DASH_COST);
    const camFx = Math.sin(this.camera.yaw), camFz = Math.cos(this.camera.yaw);
    const camRx = camFz, camRz = -camFx;
    const mf = (this.keys.has("KeyW") ? 1 : 0) - (this.keys.has("KeyS") ? 1 : 0);
    const mr = (this.keys.has("KeyD") ? 1 : 0) - (this.keys.has("KeyA") ? 1 : 0);
    let dx, dz;
    if (Math.abs(mf) < 0.1 && Math.abs(mr) < 0.1) {
      dx = Math.sin(this.pYaw); dz = Math.cos(this.pYaw);
    } else {
      const mag = Math.hypot(mf, mr);
      dx = (camFx * mf + camRx * mr) / mag;
      dz = (camFz * mf + camRz * mr) / mag;
    }
    this.playerEnergy -= config.DASH_COST;
    this.dashVx = dx * config.DASH_SPEED;
    this.dashVz = dz * config.DASH_SPEED;
    this.dashTimer = config.DASH_DURATION;
    this.dashInvulnTimer = config.DASH_DURATION + 0.08;
    this.sound.play("dodge_whoosh");
  }

  _triggerBlackFlash() {
    if (!this.hasBlackFlash || this.playerEnergy < config.BLACK_FLASH_COST) return;
    this.playerEnergy -= config.BLACK_FLASH_COST;
    this.kbActiveMove = "BF";
    this.kbMoveDuration = 0.34;
    this.kbMoveTimer = 0.34;
    this.sound.play("combo_finisher");
    this.hitstopTimer = 0.06;
    this.invertFlashTimer = 0.07;
    this.slowmoTimer = 0.25;
    this.camera.triggerImpactSwing(Math.random() < 0.5 ? -1 : 1);
    this.lightningCenter = [this.bx, 145, this.bz];
    this.lightningColor = [230, 40, 70];
    this.lightningCore = [10, 10, 15];
    this.shakeIntensity = 24.0;
    this.shockwaves.push({ x: this.px, y: 4, z: this.pz, maxRadius: 340, color: config.VIOLET, life: 0.55, maxLife: 0.55 });

    if (Math.hypot(this.bx - this.px, this.bz - this.pz) <= 310.0 && this.sandboxMode !== "TARGET RANGE") {
      const out = this.adapter.registerTechnique("BLACK_FLASH", config.BLACK_FLASH_DAMAGE);
      if (out.immune) {
        this.sound.play("parry");
        this.floatingTexts.push({ x: this.bx, y: 200, z: this.bz, vy: 55, text: "ADAPTED! 0 DMG", color: config.GOLD_BRIGHT, life: 1.0 });
        return;
      }
      this.blackFlashesLanded += 1;
      this.bossHp = Math.max(0.0, this.bossHp - out.damageDealt);
      this.bossState = "STAGGER";
      this.bossStateTimer = 0.55;
      this._bossRecoil = -48.0;
      const dfx = this.bx - this.px, dfz = this.bz - this.pz;
      const dl = Math.hypot(dfx, dfz) || 1.0;
      this.bVx += (dfx / dl) * 540.0; this.bVz += (dfz / dl) * 540.0;
      this.pVx -= (dfx / dl) * 220.0; this.pVz -= (dfz / dl) * 220.0;
      this.pVy = Math.max(this.pVy, 85.0);
      this.activeComboBanner = `BLACK FLASH! (-${Math.round(out.damageDealt)})`;
      this.activeComboColor = config.VIOLET;
      this.activeComboTimer = 1.6;
      this.particleSys.spawnBlackFlash(this.bx, 145, this.bz);
      this.impactBursts.push({ x: this.bx, y: 145, z: this.bz, color: [230, 40, 70], rays: 45, radius: 520, life: 0.32, maxLife: 0.32, seed: Math.floor(Math.random() * 9999) });
    }
  }

  _triggerCursedCleave() {
    if (!this.hasEnergyPowers || this.playerEnergy < config.CLEAVE_COST) return;
    this.playerEnergy -= config.CLEAVE_COST;
    const fx = Math.sin(this.pYaw), fz = Math.cos(this.pYaw);
    this.projectiles.push({ x: this.px + fx * 40, y: 120 + this.py, z: this.pz + fz * 40, vx: fx * 760, vz: fz * 760, yaw: this.pYaw, color: config.CYAN, life: 1.1, isPurple: false, damage: config.CLEAVE_DAMAGE, radius: 34, hitBoss: false });
    this.sound.play("punch_heavy");
  }

  _triggerDomainExpansion() {
    if (!this.hasDomain) return;
    const cost = this.awakenedMode ? 0.0 : config.DOMAIN_COST;
    if (this.playerEnergy < cost) return;
    this.playerEnergy -= cost;
    this.domainTimer = config.DOMAIN_DURATION;
    this.domainDomeTimer = 0.80;
    this.domainMotesSpawned = false;
    this.adapter.freezeWheel(config.DOMAIN_WHEEL_FREEZE);
    this.sound.play("wheel_spin");
    this.hitstopTimer = 0.06;
    this.camera.triggerImpactSwing(1);
    this.shakeIntensity = 14.0;
    this.shockwaves.push({ x: this.px, y: 4, z: this.pz, maxRadius: config.DOMAIN_RADIUS, color: config.VIOLET, life: 0.65, maxLife: 0.65 });
    this.activeComboBanner = "DOMAIN EXPANSION: CURSED VOID";
    this.activeComboColor = config.VIOLET;
    this.activeComboTimer = 2.0;
  }

  _triggerHollowPurple() {
    if (!this.hasPurple) return;
    const cost = this.awakenedMode ? 0.0 : config.HOLLOW_PURPLE_COST;
    if (this.playerEnergy < cost) return;
    this.playerEnergy -= cost;
    const fx = Math.sin(this.pYaw), fz = Math.cos(this.pYaw);
    this.projectiles.push({ x: this.px + fx * 55, y: 130 + this.py, z: this.pz + fz * 55, vx: fx * 540, vz: fz * 540, yaw: this.pYaw, color: config.VIOLET, life: 1.6, isPurple: true, damage: config.HOLLOW_PURPLE_DAMAGE, radius: 62, hitBoss: false });
    this.pVx -= fx * 380.0;
    this.pVz -= fz * 380.0;
    this.pVy = Math.max(this.pVy, 115.0);
    this.sound.play("combo_finisher");
    this.hitstopTimer = config.HITSTOP_DURATION;
    this.invertFlashTimer = 0.07;
    this.slowmoTimer = 0.35;
    this.camera.triggerImpactSwing(-1);
    this.lightningCenter = [this.px, 130 + this.py, this.pz];
    this.shakeIntensity = 16.0;
    this.activeComboBanner = "HOLLOW TECHNIQUE: PURPLE";
    this.activeComboColor = config.VIOLET;
    this.activeComboTimer = 1.6;
  }

  _update(dt, snapshot, camDt) {
    this.elapsed += dt;
    this.fightTime += dt;
    const vDt = camDt ?? dt;

    if (this.hasEnergyPowers) {
      const regen = this.awakenedMode ? config.AWAKENED_ENERGY_REGEN : 3.5;
      this.playerEnergy = Math.min(config.MAX_ENERGY, this.playerEnergy + regen * dt);
    } else {
      this.playerEnergy = 0.0;
    }

    if (this.domainDomeTimer > 0.0) {
      this.domainDomeTimer = Math.max(0.0, this.domainDomeTimer - dt);
      if (this.domainDomeTimer <= 0.0 && !this.domainMotesSpawned) {
        this.domainMotesSpawned = true;
        this.particleSys.spawnDomainMotes(this.px, 120, this.pz);
      }
    }

    if (this.domainTimer > 0.0) {
      this.domainTimer = Math.max(0.0, this.domainTimer - vDt);
      if (this.sandboxMode !== "TARGET RANGE") this.bossHp = Math.max(0.0, this.bossHp - 8.0 * dt);
    }

    if (this.keys.has("ArrowLeft")) { this.camera.yaw -= config.CAMERA_ORBIT_SPEED * vDt; this.autoFollowCam = false; }
    if (this.keys.has("ArrowRight")) { this.camera.yaw += config.CAMERA_ORBIT_SPEED * vDt; this.autoFollowCam = false; }

    const camFx = Math.sin(this.camera.yaw), camFz = Math.cos(this.camera.yaw);
    const camRx = camFz, camRz = -camFx;

    if (this.dashInvulnTimer > 0.0) this.dashInvulnTimer = Math.max(0.0, this.dashInvulnTimer - dt);
    if (this.dodgeCooldown > 0.0) this.dodgeCooldown = Math.max(0.0, this.dodgeCooldown - dt);
    if (this.autoDashCooldown > 0.0) this.autoDashCooldown = Math.max(0.0, this.autoDashCooldown - dt);
    if (this.parryCounterTimer > 0.0) this.parryCounterTimer = Math.max(0.0, this.parryCounterTimer - dt);
    if (!(this.kbActiveMove || this.webcamPunchAnim || this.dashTimer > 0.0)) {
      this.playerStamina = Math.min(config.STAMINA_MAX, this.playerStamina + config.STAMINA_REGEN * dt);
    }

    this.px += this.pVx * dt; this.pz += this.pVz * dt;
    const pDrag = Math.exp(-9.0 * dt);
    this.pVx *= pDrag; this.pVz *= pDrag;

    this.bx += this.bVx * dt; this.bz += this.bVz * dt;
    const bDrag = Math.exp(-8.5 * dt);
    this.bVx *= bDrag; this.bVz *= bDrag;

    if (this.dashTimer > 0.0) {
      this.dashTimer = Math.max(0.0, this.dashTimer - dt);
      this.px += this.dashVx * dt;
      this.pz += this.dashVz * dt;
    } else if (this.keyboardMode) {
      const mf = (this.keys.has("KeyW") ? 1 : 0) - (this.keys.has("KeyS") ? 1 : 0);
      const mr = (this.keys.has("KeyD") ? 1 : 0) - (this.keys.has("KeyA") ? 1 : 0);
      if (Math.abs(mf) > 0 || Math.abs(mr) > 0) {
        const mag = Math.hypot(mf, mr);
        const spd = config.PLAYER_MOVE_SPEED_3D * (this.awakenedMode ? config.AWAKENED_SPEED_MULT : 1.0);
        this.px += ((camFx * mf + camRx * mr) / mag) * spd * dt;
        this.pz += ((camFz * mf + camRz * mr) / mag) * spd * dt;
      }
    }

    let isGuarding = false, isCrouching = false;
    if (this.keyboardMode) {
      this.kbCrouching = this.keys.has("KeyC");
      this.kbGuarding = this.keys.has("KeyF") && !this.kbCrouching;
      this.playerLeanX = (this.keys.has("KeyD") ? 1 : 0) - (this.keys.has("KeyA") ? 1 : 0);
      if (this.kbMoveTimer > 0.0) {
        this.kbMoveTimer = Math.max(0.0, this.kbMoveTimer - dt);
        if (this.kbMoveTimer <= 0.0) this.kbActiveMove = null;
      }
      isGuarding = this.kbGuarding; isCrouching = this.kbCrouching;
      this.tracker.popMoves();
    } else {
      const rx = Math.cos(this.pYaw), rz = -Math.sin(this.pYaw);
      const fx = Math.sin(this.pYaw), fz = Math.cos(this.pYaw);
      // Responsive head/torso/leg lateral movement
      if (Math.abs(snapshot.leanX) >= 0.12) {
        const effLean = ((Math.abs(snapshot.leanX) - 0.12) / 0.88) * Math.sign(snapshot.leanX);
        this.px += rx * effLean * config.PLAYER_MOVE_SPEED_3D * 0.95 * dt;
        this.pz += rz * effLean * config.PLAYER_MOVE_SPEED_3D * 0.95 * dt;
      }
      // Leg / depth forward-backward movement (Standing Mode)
      if (Math.abs(snapshot.moveZ || 0) >= 0.12) {
        this.px += fx * snapshot.moveZ * config.PLAYER_MOVE_SPEED_3D * 0.85 * dt;
        this.pz += fz * snapshot.moveZ * config.PLAYER_MOVE_SPEED_3D * 0.85 * dt;
      }
      this.playerLeanX = snapshot.leanX;
      this._prevSnapshotLeanX = snapshot.leanX;
      isGuarding = snapshot.isGuarding; isCrouching = snapshot.isCrouching;

      if (Math.abs(snapshot.leanX) >= 0.78 && Math.abs(this._prevSnapshotLeanX) < 0.78 && this.autoDashCooldown <= 0.0 && this.dashTimer <= 0.0 && this.hasEnergyPowers && this.playerEnergy >= config.DASH_COST) {
        const sd = snapshot.leanX > 0 ? 1 : -1;
        this.playerEnergy -= config.DASH_COST;
        this.playerStamina = Math.max(0.0, this.playerStamina - config.STAMINA_DASH_COST);
        this.dashVx = rx * sd * config.DASH_SPEED;
        this.dashVz = rz * sd * config.DASH_SPEED;
        this.dashTimer = config.DASH_DURATION;
        this.dashInvulnTimer = config.DASH_DURATION + 0.08;
        this.autoDashCooldown = 0.90;
        this.sound.play("dodge_whoosh");
        this.floatingTexts.push({ x: this.px, y: 175 + this.py, z: this.pz, vy: 35, text: "WEBCAM DASH!", color: config.CYAN, life: 0.8 });
      }

      if (snapshot.purpleHoldProgress > 0.50) {
        if (!this._purpleChargeSoundPlayed) { this._purpleChargeSoundPlayed = true; this.sound.play("purple_charge"); }
      } else {
        this._purpleChargeSoundPlayed = false;
      }

      const charge = Math.max(snapshot.purpleHoldProgress, snapshot.domainHoldProgress);
      if (charge > 0.08 && (this.awakenedMode || this.playerEnergy >= config.DOMAIN_COST)) {
        this.camera.setHandsignCharge(charge, true);
      }
      if (this.webcamPunchTimer > 0.0) {
        this.webcamPunchTimer = Math.max(0.0, this.webcamPunchTimer - dt);
        if (this.webcamPunchTimer <= 0.0) this.webcamPunchAnim = null;
      }
      for (const tok of this.tracker.popMoves()) {
        if (tok === "PURPLE_HOLD") this._triggerHollowPurple();
        else if (tok === "DOMAIN_HOLD") this._triggerDomainExpansion();
        else if (tok === "DOUBLE_THRUST") this._triggerBlackFlash();
        else if (tok === "CLEAVE_GESTURE") this._triggerCursedCleave();
        else if (tok in config.MOVE_DAMAGE) {
          this.webcamPunchAnim = tok;
          this.webcamPunchTimer = 0.22;
          this._processPlayerStrike(tok);
        }
      }
    }

    if (this.py > 0.0 || this.pVy > 0.0) {
      this.py += this.pVy * dt;
      this.pVy -= config.GRAVITY_3D * dt;
      if (this.py <= 0.0) { this.py = 0.0; this.pVy = 0.0; }
    }

    const lim = config.WORLD_HALF_SIZE - 55.0;
    this.px = Math.max(-lim, Math.min(lim, this.px));
    this.pz = Math.max(-lim, Math.min(lim, this.pz));
    this.bx = Math.max(-lim, Math.min(lim, this.bx));
    this.bz = Math.max(-lim, Math.min(lim, this.bz));

    if (this.sandboxMode !== "TARGET RANGE") {
      const dx = this.bx - this.px, dz = this.bz - this.pz;
      if (Math.hypot(dx, dz) > 10.0) {
        this.pYaw = Math.atan2(dx, dz);
        this.bYaw = Math.atan2(-dx, -dz);
      }
    }

    // Update target range bags spring sway
    for (const bag of this.bags) {
      bag.flashTimer = Math.max(0, bag.flashTimer - dt);
      bag.velX += -bag.swayX * 28.0 * dt;
      bag.velZ += -bag.swayZ * 28.0 * dt;
      bag.velX *= Math.exp(-5.0 * dt);
      bag.velZ *= Math.exp(-5.0 * dt);
      bag.swayX += bag.velX * dt;
      bag.swayZ += bag.velZ * dt;
    }

    this._updateProjectiles(dt);

    const nowSec = performance.now() / 1000.0;
    while (this.comboBuffer.length && (nowSec - this.comboBuffer[0][0]) > config.COMBO_WINDOW) {
      this.comboBuffer.shift();
    }

    if (this.sandboxMode !== "TARGET RANGE") {
      if (isGuarding && !this.wasGuarding) this.guardStartTime = this.elapsed;
      this.wasGuarding = isGuarding;

      if (!this.bossEnraged && ["BOSS FIGHT", "OVERDRIVE POWER", "ENDLESS SURVIVAL"].includes(this.sandboxMode) &&
        (this.bossHp <= this.levelCfg.boss_hp * 0.50 || this.adapter.wheelSpins >= 6)) {
        this.bossEnraged = true;
        this.adaptBannerText = "MAHORAGA ENRAGED: PHASE 2!";
        this.adaptBannerTimer = 2.4;
        this.sound.play("wheel_spin");
        this.shakeIntensity = Math.max(this.shakeIntensity, 12.0);
      }

      if (this.adapter.update(dt, isGuarding) && this.bossAggressive && (this.bossState === "IDLE" || this.bossState === "WINDUP")) {
        this.bossState = "OVERHEAD_TELEGRAPH";
        this.bossStateTimer = config.OVERHEAD_SLAM_TELEGRAPH;
        this.sound.play("slam_warning");
      }

      for (const spin of this.adapter.popWheelSpins()) {
        this.wheelTargetDeg += config.WHEEL_STEP_DEG;
        this.wheelFlashTimer = 0.55;
        this.bossHp = Math.min(this.levelCfg.boss_hp, this.bossHp + config.WHEEL_SPIN_HEAL);
        this.adaptBannerText = `${spin.bannerText} (+15 HP | ${this.adapter.wheelSpins}/8)`;
        this.adaptBannerTimer = 2.6;
        this.sound.play("wheel_spin");
        this.camera.triggerWheelTilt();
        this.shockwaves.push({ x: this.bx, y: 250, z: this.bz, maxRadius: 175, color: [255, 200, 40], life: 0.55, maxLife: 0.55 });
        this.particleSys.spawnWheelDust(this.bx, 250, this.bz);
      }

      this._updateBoss(dt, isGuarding, isCrouching);
    }

    if (this.autoFollowCam && !this.draggingMouse && !this.keys.has("ArrowLeft") && !this.keys.has("ArrowRight")) {
      const desiredYaw = this.pYaw + 0.22;
      const yawDiff = ((desiredYaw - this.camera.yaw + Math.PI) % (Math.PI * 2)) - Math.PI;
      this.camera.yaw += yawDiff * Math.min(1.0, vDt * 2.2);
    }

    const tx = 0.42 * this.px + 0.58 * this.bx;
    const ty = 105.0 + this.py * 0.25;
    const tz = 0.42 * this.pz + 0.58 * this.bz;
    const ck = Math.min(1.0, vDt * 8.0);
    this.camera.target[0] += (tx - this.camera.target[0]) * ck;
    this.camera.target[1] += (ty - this.camera.target[1]) * ck;
    this.camera.target[2] += (tz - this.camera.target[2]) * ck;

    this._updateVisualsOnly(vDt);

    if (["BOSS FIGHT", "OVERDRIVE POWER", "ENDLESS SURVIVAL"].includes(this.sandboxMode)) {
      if (this.bossHp <= 0.0) {
        if (this.sandboxMode === "ENDLESS SURVIVAL") {
          this.endlessWave += 1;
          this.bossEnraged = false;
          const sc = 1.0 + 0.15 * (this.endlessWave - 1);
          this.bossHp = this.levelCfg.boss_hp * sc;
          this.playerHp = Math.min(config.PLAYER_MAX_HP, this.playerHp + 60.0);
          this.adaptBannerText = `WAVE ${this.endlessWave}: MAHORAGA RETURNS!`;
          this.adaptBannerTimer = 2.8;
          this.sound.play("wheel_spin");
        } else if (this.levelIdx < config.LEVELS.length - 1) {
          this.levelIdx += 1;
          this.bossEnraged = false;
          const cfg = this.levelCfg;
          this.adapter.configureLevel(cfg.max_res, cfg.res_gain);
          this.bossHp = cfg.boss_hp;
          this.playerHp = Math.min(config.PLAYER_MAX_HP, this.playerHp + (config.PLAYER_MAX_HP - this.playerHp) * 0.5);
          this.adaptBannerText = `LEVEL CLEAR! NEXT: ${cfg.name}`;
          this.adaptBannerTimer = 3.0;
        } else {
          this.bossHp = 0.0;
          this.matchOver = "VICTORY";
          const score = (this.playerHp / config.PLAYER_MAX_HP) * 50 + this.blackFlashesLanded * 15 + Math.min(30, this.maxComboCount * 4) - this.fightTime * 0.2;
          const rank = score >= 65 ? "S" : (score >= 45 ? "A" : (score >= 25 ? "B" : "C"));
          this._recordLeaderboard(rank);
        }
      } else if (this.playerHp <= 0.0) {
        this.playerHp = 0.0;
        this.matchOver = "DEFEAT";
        this._recordLeaderboard("D");
      }
    }
  }

  _updateProjectiles(dt) {
    const alive = [];
    for (const proj of this.projectiles) {
      proj.life -= dt;
      if (proj.life <= 0.0) continue;
      proj.x += proj.vx * dt;
      proj.z += proj.vz * dt;
      if (!proj.hitBoss && Math.hypot(this.bx - proj.x, this.bz - proj.z) < proj.radius + 32.0) {
        proj.hitBoss = true;
        const tech = proj.isPurple ? "HOLLOW_PURPLE" : "CLEAVE";
        const out = this.adapter.registerTechnique(tech, proj.damage);
        const pSpd = Math.hypot(proj.vx, proj.vz) || 1.0;
        if (proj.isPurple) {
          this.adapter.stripResistances();
          this.wheelTargetDeg = 0.0;
          this.bossState = "STAGGER";
          this.bossStateTimer = 0.65;
          this.bVx += (proj.vx / pSpd) * 460.0;
          this.bVz += (proj.vz / pSpd) * 460.0;
          this.floorScars.push({ x: this.bx, z: this.bz, radius: 115, yaw: proj.yaw, color: [160, 32, 240], life: 4.0, maxLife: 4.0 });
        } else {
          this.bVx += (proj.vx / pSpd) * 180.0;
          this.bVz += (proj.vz / pSpd) * 180.0;
        }
        this.bossHp = Math.max(0.0, this.bossHp - out.damageDealt);
        this.sound.play(proj.isPurple ? "combo_finisher" : "punch_heavy");
        this.shockwaves.push({ x: this.bx, y: 4, z: this.bz, maxRadius: 280, color: proj.color, life: 0.45, maxLife: 0.45 });
        if (!proj.isPurple) continue;
      }
      if (Math.abs(proj.x) < config.WORLD_HALF_SIZE + 80.0 && Math.abs(proj.z) < config.WORLD_HALF_SIZE + 80.0) {
        alive.push(proj);
      }
    }
    this.projectiles = alive;
  }

  _processPlayerStrike(token) {
    const nowSec = performance.now() / 1000.0;
    this.lastDetectedMove = token;
    this.lastPlayerStrikeTime = this.elapsed;
    this.totalPunchesThrown += 1;
    this.playerPunchTimes.push(nowSec);
    if (this.playerPunchTimes.length > 10) this.playerPunchTimes.shift();
    this.comboBuffer.push([nowSec, token]);

    const exhausted = this.playerStamina < config.STAMINA_PUNCH_COST;
    this.playerStamina = Math.max(0.0, this.playerStamina - config.STAMINA_PUNCH_COST);

    if (this.sandboxMode === "TARGET RANGE") {
      const [dName, seq] = DRILLS[this.drillIdx];
      if (token === seq[this.drillStep]) {
        this.drillStep += 1;
        if (this.drillStep >= seq.length) {
          this.drillsCompleted += 1;
          this.drillStep = 0;
          this.drillIdx = (this.drillIdx + 1) % DRILLS.length;
          this.activeComboBanner = `DRILL COMPLETE: ${dName}!`;
          this.activeComboColor = config.GOLD_BRIGHT;
          this.activeComboTimer = 1.4;
          this.sound.play("combo_finisher");
        }
      } else {
        this.drillStep = token === seq[0] ? 1 : 0;
      }
      for (const bag of this.bags) {
        if (Math.hypot(bag.x - this.px, bag.z - this.pz) <= config.STRIKE_REACH_3D + 25.0) {
          bag.hits += 1;
          bag.flashTimer = 0.16;
          const dxB = bag.x - this.px, dzB = bag.z - this.pz;
          const dlB = Math.hypot(dxB, dzB) || 1.0;
          bag.velX += (dxB / dlB) * 180.0;
          bag.velZ += (dzB / dlB) * 180.0;
          this.particleSys.spawnHitImpact(bag.x, 145, bag.z, config.CYAN);
        }
      }
      this.sound.play(["H_L", "H_R", "U"].includes(token) ? "punch_heavy" : "punch_light");
      return;
    }

    const distToBoss = Math.hypot(this.bx - this.px, this.bz - this.pz);
    if (distToBoss > config.STRIKE_REACH_3D && distToBoss <= config.STRIKE_REACH_3D + 55.0) {
      // Subtle step-in lunge assist so close-range webcam punches don't whiff by a few pixels
      const step = distToBoss - config.STRIKE_REACH_3D + 14.0;
      const dxL = this.bx - this.px, dzL = this.bz - this.pz;
      this.px += (dxL / distToBoss) * step;
      this.pz += (dzL / distToBoss) * step;
    } else if (distToBoss > config.STRIKE_REACH_3D + 55.0) {
      if (!this.keyboardMode && this.hasEnergyPowers && this.playerEnergy >= config.CLEAVE_COST) this._triggerCursedCleave();
      else this.sound.play("punch_light");
      return;
    }

    let baseDmg = (config.MOVE_DAMAGE[token] || 10.0) * (this.awakenedMode ? config.AWAKENED_DAMAGE_MULT : 1.0);
    if (exhausted) baseDmg *= 0.60;
    if (this.parryCounterTimer > 0.0) {
      baseDmg *= 1.60;
      this.parryCounterTimer = 0.0;
      this.floatingTexts.push({ x: this.bx, y: 200, z: this.bz, vy: 40, text: "COUNTER HIT!", color: config.GOLD_BRIGHT, life: 0.9 });
    }

    const out = this.adapter.registerStrike(token, baseDmg);
    const ix = 0.5 * (this.px + this.bx), iy = 145 + this.py, iz = 0.5 * (this.pz + this.bz);

    if ((out.parried || out.immune) && this.domainTimer <= 0.0) {
      this.sound.play("parry");
      this.hitstopTimer = config.HITSTOP_DURATION;
      this.crossFlares.push([[ix, iy, iz], config.GOLD_BRIGHT, 0.25, 0.25]);
      this.particleSys.spawnSwordSparks(ix, iy, iz);
      this.floatingTexts.push({ x: ix, y: iy + 25, z: iz, vy: 45, text: out.immune ? "ADAPTED! 0 DMG" : "PARRIED!", color: config.GOLD_BRIGHT, life: 1.0 });
      if (this.bossAggressive) {
        this.bossState = "PARRY_COUNTER";
        this.bossStateTimer = 0.35;
        this.bossHitResolved = false;
      }
      return;
    }

    const dealt = this.domainTimer > 0.0 ? baseDmg : out.damageDealt;
    this.totalHits += 1;
    this.maxComboCount = Math.max(this.maxComboCount, this.comboBuffer.length);
    if (this.hasEnergyPowers) this.playerEnergy = Math.min(config.MAX_ENERGY, this.playerEnergy + config.ENERGY_PER_HIT);
    this.bossHp = Math.max(0.0, this.bossHp - dealt);
    const isHeavy = ["H_L", "H_R", "U"].includes(token);
    this.sound.play(isHeavy ? "punch_heavy" : "punch_light");
    this.shakeIntensity = Math.max(this.shakeIntensity, isHeavy ? 10.5 : 6.0);
    if (isHeavy) this.hitstopTimer = Math.max(this.hitstopTimer, 0.03);

    const kdx = this.bx - this.px, kdz = this.bz - this.pz;
    const kdl = Math.hypot(kdx, kdz) || 1.0;
    const kbForce = isHeavy ? 240.0 : 145.0;
    this.bVx += (kdx / kdl) * kbForce; this.bVz += (kdz / kdl) * kbForce;
    this.pVx += (kdx / kdl) * 90.0; this.pVz += (kdz / kdl) * 90.0;

    // Poise / Hit-Flinch Rhythm: delay boss startup mid-combo until poise breaks -> Hyper-Armor
    this.bossPoise = Math.max(0.0, this.bossPoise - (isHeavy ? 28.0 : 18.0));
    if (this.bossState === "IDLE") {
      this.bossAttackCooldown = Math.min(0.75, this.bossAttackCooldown + (isHeavy ? 0.26 : 0.18));
    }
    if (this.bossPoise <= 0.0 && this.bossState !== "STAGGER" && !this.bossHyperArmor) {
      this.bossPoise = 100.0;
      this.bossHyperArmor = true;
      this.bossState = "STAGGER";
      this.bossStateTimer = 0.36;
      this.floatingTexts.push({ x: this.bx, y: 235, z: this.bz, vy: 32, text: "POISE BREAK!", color: config.GOLD_BRIGHT, life: 0.9 });
    }

    const sparkCol = out.resistanceApplied < 0.35 ? config.CYAN : config.ORANGE;
    this.particleSys.spawnHitImpact(ix, iy, iz, sparkCol);
    this.shockwaves.push({ x: ix, y: iy, z: iz, maxRadius: 95, color: sparkCol, life: 0.25, maxLife: 0.25 });
    this.floatingTexts.push({ x: ix, y: iy + 20, z: iz, vy: 40, text: `-${Math.round(dealt)}`, color: sparkCol, life: 0.8 });

    let comboInfo = null;
    if (this.comboBuffer.length >= 4) {
      comboInfo = config.FOUR_HIT_COMBOS[this.comboBuffer.slice(-4).map((x) => x[1]).join(",")];
    }
    if (!comboInfo && this.comboBuffer.length >= 3) {
      comboInfo = config.COMBOS[this.comboBuffer.slice(-3).map((x) => x[1]).join(",")];
    }
    if (comboInfo) {
      this.bossHp = Math.max(0.0, this.bossHp - comboInfo.bonus_damage);
      this.sound.play("combo_finisher");
      this.hitstopTimer = 0.06;
      this.invertFlashTimer = 0.07;
      this.slowmoTimer = 0.15;
      this.camera.triggerImpactSwing(Math.random() < 0.5 ? -1 : 1);
      this.lightningCenter = [ix, iy, iz];
      this.lightningColor = [255, 242, 178];
      this.lightningCore = [255, 255, 255];
      this.activeComboBanner = `COMBO FINISHER: ${comboInfo.name.toUpperCase()}!`;
      this.activeComboColor = comboInfo.color;
      this.activeComboTimer = 1.6;
      this.impactBursts.push({ x: ix, y: iy, z: iz, color: [255, 242, 178], rays: 35, radius: 580, life: 0.38, maxLife: 0.38, seed: Math.floor(Math.random() * 9999) });
      this.shockwaves.push({ x: ix, y: 3, z: iz, maxRadius: 240, color: [255, 242, 178], life: 0.45, maxLife: 0.45 });
      this.shockwaves.push({ x: ix, y: 3, z: iz, maxRadius: 150, color: [255, 255, 255], life: 0.35, maxLife: 0.35 });
      this.bossState = "STAGGER";
      this.bossStateTimer = 0.45;
      this.bVx += (kdx / kdl) * 260.0; this.bVz += (kdz / kdl) * 260.0;
      this.comboBuffer.length = 0;
    }
  }

  _getBossAdaptSpeed() {
    const timeProg = Math.min(1.0, this.fightTime / 75.0);
    const spinProg = Math.min(1.0, this.adapter.wheelSpins / config.TOTAL_ADAPTATION_SPINS);
    const adaptProg = Math.min(1.0, 0.55 * timeProg + 0.45 * spinProg + 0.25 * Math.max(timeProg, spinProg));
    let playerMult = 1.0;
    if (this.playerPunchTimes.length >= 3) {
      const ivs = [];
      for (let i = 1; i < this.playerPunchTimes.length; i++) {
        const d = this.playerPunchTimes[i] - this.playerPunchTimes[i - 1];
        if (d >= 0.08 && d <= 2.5) ivs.push(d);
      }
      if (ivs.length) {
        const avgIv = ivs.reduce((a, b) => a + b, 0) / ivs.length;
        playerMult = Math.max(0.75, Math.min(1.55, 0.48 / Math.max(0.22, avgIv)));
      }
    }
    return [adaptProg, playerMult];
  }

  _startReplicatedBossMove(token, windupMult = 1.0) {
    this.bossMoveToken = token;
    if (token === "R" || token === "H_R") {
      this.bossStrikeArm = "RIGHT"; this.bossAttackType = "GOLD";
    } else {
      this.bossStrikeArm = "LEFT"; this.bossAttackType = "BLUE";
    }
    this.bossState = "WINDUP";
    this.bossStateTimer = Math.max(0.52, config.BOSS_HEAVY_WINDUP * windupMult);
    this.bossWindupTotal = this.bossStateTimer;
  }

  _updateBoss(dt, isGuarding, isCrouching) {
    if (!this.bossAggressive) { this.bossState = "IDLE"; return; }
    const dx = this.px - this.bx, dz = this.pz - this.bz;
    const dist = Math.hypot(dx, dz);
    const cfg = this.levelCfg;
    const [adaptProg, playerMult] = this._getBossAdaptSpeed();
    const bossTempo = (0.58 + (1.05 * playerMult - 0.58) * adaptProg) * (this.bossEnraged ? 1.18 : 1.0);

    if (this.bossState === "IDLE") {
      this.bossPoise = Math.min(100.0, this.bossPoise + 18.0 * dt);
      this.bossFootworkTimer -= dt * bossTempo;
      if (this.bossFootworkTimer <= 0.0) {
        this.bossFootworkTimer = 0.35 + Math.random() * 0.55;
        const dirs = [-1.0, 1.0, -0.5, 0.5, 0.0];
        this.bossStrafeDir = dirs[Math.floor(Math.random() * dirs.length)];
        if (dist > 225.0 && Math.random() < (0.35 + 0.40 * adaptProg)) {
          this.bVx += (dx / Math.max(1.0, dist)) * (210.0 * bossTempo);
          this.bVz += (dz / Math.max(1.0, dist)) * (210.0 * bossTempo);
        } else if (dist < 130.0 && Math.random() < 0.45) {
          this.bVx -= (dx / Math.max(1.0, dist)) * (160.0 * bossTempo);
          this.bVz -= (dz / Math.max(1.0, dist)) * (160.0 * bossTempo);
        }
      }
      if (dist > 165.0) {
        this.bx += (dx / Math.max(1.0, dist)) * cfg.stalk_speed * bossTempo * dt;
        this.bz += (dz / Math.max(1.0, dist)) * cfg.stalk_speed * bossTempo * dt;
      }
      const strafe = (this.bossStrafeDir * 88.0 + Math.sin(this.elapsed * 2.6) * 28.0) * bossTempo * dt;
      this.bx += (-dz / Math.max(1.0, dist)) * strafe;
      this.bz += (dx / Math.max(1.0, dist)) * strafe;

      const cdRate = bossTempo * (this.adapter.predictedMove ? 1.18 : 1.0);
      this.bossAttackCooldown -= dt * cdRate;
      if (this.bossAttackCooldown <= 0.0 && dist <= 315.0) {
        const rep = this.adapter.getReplicatedCombo();
        const windupScale = Math.max(0.38, Math.min(1.08, 1.05 / Math.max(0.55, bossTempo)));
        if (rep.length && !isGuarding && Math.random() < (0.28 + 0.35 * adaptProg)) {
          this.bossComboQueue = rep;
          const tok = this.bossComboQueue.shift();
          this._startReplicatedBossMove(tok, 0.58 * windupScale);
          const lbl = rep.map((t) => (config.MOVE_NAMES[t] || t).split(" ")[0]).join(" -> ");
          this.sound.play("mimic_chime");
          this.floatingTexts.push({ x: this.bx, y: 255, z: this.bz, vy: 30, text: `MIMIC: ${lbl}`, color: config.GOLD_BRIGHT, life: 1.1 });
        } else if (!isGuarding && Math.random() < (0.25 + 0.45 * adaptProg)) {
          const combos = [["L", "R"], ["L", "R", "H_L"], ["R", "H_L", "U"], ["L", "H_R"], ["H_L", "R"], ["L", "U"]];
          this.bossComboQueue = [...combos[Math.floor(Math.random() * combos.length)]];
          const tok = this.bossComboQueue.shift();
          this._startReplicatedBossMove(tok, (0.48 + Math.random() * 0.17) * windupScale);
        } else {
          this.bossComboQueue = [];
          const [atkType, arm] = this.adapter.chooseAttackStrategy(isGuarding, dist, Math.random());
          if (atkType === "OVERHEAD_TELEGRAPH") {
            this.bossState = "OVERHEAD_TELEGRAPH";
            this.bossStateTimer = Math.max(0.68, 0.78 * windupScale);
            this.bossWindupTotal = this.bossStateTimer;
            this.sound.play("warning_tone");
          } else {
            this.bossAttackType = atkType;
            this.bossStrikeArm = arm;
            this.bossMoveToken = arm === "RIGHT" ? "R" : "L";
            this.bossState = "WINDUP";
            this.bossStateTimer = Math.max(0.52, (0.46 + Math.random() * 0.14) * windupScale);
            this.bossWindupTotal = this.bossStateTimer;
          }
        }
      }
    } else if (this.bossState === "WINDUP") {
      if (dist > 170.0) {
        this.bx += (dx / Math.max(1.0, dist)) * cfg.stalk_speed * 1.15 * bossTempo * dt;
        this.bz += (dz / Math.max(1.0, dist)) * cfg.stalk_speed * 1.15 * bossTempo * dt;
      }
      this.bossStateTimer -= dt;
      if (this.bossStateTimer <= 0.0) {
        this.bossState = "STRIKE";
        this.bossStateTimer = 0.18;
        // Forward strike lunge so Mahoraga closes distance and hits reliably
        if (dist > 90.0) {
          this.bVx += (dx / Math.max(1.0, dist)) * 320.0;
          this.bVz += (dz / Math.max(1.0, dist)) * 320.0;
        }
        const isSword = this.bossAttackType === "GOLD" || this.bossAttackType === "WORLD_SLASH";
        let reach = isSword ? 275.0 * config.SWORD_REACH_MULT : 280.0;
        if (this.bossAttackType === "WORLD_SLASH") {
          reach += 45.0;
          this.crossFlares.push([[this.px, 130 + this.py, this.pz], config.CRIMSON, 0.28, 0.28]);
          this.floorScars.push({ x: this.px, z: this.pz, radius: 95, yaw: this.bYaw, color: config.CRIMSON, life: 3.8, maxLife: 3.8 });
        }
        if (dist <= reach) {
          const dmg = cfg.damage * (this.bossAttackType === "WORLD_SLASH" ? 1.25 : 1.0);
          this._resolveBossHit(dmg, this.bossAttackType === "WORLD_SLASH", isGuarding, isCrouching, isSword);
        }
      }
    } else if (["STRIKE", "PARRY_COUNTER", "OVERHEAD_SLAM", "STAGGER"].includes(this.bossState)) {
      this.bossStateTimer -= dt;
      if (this.bossState === "PARRY_COUNTER" && !this.bossHitResolved && this.bossStateTimer <= 0.14) {
        this.bossHitResolved = true;
        if (dist <= 265.0) this._resolveBossHit(cfg.counter_damage, false, isGuarding, isCrouching, false);
      }
      if (this.bossStateTimer <= 0.0) {
        if (this.bossState === "STRIKE" && this.bossComboQueue.length && dist <= 290.0 * config.SWORD_REACH_MULT) {
          const nextTok = this.bossComboQueue.shift();
          const chainMult = Math.max(0.28, 0.56 - 0.24 * adaptProg) / Math.max(0.65, playerMult);
          this._startReplicatedBossMove(nextTok, chainMult);
        } else {
          this.bossComboQueue = [];
          this.bossHyperArmor = false;
          this.bossState = "IDLE";
          const baseCd = 0.32 + Math.random() * 0.46;
          this.bossAttackCooldown = Math.max(0.18, baseCd / Math.max(0.55, bossTempo));
        }
      }
    } else if (this.bossState === "OVERHEAD_TELEGRAPH") {
      if (this.bossEnraged && dist > 180.0) {
        this.bx += (dx / Math.max(1.0, dist)) * 260.0 * dt;
        this.bz += (dz / Math.max(1.0, dist)) * 260.0 * dt;
      }
      this.bossStateTimer -= dt;
      if (this.bossStateTimer <= 0.0) {
        this.bossState = "OVERHEAD_SLAM";
        this.bossStateTimer = 0.35;
        this.sound.play("slam_hit");
        this.floorScars.push({ x: this.px, z: this.pz, radius: 105, yaw: this.bYaw, color: config.CRIMSON, life: 3.8, maxLife: 3.8 });
        if (dist <= 320.0) this._resolveBossHit(cfg.slam_damage, true, isGuarding, isCrouching, false);
      }
    }
  }

  _resolveBossHit(dmg, unblockable, isGuarding, isCrouching, sword) {
    const ddx = this.px - this.bx, ddz = this.pz - this.bz;
    const ddl = Math.hypot(ddx, ddz) || 1.0;
    const nx = ddx / ddl, nz = ddz / ddl;

    // Combo-cancel dodge grace window (0.20s after player punch)
    const cancelGrace = (this.elapsed - this.lastPlayerStrikeTime) <= 0.20;
    const slipThresh = cancelGrace ? 0.25 : 0.35;
    const slipped = !unblockable && Math.abs(this.playerLeanX) >= slipThresh;
    const ducked = isCrouching;
    if (this.dashInvulnTimer > 0.0 || slipped || ducked) {
      this.kbActiveMove = null;
      this.webcamPunchAnim = null;
      if (this.dodgeCooldown <= 0.0) {
        this.dodgeCooldown = 0.35;
        if (this.hasEnergyPowers) this.playerEnergy = Math.min(config.MAX_ENERGY, this.playerEnergy + 12.0);
        this.sound.play("dodge_whoosh");
        this.slowmoTimer = Math.max(this.slowmoTimer, 0.10);
        const label = ducked ? "DUCK DODGE!" : (slipped ? "SLIP DODGE!" : "PERFECT DODGE!");
        this.floatingTexts.push({ x: this.px, y: 185 + this.py, z: this.pz, vy: 40, text: label, color: config.CYAN, life: 0.9 });
        const side = this.playerLeanX < 0 ? -1.0 : 1.0;
        this.pVx += (-nz * side) * 240.0;
        this.pVz += (nx * side) * 240.0;
      }
      return;
    }

    if (unblockable) {
      this.playerHp = Math.max(0.0, this.playerHp - dmg);
      this.pVx += nx * 380.0; this.pVz += nz * 380.0;
      this.pVy = Math.max(this.pVy, 135.0);
      this.shakeIntensity = Math.max(this.shakeIntensity, 26.0);
      this.hitstopTimer = Math.max(this.hitstopTimer, 0.06);
      this.damageFlashTimer = 0.30;
      this.camera.triggerImpactSwing(Math.random() < 0.5 ? -1 : 1);
      this.particleSys.spawnHitImpact(this.px, 135 + this.py, this.pz, config.CRIMSON);
      this.floatingTexts.push({ x: this.px, y: 180, z: this.pz, vy: 40, text: `SLAM -${Math.round(dmg)}!`, color: config.CRIMSON, life: 1.0 });
    } else if (isGuarding) {
      if (this.elapsed - this.guardStartTime <= 0.24) {
        this.sound.play("parry");
        this.hitstopTimer = 0.06;
        this.bossState = "STAGGER";
        this.bossStateTimer = 0.65;
        this.parryCounterTimer = 1.4;
        if (this.hasEnergyPowers) this.playerEnergy = Math.min(config.MAX_ENERGY, this.playerEnergy + 20.0);
        this.crossFlares.push([[this.px, 135 + this.py, this.pz], config.GOLD_BRIGHT, 0.28, 0.28]);
        this.particleSys.spawnSwordSparks(this.px, 135 + this.py, this.pz);
        this.floatingTexts.push({ x: this.px, y: 185 + this.py, z: this.pz, vy: 45, text: "PARRY! COUNTER READY!", color: config.GOLD_BRIGHT, life: 1.0 });
        return;
      }
      const chip = sword ? dmg * config.SWORD_CHIP_RATIO : 0.0;
      this.playerHp = Math.max(0.0, this.playerHp - chip);
      this.pVx += nx * 150.0; this.pVz += nz * 150.0;
      this.shakeIntensity = Math.max(this.shakeIntensity, sword ? 10.0 : 6.0);
      this.hitstopTimer = Math.max(this.hitstopTimer, 0.025);
      this.sound.play("guard_block");
      if (sword) {
        this.crossFlares.push([[this.px, 135 + this.py, this.pz], config.GOLD_BRIGHT, 0.25, 0.25]);
        this.particleSys.spawnSwordSparks(this.px, 135 + this.py, this.pz);
      }
    } else {
      this.playerHp = Math.max(0.0, this.playerHp - dmg);
      this.pVx += nx * 300.0; this.pVz += nz * 300.0;
      this.shakeIntensity = Math.max(this.shakeIntensity, 18.0);
      this.hitstopTimer = Math.max(this.hitstopTimer, 0.045);
      this.damageFlashTimer = 0.22;
      this.camera.triggerImpactSwing(Math.random() < 0.5 ? -1 : 1);
      this.particleSys.spawnHitImpact(this.px, 135 + this.py, this.pz, config.CRIMSON);
      this.sound.play("punch_heavy");
    }
  }

  _updateVisualsOnly(dt) {
    const diff = this.wheelTargetDeg - this.wheelAngleDeg;
    this.wheelAngleDeg += Math.abs(diff) > 0.05 ? diff * (1.0 - Math.exp(-7.5 * dt)) : diff;
    if (this.adapter.wheelFrozenTimer <= 0.0) this.wheelIdleDeg = (this.wheelIdleDeg + 8.0 * dt) % 360.0;

    this.wheelFlashTimer = Math.max(0, this.wheelFlashTimer - dt);
    this.adaptBannerTimer = Math.max(0, this.adaptBannerTimer - dt);
    this.activeComboTimer = Math.max(0, this.activeComboTimer - dt);
    this.shakeIntensity = Math.max(0, this.shakeIntensity - config.SCREEN_SHAKE_DECAY * dt);
    this.invertFlashTimer = Math.max(0, this.invertFlashTimer - dt);
    this.damageFlashTimer = Math.max(0, this.damageFlashTimer - dt);

    this.camera.updateCinematics(dt);
    this._updateBossPoseSmoothing(dt);
    this.particleSys.update(dt);

    this.shockwaves = this.shockwaves.filter((s) => (s.life -= dt) > 0);
    this.impactBursts = this.impactBursts.filter((b) => (b.life -= dt) > 0);
    this.floatingTexts = this.floatingTexts.filter((f) => { f.y += f.vy * dt; f.life -= dt; return f.life > 0; });
    this.floorScars = this.floorScars.filter((s) => (s.life -= dt) > 0);
    this.crossFlares = this.crossFlares.filter((c) => (c[2] -= dt) > 0);
  }

  _updateBossPoseSmoothing(dt) {
    const sx = Math.sin(this.elapsed * 4.8) * 10.0;
    const sy = Math.cos(this.elapsed * 5.6) * 7.0;
    let tRec = this.bossState === "STAGGER" ? -24.0 : ((this.bossState === "STRIKE" || this.bossState === "PARRY_COUNTER") ? 32.0 : 0.0);
    let tlEl = [-60 + sx, 152 + sy, 20];
    let tlWr = this.adapter.predictedMove ? [-26 + sx, 162 + sy, 58] : [-44 + sx, 134 + sy, 46];
    let trEl = [60 - sx, 150 - sy, 18];
    let trWr = [46 - sx, 128 - sy, 48];

    if (this.bossState === "WINDUP") {
      // Two-stage anticipation: pull back deeply in 0-72%, then coil for snap
      const wp = Math.max(0.0, Math.min(1.0, 1.0 - this.bossStateTimer / Math.max(0.1, this.bossWindupTotal)));
      const easeOut = 1.0 - Math.pow(1.0 - Math.min(1.0, wp / 0.72), 2);
      tRec = -18.0 * easeOut;
      if (this.bossMoveToken === "H_L") { tlEl = [-98, 176, 2]; tlWr = [-108, 182, 26]; }
      else if (this.bossMoveToken === "H_R") { trEl = [98, 176, 2]; trWr = [108, 182, 26]; }
      else if (this.bossMoveToken === "U") { tlEl = [-58, 114, 6]; tlWr = [-44, 90, 20]; }
      else if (this.bossStrikeArm === "LEFT") { tlEl = [-70, 196, -14]; tlWr = [-56, 218, -26]; }
      else { trEl = [68, 202, -10]; trWr = [58, 226, -22]; }
    } else if (this.bossState === "STRIKE" || this.bossState === "PARRY_COUNTER") {
      if (this.bossMoveToken === "H_L" && this.bossState === "STRIKE") { tlEl = [-18, 172, 88]; tlWr = [24, 168, 126]; }
      else if (this.bossMoveToken === "H_R" && this.bossState === "STRIKE") { trEl = [18, 172, 88]; trWr = [-24, 168, 126]; }
      else if (this.bossMoveToken === "U" && this.bossState === "STRIKE") { tlEl = [-26, 186, 70]; tlWr = [-6, 232, 106]; }
      else if (this.bossStrikeArm === "LEFT" && this.bossState === "STRIKE") { tlEl = [-34, 154, 78]; tlWr = [-10, 144, 134]; }
      else { trEl = [36, 152, 76]; trWr = [12, 140, 130]; }
    } else if (this.bossState === "OVERHEAD_TELEGRAPH") {
      tRec = -14.0;
      tlEl = [-42, 248, 10]; tlWr = [-22, 290, 24];
      trEl = [42, 250, 10]; trWr = [22, 292, 24];
    } else if (this.bossState === "OVERHEAD_SLAM") {
      tlEl = [-24, 112, 82]; tlWr = [-12, 38, 132];
      trEl = [24, 110, 82]; trWr = [12, 35, 135];
    }

    const [adaptProg, playerMult] = this._getBossAdaptSpeed();
    const isSnap = this.bossState === "STRIKE" || this.bossState === "OVERHEAD_SLAM" || this.bossState === "PARRY_COUNTER";
    const armRate = isSnap ? 38.0 : (14.0 + (26.0 * Math.min(1.3, playerMult) - 14.0) * adaptProg);
    const k = 1.0 - Math.exp(-armRate * dt);
    this._bossRecoil += (tRec - this._bossRecoil) * k;
    for (let i = 0; i < 3; i++) {
      this._bossLEl[i] += (tlEl[i] - this._bossLEl[i]) * k;
      this._bossLWr[i] += (tlWr[i] - this._bossLWr[i]) * k;
      this._bossREl[i] += (trEl[i] - this._bossREl[i]) * k;
      this._bossRWr[i] += (trWr[i] - this._bossRWr[i]) * k;
    }
  }

  _localToWorld(ox, oy, oz, yaw, lx, ly, lz) {
    const cy = Math.cos(yaw), sy = Math.sin(yaw);
    return [ox + lx * cy + lz * sy, oy + ly, oz - lx * sy + lz * cy];
  }

  _render(snapshot) {
    if (this.shakeIntensity > 0.2) {
      this.camera.shakeX = (Math.random() * 2 - 1) * this.shakeIntensity;
      this.camera.shakeY = (Math.random() * 2 - 1) * this.shakeIntensity;
    } else {
      this.camera.shakeX = 0; this.camera.shakeY = 0;
    }

    this.camera.updateBasis();
    this.dq.clear();

    let bg = config.BG_COLOR;
    if (this.invertFlashTimer > 0.0) bg = Math.floor(this.invertFlashTimer * 60) % 2 === 0 ? "#f2f2f8" : "#0a0a0e";
    else if (this.domainTimer > 0.0) bg = "#04040a";
    this.ctx.fillStyle = bg;
    this.ctx.fillRect(0, 0, config.WIDTH, config.HEIGHT);

    const lim = config.WORLD_HALF_SIZE;
    const [lvlGrid, lvlEdge] = config.LEVEL_THEMES[Math.min(this.levelIdx, config.LEVEL_THEMES.length - 1)];
    const pulseCol = this.arenaPulseTimer > 0.0 ? this.arenaPulseColor : lvlEdge;
    const gridCol = this.domainTimer > 0.0 ? [120, 45, 195] : lvlGrid;
    const edgeCol = this.domainTimer > 0.0 ? [175, 70, 245] : pulseCol;

    for (let v = -lim; v <= lim + 1.0; v += config.GRID_STEP_3D) {
      const isEdge = Math.abs(Math.abs(v) - lim) < 1.0;
      const col = isEdge ? edgeCol : gridCol;
      this.dq.addLine([v, 0, -lim], [v, 0, lim], col, isEdge ? 4.0 : 1.5);
      this.dq.addLine([-lim, 0, v], [lim, 0, v], col, isEdge ? 4.0 : 1.5);
    }

    const ringCol = this.domainTimer > 0.0 ? config.CRIMSON : (this.awakenedMode ? config.GOLD : lvlEdge);
    this.dq.addFloorRing([0, 1, 0], 210, ringCol, 32, 3.5);
    this.dq.addFloorRing([0, 1, 0], 110, gridCol, 24, 2.0);
    for (const sc of this.floorScars) {
      const sa = Math.round(155 * Math.max(0.05, sc.life / sc.maxLife));
      const fxS = Math.sin(sc.yaw) * sc.radius, fzS = Math.cos(sc.yaw) * sc.radius;
      const rxS = Math.cos(sc.yaw) * sc.radius * 0.55, rzS = -Math.sin(sc.yaw) * sc.radius * 0.55;
      this.dq.addAlphaLine([sc.x - fxS, 1.2, sc.z - fzS], [sc.x + fxS, 1.2, sc.z + fzS], sc.color, 4.0, sa);
      this.dq.addAlphaLine([sc.x - rxS, 1.2, sc.z - rzS], [sc.x + rxS, 1.2, sc.z + rzS], sc.color, 3.0, sa);
      this.dq.addFloorRing([sc.x, 1.2, sc.z], sc.radius * 0.65, sc.color, 16, 2.0);
    }

    const corners = [[-lim, -lim], [lim, -lim], [lim, lim], [-lim, lim]];
    const ropeCol = this.domainTimer > 0.0 ? config.CRIMSON : config.CYAN_DIM;
    for (const ry of [62, 118, 174]) {
      for (let idx = 0; idx < 4; idx++) {
        const c1 = corners[idx], c2 = corners[(idx + 1) % 4];
        this.dq.addAlphaLine([c1[0], ry, c1[1]], [c2[0], ry, c2[1]], ropeCol, 2.5, 145);
      }
    }
    for (const [cxP, czP] of corners) {
      this.dq.addBox([cxP, 115, czP], [22, 230, 22], [16, 22, 34], config.CYAN_DIM);
      this.dq.addGlowLine([cxP, 230, czP], [cxP, 480, czP], this.domainTimer > 0.0 ? config.CRIMSON : config.CYAN, 10.0, 70);
    }

    let toriiYOff = 0.0;
    if (this.domainTimer > 0.0) toriiYOff = -290.0 * (1.0 - Math.min(1.0, (config.DOMAIN_DURATION - this.domainTimer) / 0.70));
    const gd = lim + 115.0;
    for (const [gx, gz, alongX] of [[0, gd, true], [0, -gd, true], [gd, 0, false], [-gd, 0, false]]) {
      const sp = 110.0;
      const topY = 270 + toriiYOff, beamY = 280 + toriiYOff, botY = Math.max(0, toriiYOff), subY = 225 + toriiYOff;
      if (topY > 5.0) {
        const pL = alongX ? [gx - sp, botY, gz] : [gx, botY, gz - sp];
        const pR = alongX ? [gx + sp, botY, gz] : [gx, botY, gz + sp];
        const tL = alongX ? [gx - sp, topY, gz] : [gx, topY, gz - sp];
        const tR = alongX ? [gx + sp, topY, gz] : [gx, topY, gz + sp];
        const bL = alongX ? [gx - sp * 1.24, beamY, gz] : [gx, beamY, gz - sp * 1.24];
        const bR = alongX ? [gx + sp * 1.24, beamY, gz] : [gx, beamY, gz + sp * 1.24];
        const sL = alongX ? [gx - sp * 1.08, subY, gz] : [gx, subY, gz - sp * 1.08];
        const sR = alongX ? [gx + sp * 1.08, subY, gz] : [gx, subY, gz + sp * 1.08];
        this.dq.addLine(pL, tL, config.CRIMSON_DARK, 10.0);
        this.dq.addLine(pR, tR, config.CRIMSON_DARK, 10.0);
        this.dq.addLine(bL, bR, config.CRIMSON, 12.0);
        this.dq.addLine(sL, sR, config.GOLD, 5.0);
        if (this.domainTimer > 0.0) this.dq.addGlowLine(bL, bR, config.CRIMSON, 24.0, 110);
      }
    }

    if (this.domainDomeTimer > 0.0) {
      const domeProg = 1.0 - this.domainDomeTimer / 0.80;
      this.dq.addGeodesicDome([this.px, 0, this.pz], 55.0 + 360.0 * domeProg, [50, 230, 255], 75);
    }

    const monoliths = [[-lim - 150, -lim - 150], [lim + 150, -lim - 150], [lim + 150, lim + 150], [-lim - 150, lim + 150]];
    monoliths.forEach(([mx, mz], idx) => {
      const bobY = 185 + Math.sin(this.elapsed * 1.6 + idx * 1.5) * 18;
      this.dq.addBox([mx, bobY, mz], [38, 140, 38], [14, 18, 30], this.domainTimer > 0 ? config.VIOLET : config.CYAN_DIM);
    });

    for (const em of this.embers) {
      const ex = em.x + Math.sin(this.elapsed * 1.5 + em.phase) * 18.0;
      this.dq.addAlphaSphere([ex, em.y, em.z], 3.2, em.color, 115);
    }

    for (const bag of this.bags) {
      const anchor = [bag.x, 260, bag.z];
      const topPt = [bag.x + bag.swayX * 0.4, 210, bag.z + bag.swayZ * 0.4];
      const botPt = [bag.x + bag.swayX, 90, bag.z + bag.swayZ];
      this.dq.addLine(anchor, topPt, config.GRAY, 3.0);
      this.dq.addTaperedCapsule(topPt, botPt, 26, 28, bag.flashTimer > 0 ? config.GOLD : [28, 34, 48], config.CYAN, 2);
      this.dq.addText([bag.x + bag.swayX, 232, bag.z + bag.swayZ], `HITS: ${bag.hits}`, "bold 13px Consolas", config.CYAN);
    }

    this._queuePlayer(snapshot);
    if (this.sandboxMode !== "TARGET RANGE") this._queueBoss();

    for (const proj of this.projectiles) {
      if (proj.isPurple) {
        const pPos = [proj.x, proj.y, proj.z];
        const fxP = Math.sin(proj.yaw), fzP = Math.cos(proj.yaw);
        this.dq.addGlowLine([proj.x - fxP * 180, proj.y, proj.z - fzP * 180], pPos, [160, 32, 240], 46, 130);
        this.dq.addGlowSphere(pPos, proj.radius * 1.15, [160, 32, 240], 150);
        this.dq.addSphere(pPos, proj.radius * 0.65, [15, 5, 25], [160, 32, 240], 3);
      } else {
        this.dq.addCrescentSlash([proj.x, proj.y, proj.z], proj.yaw, proj.radius * 1.35, 0.35, [230, 255, 255], proj.color);
      }
    }

    for (const [pos, col, life, maxL] of this.crossFlares) {
      this.dq.addCrossSlashFlare(pos, col, 68.0, Math.max(0.1, life / maxL));
    }
    for (const sw of this.shockwaves) {
      const rCur = Math.max(10, sw.maxRadius * (1.0 - sw.life / sw.maxLife));
      const a = Math.round(110 * (sw.life / sw.maxLife));
      for (let i = 0; i < 24; i++) {
        const a1 = (i * Math.PI * 2) / 24, a2 = ((i + 1) * Math.PI * 2) / 24;
        this.dq.addGlowLine([sw.x + Math.cos(a1) * rCur, sw.y, sw.z + Math.sin(a1) * rCur], [sw.x + Math.cos(a2) * rCur, sw.y, sw.z + Math.sin(a2) * rCur], sw.color, 10, a);
      }
    }
    for (const ib of this.impactBursts) {
      const coreC = ib.rays === 45 ? [255, 230, 234] : [255, 255, 255];
      this.dq.addImpactBeams([ib.x, ib.y, ib.z], ib.color, ib.rays, ib.radius, Math.max(0.05, ib.life / ib.maxLife), ib.seed, coreC);
    }
    for (const ft of this.floatingTexts) {
      this.dq.addText([ft.x, ft.y, ft.z], ft.text, "bold 20px Consolas", ft.color);
    }

    if (this.domainTimer > 0.0) this.dq.addSpeedLines([this.px, 125 + this.py, this.pz], config.CRIMSON, 24, Math.floor(this.elapsed * 20));
    else if (snapshot.purpleHoldProgress > 0.08) this.dq.addSpeedLines([this.px, 130 + this.py, this.pz], config.VIOLET, 20, Math.floor(this.elapsed * 24));
    if (this.invertFlashTimer > 0.0 && this.lightningCenter) {
      this.dq.addLightningArcs(this.lightningCenter, this.lightningColor, 7, 320, Math.floor(this.elapsed * 1000), this.lightningCore);
    }

    this.dq.flush(this.ctx);
    this.particleSys.render(this.ctx, this.camera);
    if (this.onTitleScreen) {
      this._drawTitleScreen(snapshot);
      return;
    }
    this._drawHud(snapshot);
    if (this.calibrating) this._drawCalibrationOverlay(snapshot);
    if (this.matchOver !== null) this._drawMatchOverOverlay();
  }

  _queuePlayer(snapshot) {
    let joints = {};
    let isGuarding = false;
    if (!this.keyboardMode && snapshot.poseDetected) {
      const lms = snapshot.landmarks;
      let ax = 0.5, ay = 0.65, baseY = 85.0;
      if (this.seatMode && lms.left_shoulder && lms.right_shoulder) {
        ax = 0.5 * (lms.left_shoulder[0] + lms.right_shoulder[0]);
        ay = 0.5 * (lms.left_shoulder[1] + lms.right_shoulder[1]);
        baseY = 152.0;
      } else if (lms.left_hip && lms.right_hip) {
        ax = 0.5 * (lms.left_hip[0] + lms.right_hip[0]);
        ay = 0.5 * (lms.left_hip[1] + lms.right_hip[1]);
      }
      const personScale = Math.max(160, Math.min(340, 44.0 / Math.max(0.10, snapshot.baselineShoulderWidth || 0.22)));
      const leanVisual = snapshot.leanX * 26.0;
      for (const [k, [nx, ny]] of Object.entries(lms)) {
        const upperLean = k.includes("hip") || k.includes("knee") || k.includes("foot") ? 0.0 : leanVisual;
        joints[k] = this._localToWorld(this.px, this.py, this.pz, this.pYaw, (nx - ax) * personScale + upperLean, baseY - (ny - ay) * personScale, k.includes("wrist") ? 14 : 0);
      }
      if (this.seatMode) {
        joints.left_hip = this._localToWorld(this.px, this.py, this.pz, this.pYaw, -18, 88, 0);
        joints.right_hip = this._localToWorld(this.px, this.py, this.pz, this.pYaw, 18, 88, 0);
      }
      isGuarding = snapshot.isGuarding;
    } else {
      const crouch = this.kbCrouching ? -42 : 0;
      const shY = 156 + crouch;
      const ext = (this.kbActiveMove && this.kbMoveDuration > 0) ? Math.sin(Math.PI * (1.0 - this.kbMoveTimer / this.kbMoveDuration)) : 0.0;
      const mv = this.kbActiveMove;
      let lEl = [-26, shY - 24, 10], lWr = [-14, shY - 4, 28];
      let rEl = [26, shY - 24, 10], rWr = [14, shY - 4, 28];
      let leanFwd = 0;
      if (mv === "L") { leanFwd = 10 * ext; lEl = [-18, shY - 10, 28 * ext + 10]; lWr = [-8 + 8 * ext, shY + 2, 30 + 86 * ext]; }
      else if (mv === "R") { leanFwd = 12 * ext; rEl = [18, shY - 10, 30 * ext + 10]; rWr = [8 - 8 * ext, shY + 2, 30 + 92 * ext]; }
      else if (mv === "H_L") { leanFwd = 14 * ext; lEl = [-44 + 26 * ext, shY - 4, 12 + 46 * ext]; lWr = [-42 + 54 * ext, shY + 6, 18 + 76 * ext]; }
      else if (mv === "H_R") { leanFwd = 14 * ext; rEl = [44 - 26 * ext, shY - 4, 12 + 46 * ext]; rWr = [42 - 54 * ext, shY + 6, 18 + 76 * ext]; }
      else if (mv === "U") { leanFwd = 12 * ext; rEl = [22 - 8 * ext, shY - 28 + 22 * ext, 18 + 34 * ext]; rWr = [10 - 6 * ext, shY - 22 + 64 * ext, 26 + 56 * ext]; }
      else if (mv === "BF") { leanFwd = 22 * ext; rEl = [14, shY - 6, 44 * ext + 12]; rWr = [4, shY + 6, 36 + 114 * ext]; }
      if (this.kbGuarding) { lWr = [-10, shY + 24, 26]; rWr = [10, shY + 24, 26]; }
      const pts = {
        nose: [0, shY + 28, 6 + leanFwd], left_shoulder: [-22, shY, leanFwd * 0.7], right_shoulder: [22, shY, leanFwd * 0.7],
        left_elbow: lEl, right_elbow: rEl, left_wrist: lWr, right_wrist: rWr,
        left_hip: [-16, 88 + crouch, 0], right_hip: [16, 88 + crouch, 0],
      };
      for (const [k, v] of Object.entries(pts)) joints[k] = this._localToWorld(this.px, this.py, this.pz, this.pYaw, v[0], v[1], v[2]);
      isGuarding = this.kbGuarding;
    }

    const chargingPurple = snapshot.purpleHoldProgress > 0.04;
    const chargingDomain = snapshot.domainHoldProgress > 0.04;
    if (chargingDomain && joints.left_shoulder && joints.right_shoulder) {
      const lSh = joints.left_shoulder, rSh = joints.right_shoulder;
      const cc = [0.5 * (lSh[0] + rSh[0]), 0.5 * (lSh[1] + rSh[1]) - 8, 0.5 * (lSh[2] + rSh[2])];
      const fx = Math.sin(this.pYaw), fz = Math.cos(this.pYaw), rx = Math.cos(this.pYaw), rz = -Math.sin(this.pYaw);
      joints.left_wrist = [cc[0] + fx * 16 - rx * 14, cc[1] + 42, cc[2] + fz * 16 - rz * 14];
      joints.right_wrist = [cc[0] + fx * 16 + rx * 14, cc[1] + 42, cc[2] + fz * 16 + rz * 14];
    }

    for (const [side, sx] of [["left", -18], ["right", 18]]) {
      const hip = joints[`${side}_hip`] || this._localToWorld(this.px, this.py, this.pz, this.pYaw, sx, 88, 0);
      if (!joints[`${side}_knee`]) joints[`${side}_knee`] = [hip[0], Math.max(42, hip[1] * 0.52), hip[2] + Math.cos(this.pYaw) * 6];
      if (!joints[`${side}_foot`]) joints[`${side}_foot`] = [hip[0], Math.max(4, this.py), hip[2] - Math.cos(this.pYaw) * 4];
    }

    let colIn = this.awakenedMode ? config.GOLD_BRIGHT : config.CYAN;
    const fill = this.awakenedMode ? [28, 22, 46] : [18, 28, 42];
    if (this.dashInvulnTimer > 0.0) colIn = config.WHITE;

    this.dq.addFloorRing([this.px, 1.5, this.pz], 44, [0, 229, 255], 24, 2.8);
    this.dq.addFloorRing([this.px, 1.5, this.pz], 26, [0, 229, 255], 20, 1.8);
    if (this.awakenedMode) {
      this.dq.addFloorRing([this.px, 3, this.pz], 58, config.GOLD, 24, 3.0);
      for (let oi = 0; oi < 3; oi++) {
        const oa = this.elapsed * 3.4 + (oi * Math.PI * 2) / 3;
        const orbPt = [this.px + Math.cos(oa) * 46, this.py + 125 + Math.sin(oa * 2) * 14, this.pz + Math.sin(oa) * 46];
        this.dq.addGlowSphere(orbPt, 10, config.GOLD_BRIGHT, 110);
        this.dq.addSphere(orbPt, 5, config.WHITE, config.GOLD, 1);
      }
    }

    const pairs = [
      ["left_shoulder", "right_shoulder"], ["left_shoulder", "left_elbow"], ["left_elbow", "left_wrist"],
      ["right_shoulder", "right_elbow"], ["right_elbow", "right_wrist"],
      ["left_shoulder", "left_hip"], ["right_shoulder", "right_hip"], ["left_hip", "right_hip"],
      ["left_hip", "left_knee"], ["left_knee", "left_foot"], ["right_hip", "right_knee"], ["right_knee", "right_foot"],
    ];
    for (const [a, b] of pairs) {
      if (joints[a] && joints[b]) {
        const leg = a.includes("hip") && b.includes("knee") || a.includes("knee");
        this.dq.addTaperedCapsule(joints[a], joints[b], leg ? 11 : 9, leg ? 8 : 7, fill, colIn, 2);
      }
    }
    for (const kk of ["left_knee", "right_knee", "left_foot", "right_foot"]) {
      if (joints[kk]) this.dq.addSphere(joints[kk], kk.includes("knee") ? 7 : 6, fill, colIn, 2);
    }

    if (joints.left_shoulder && joints.right_shoulder && joints.left_hip && joints.right_hip) {
      const ls = joints.left_shoulder, rs = joints.right_shoulder, lh = joints.left_hip, rh = joints.right_hip;
      this.dq.addPolygon([ls, rs, rh, lh], [14, 22, 36], colIn, 2);
      const core = [0.5 * (ls[0] + rs[0]), 0.65 * ls[1] + 0.35 * lh[1], 0.5 * (ls[2] + rs[2])];
      this.dq.addGlowSphere(core, 14, colIn, 130);
      this.dq.addSphere(core, 6.5, config.WHITE, colIn, 2);
      this.dq.addSphere(ls, 11.5, fill, colIn, 2);
      this.dq.addSphere(rs, 11.5, fill, colIn, 2);
    }

    if (joints.nose) {
      const hd = joints.nose;
      this.dq.addSphere(hd, 16, fill, colIn, 2);
      this.dq.addLine([hd[0] - 9, hd[1] + 2, hd[2] + 8], [hd[0] + 9, hd[1] + 2, hd[2] + 8], colIn, 4.5);
    }

    if (this.awakenedMode || chargingPurple || chargingDomain) {
      const auraCol = [200, 50, 255];
      for (const [a, b] of [["left_shoulder", "left_elbow"], ["left_elbow", "left_wrist"], ["right_shoulder", "right_elbow"], ["right_elbow", "right_wrist"], ["left_shoulder", "left_hip"], ["right_shoulder", "right_hip"]]) {
        if (joints[a] && joints[b]) this.dq.addGlowLine(joints[a], joints[b], auraCol, 18, 52);
      }
      for (const wk of ["left_wrist", "right_wrist"]) {
        if (joints[wk]) {
          this.dq.addGlowSphere(joints[wk], 16, auraCol, 125);
          this.dq.addSphere(joints[wk], 7, [245, 225, 255], auraCol, 2);
          if (chargingPurple || chargingDomain) {
            this.dq.addTendrilArc(joints[wk], [this.bx, 145, this.bz], auraCol, Math.floor(this.elapsed * 25) + (wk === "left_wrist" ? 1 : 7));
          }
        }
      }
    }

    if ((chargingPurple || chargingDomain) && joints.left_wrist && joints.right_wrist) {
      const lw = joints.left_wrist, rw = joints.right_wrist;
      const mc = chargingPurple
        ? (lw[1] >= rw[1] ? [lw[0], lw[1] + 18, lw[2]] : [rw[0], rw[1] + 18, rw[2]])
        : [0.5 * (lw[0] + rw[0]), 0.5 * (lw[1] + rw[1]), 0.5 * (lw[2] + rw[2])];
      if (chargingPurple) {
        const prog = Math.min(1.0, snapshot.purpleHoldProgress);
        const orbitR = Math.max(4.0, 46.0 * (1.0 - prog));
        const ang = this.elapsed * 9.0;
        const bPt = [mc[0] + Math.cos(ang) * orbitR, mc[1] + Math.sin(ang) * orbitR * 0.6, mc[2] + Math.sin(ang) * orbitR * 0.4];
        const rPt = [mc[0] - Math.cos(ang) * orbitR, mc[1] - Math.sin(ang) * orbitR * 0.6, mc[2] - Math.sin(ang) * orbitR * 0.4];
        this.dq.addGlowSphere(bPt, 18, [20, 130, 255], 170);
        this.dq.addSphere(bPt, 8, [230, 255, 255], [20, 130, 255], 2);
        this.dq.addGlowSphere(rPt, 18, [255, 30, 60], 170);
        this.dq.addSphere(rPt, 8, [255, 220, 225], [255, 30, 60], 2);
        if (prog > 0.55) {
          this.dq.addGlowSphere(mc, 22 * prog * 1.45, [160, 32, 240], 175);
          this.dq.addSphere(mc, 22 * prog * 0.75, [15, 5, 25], [160, 32, 240], 3);
        }
        this.dq.addFloorRing([this.px, 2, this.pz], 70 + 30 * prog, [160, 32, 240], 28, 3.5);
      } else {
        const prog = Math.min(1.0, snapshot.domainHoldProgress);
        this.dq.addGlowSphere(mc, 22, config.CRIMSON, 160);
        this.dq.addFloorRing([this.px, 2, this.pz], 85 * prog + 35, config.CRIMSON, 28, 4.0);
      }
    }

    const isStriking = !!(this.kbActiveMove || this.webcamPunchAnim);
    for (const wk of ["left_wrist", "right_wrist"]) {
      if (joints[wk]) {
        this.dq.addSphere(joints[wk], 10, colIn, config.WHITE, 2);
        if (isStriking) {
          this.wristTrails[wk].push(joints[wk]);
          if (this.wristTrails[wk].length > 5) this.wristTrails[wk].shift();
          const ptsT = this.wristTrails[wk];
          this.particleSys.spawnCursedFlame(joints[wk][0], joints[wk][1], joints[wk][2]);
          for (let idx = 1; idx < ptsT.length; idx++) {
            const frac = idx / Math.max(1, ptsT.length - 1);
            const p0 = [ptsT[idx - 1][0], ptsT[idx - 1][1] + (ptsT.length - idx) * 3.5, ptsT[idx - 1][2]];
            const p1 = [ptsT[idx][0], ptsT[idx][1] + (ptsT.length - idx - 1) * 2.5, ptsT[idx][2]];
            this.dq.addGlowLine(p0, p1, [15, 80, 255], 5.5 * frac + 1.5, Math.round(48 * frac));
            this.dq.addGlowLine(p0, p1, [0, 240, 255], 3.2 * frac + 1.0, Math.round(75 * frac));
            this.dq.addAlphaLine(p0, p1, [230, 255, 255], 1.4 * frac + 0.6, Math.round(115 * frac));
          }
        } else {
          this.wristTrails[wk].length = 0;
        }
      }
    }
    if (isGuarding) {
      const sp = this._localToWorld(this.px, this.py + 135, this.pz, this.pYaw, 0, 0, 40);
      this.dq.addSphere(sp, 32, [0, 110, 150], config.WHITE, 2);
      this.dq.addText([sp[0], sp[1] + 44, sp[2]], "GUARD (100%)", "bold 13px Consolas", config.CYAN);
    }
  }

  _queueBoss() {
    if (this.calibrating) {
      this.dq.addFloorRing([this.bx, 1.5, this.bz], 44, config.CYAN_DIM, 20, 2.5);
      this.dq.addTaperedCapsule([this.bx, 0, this.bz], [this.bx, 185, this.bz], 24, 16, [24, 38, 56], config.CYAN, 2);
      this.dq.addSphere([this.bx, 202, this.bz], 18, [24, 38, 56], config.CYAN, 2);
      this.dq.addText([this.bx, 238, this.bz], "TRAINING DUMMY", "bold 13px Consolas", config.CYAN);
      return;
    }

    const bob = Math.sin(this.elapsed * 3.2) * 4.5;
    const bpt = (lx, ly, lz) => this._localToWorld(this.bx, this.by, this.bz, this.bYaw, lx, ly + bob, lz + this._bossRecoil);
    const ivory = this.bossState === "STAGGER" ? [255, 225, 225] : [235, 232, 224];
    const contour = this.bossState === "STAGGER" ? [160, 45, 55] : [65, 58, 72];

    this.dq.addFloorRing([this.bx, 1.5, this.bz], 64, [255, 42, 75], 28, 3.0);
    this.dq.addFloorRing([this.bx, 1.5, this.bz], 38, [255, 42, 75], 22, 2.0);
    if (this.bossEnraged) {
      this.dq.addFloorRing([this.bx, 2, this.bz], 82 + Math.sin(this.elapsed * 6) * 6, config.GOLD_BRIGHT, 28, 3.0);
      this.dq.addGlowLine(bpt(0, 100, 0), bpt(0, 225, 0), [255, 90, 40], 36, 65);
    }

    if (this.bossState === "OVERHEAD_TELEGRAPH") {
      this.dq.addFloorRing([this.px, 2.5, this.pz], 115, config.CRIMSON, 32, 5.5);
      this.dq.addFloorRing([this.px, 2.5, this.pz], 68, config.GOLD_BRIGHT, 24, 3.5);
      this.dq.addText([this.px, 12, this.pz], "DANGER ZONE: DUCK!", "bold 16px Consolas", config.CRIMSON);
    } else if (this.bossState === "WINDUP" && this.bossAttackType === "WORLD_SLASH") {
      this.dq.addFloorRing([this.px, 2.5, this.pz], 130, config.CRIMSON, 32, 5.0);
      this.dq.addText([this.px, 12, this.pz], "WORLD SLASH: DODGE!", "bold 16px Consolas", config.CRIMSON);
    }

    for (const sx of [-22, 22]) {
      const hip = bpt(sx, 98, 0), knee = bpt(sx * 1.15, 50, 10);
      const foot = [this.bx + sx * Math.cos(this.bYaw), Math.max(4, this.by), this.bz - sx * Math.sin(this.bYaw)];
      this.dq.addTaperedCapsule(hip, knee, 16, 12, ivory, contour, 2);
      this.dq.addTaperedCapsule(knee, foot, 12, 9, ivory, contour, 2);
      this.dq.addSphere(knee, 11, ivory, contour, 2);
      this.dq.addSphere(foot, 9, ivory, contour, 2);
    }

    this.dq.addPolygon([bpt(-54, 198, 4), bpt(54, 198, 4), bpt(26, 98, 2), bpt(-26, 98, 2)], ivory, contour, 2);
    this.dq.addLine(bpt(-44, 178, 8), bpt(0, 168, 10), contour, 2.5);
    this.dq.addLine(bpt(44, 178, 8), bpt(0, 168, 10), contour, 2.5);
    this.dq.addLine(bpt(0, 186, 9), bpt(0, 108, 6), contour, 2.5);
    for (const ay of [152, 134, 116]) this.dq.addLine(bpt(-18, ay, 8), bpt(18, ay, 8), contour, 2.0);
    for (const [syC, szC] of [[204, -14], [186, -20], [168, -24], [148, -22]]) {
      this.dq.addPolygon([bpt(-5, syC + 8, -6), bpt(5, syC + 8, -6), bpt(0, syC - 6, szC)], ivory, contour, 2);
    }

    this.dq.addSphere(bpt(0, 222, 4), 21, ivory, contour, 2);
    this.dq.addPolygon([bpt(-14, 228, 8), bpt(-72, 264, -10), bpt(-38, 236, -4)], ivory, contour, 2);
    this.dq.addPolygon([bpt(14, 228, 8), bpt(72, 264, -10), bpt(38, 236, -4)], ivory, contour, 2);
    this.dq.addPolygon([bpt(-16, 216, 6), bpt(-62, 228, -14), bpt(-32, 210, -6)], ivory, contour, 2);
    this.dq.addPolygon([bpt(16, 216, 6), bpt(62, 228, -14), bpt(32, 210, -6)], ivory, contour, 2);

    const lSh = bpt(-54, 190, 0), rSh = bpt(54, 190, 0);
    this.dq.addSphere(lSh, 16, ivory, contour, 2);
    this.dq.addSphere(rSh, 16, ivory, contour, 2);
    const lEl = bpt(...this._bossLEl), lWr = bpt(...this._bossLWr);
    const rEl = bpt(...this._bossREl), rWr = bpt(...this._bossRWr);
    this.dq.addTaperedCapsule(lSh, lEl, 13, 9.5, ivory, contour, 2);
    this.dq.addTaperedCapsule(lEl, lWr, 9.5, 7.5, ivory, contour, 2);
    this.dq.addTaperedCapsule(rSh, rEl, 13, 10, ivory, contour, 2);
    this.dq.addTaperedCapsule(rEl, rWr, 10, 8, ivory, contour, 2);

    const dx = rWr[0] - rEl[0], dy = rWr[1] - rEl[1], dz = rWr[2] - rEl[2];
    const dl = Math.hypot(dx, dy, dz) || 1.0;
    const ux = dx / dl, uy = dy / dl, uz = dz / dl;
    const tip = [rWr[0] + ux * 98, rWr[1] + uy * 98, rWr[2] + uz * 98];
    const midB = [rWr[0] + ux * 42, rWr[1] + uy * 42, rWr[2] + uz * 42];
    const px = -uz * 8.5, pz = ux * 8.5;
    this.dq.addPolygon([
      [rWr[0] + px, rWr[1], rWr[2] + pz],
      [midB[0] + px * 1.3, midB[1] + 5, midB[2] + pz * 1.3],
      tip,
      [midB[0] - px * 1.3, midB[1] - 5, midB[2] - pz * 1.3],
      [rWr[0] - px, rWr[1], rWr[2] - pz],
    ], [250, 248, 232], config.GOLD_BRIGHT, 2);
    this.dq.addGlowLine(rWr, tip, config.GOLD_BRIGHT, 16, 135);
    if ((this.bossState === "STRIKE" || this.bossState === "PARRY_COUNTER") && (this.bossAttackType === "GOLD" || this.bossAttackType === "WORLD_SLASH" || this.bossStrikeArm === "RIGHT")) {
      this.dq.addCrescentSlash(rWr, this.bYaw, 115, 0.4, [255, 255, 255], [255, 215, 0]);
    }

    if (this.bossState === "WINDUP") {
      const armPt = this.bossStrikeArm === "LEFT" ? lWr : rWr;
      if (this.bossAttackType === "GOLD") {
        this.dq.addGlowSphere(armPt, 32, config.GOLD_BRIGHT, 175);
        this.dq.addText([armPt[0], armPt[1] + 34, armPt[2]], "GOLD BLADE: DODGE/PARRY", "bold 13px Consolas", config.GOLD_BRIGHT);
      } else if (this.bossAttackType === "BLUE") {
        this.dq.addGlowSphere(armPt, 32, config.CYAN, 175);
        this.dq.addText([armPt[0], armPt[1] + 34, armPt[2]], "BLUE SPARK: PARRY!", "bold 13px Consolas", config.CYAN);
      } else if (this.bossAttackType === "WORLD_SLASH") {
        this.dq.addGlowSphere(armPt, 38, config.CRIMSON, 190);
        this.dq.addText([armPt[0], armPt[1] + 38, armPt[2]], "WORLD SLASH!", "bold 13px Consolas", config.CRIMSON);
      }
    } else if (this.bossState === "OVERHEAD_TELEGRAPH") {
      this.dq.addGlowSphere(bpt(0, 278, 20), 40, config.CRIMSON, 180);
      this.dq.addText(bpt(0, 315, 20), "OVERHEAD SLAM: DUCK!", "bold 16px Consolas", config.CRIMSON);
    }

    if (this.adapter.predictedMove && (this.bossState === "IDLE" || this.bossState === "PARRY_COUNTER")) {
      const sp = bpt(-24, 160, 56);
      this.dq.addAlphaSphere(sp, 22, config.GOLD_BRIGHT, 110, 210);
      this.dq.addText([sp[0], sp[1] + 30, sp[2]], `PARRY: ${this.adapter.predictedMove}`, "bold 13px Consolas", config.GOLD_BRIGHT);
    }

    const wc = bpt(0, 255, -34);
    const br = ((this.wheelAngleDeg + this.wheelIdleDeg) * Math.PI) / 180.0;
    const wAlpha = this.wheelFlashTimer > 0 ? 205 : 135;
    if (this.wheelFlashTimer > 0) this.dq.addGlowSphere(wc, 28, config.GOLD_BRIGHT, 105);
    else this.dq.addGlowSphere(wc, 18, config.GOLD, 32);

    const rims = [];
    for (let i = 0; i < 8; i++) {
      const a = br + (i * Math.PI * 2) / 8;
      rims.push(this._localToWorld(wc[0], wc[1], wc[2], this.bYaw, Math.cos(a) * 48, Math.sin(a) * 48, 0));
    }
    for (let i = 0; i < 8; i++) {
      this.dq.addAlphaLine(wc, rims[i], config.GOLD, 4.5, wAlpha);
      this.dq.addAlphaLine(rims[i], rims[(i + 1) % 8], config.GOLD, 5.0, wAlpha);
      this.dq.addAlphaSphere(rims[i], 6.0, config.GOLD, wAlpha + 15);
    }
  }

  _drawBar(x, y, w, h, val, maxV, col, lbl) {
    const ctx = this.ctx;
    const ratio = Math.max(0, Math.min(1, val / Math.max(1, maxV)));
    ctx.fillStyle = "#191c26";
    ctx.fillRect(x, y, w, h);
    ctx.fillStyle = col;
    ctx.fillRect(x, y, w * ratio, h);
    ctx.strokeStyle = config.WHITE;
    ctx.lineWidth = 1.5;
    ctx.strokeRect(x, y, w, h);
    ctx.font = "bold 12px Consolas";
    ctx.fillStyle = config.WHITE;
    ctx.fillText(`${lbl}  ${Math.ceil(val)}/${Math.round(maxV)}`, x + 8, y + h - 4);
  }

  _drawHud(snapshot) {
    const ctx = this.ctx;
    if (this.damageFlashTimer > 0.0) {
      const da = 0.48 * Math.min(1, this.damageFlashTimer / 0.25);
      ctx.strokeStyle = `rgba(220, 20, 40, ${da})`;
      ctx.lineWidth = 18;
      ctx.strokeRect(0, 0, config.WIDTH, config.HEIGHT);
    }

    // 2D Shrinking Windup Ring & Peripheral Screen-Edge Danger Arc (visible even through combo VFX)
    if (!this.calibrating && (this.bossState === "WINDUP" || this.bossState === "OVERHEAD_TELEGRAPH")) {
      const total = Math.max(0.1, this.bossWindupTotal);
      const frac = Math.max(0.0, Math.min(1.0, this.bossStateTimer / total));
      const isOverhead = this.bossState === "OVERHEAD_TELEGRAPH";
      const isWorld = this.bossAttackType === "WORLD_SLASH";
      const isGold = this.bossAttackType === "GOLD";
      const urgent = this.bossStateTimer <= 0.18;
      const ringCol = urgent ? config.WHITE : (isOverhead || isWorld ? config.CRIMSON : (isGold ? config.GOLD_BRIGHT : config.CYAN));

      const proj = this.camera.project([this.bx, 165, this.bz]);
      if (proj) {
        const [sx, sy] = proj;
        const r = 22 + 70 * frac;
        ctx.save();
        ctx.strokeStyle = ringCol;
        ctx.lineWidth = urgent ? 4.5 : 3.0;
        ctx.beginPath();
        ctx.arc(sx, sy, r, 0, Math.PI * 2);
        ctx.stroke();
        ctx.beginPath();
        ctx.arc(sx, sy, 22, 0, Math.PI * 2);
        ctx.globalAlpha = 0.35;
        ctx.stroke();
        ctx.restore();
      }

      ctx.save();
      ctx.strokeStyle = ringCol;
      ctx.lineWidth = urgent ? 10 : 6;
      ctx.globalAlpha = 0.30 + 0.45 * (1.0 - frac);
      if (isOverhead) {
        ctx.beginPath();
        ctx.moveTo(140, 10);
        ctx.lineTo(config.WIDTH - 140, 10);
        ctx.stroke();
      } else if (this.bossStrikeArm === "LEFT") {
        ctx.beginPath();
        ctx.moveTo(10, 120);
        ctx.lineTo(10, config.HEIGHT - 120);
        ctx.stroke();
      } else {
        ctx.beginPath();
        ctx.moveTo(config.WIDTH - 10, 120);
        ctx.lineTo(config.WIDTH - 10, config.HEIGHT - 120);
        ctx.stroke();
      }
      ctx.globalAlpha = 1.0;
      ctx.textAlign = "center";
      ctx.font = "bold 16px Consolas";
      ctx.fillStyle = ringCol;
      const cue = isOverhead ? "OVERHEAD SLAM — DUCK NOW! [C]"
        : (isWorld ? "WORLD SLASH — SLIP / DASH!"
          : (this.bossHyperArmor ? "HYPER ARMOR! DODGE / PARRY!" : (isGold ? "GOLD BLADE — SLIP / PARRY! [F]" : "INCOMING STRIKE — PARRY [F] / SLIP!")));
      ctx.fillText(cue, config.WIDTH / 2, 134);
      ctx.restore();
    }

    this._drawBar(36, 24, 420, 24, this.playerHp, config.PLAYER_MAX_HP, config.CYAN, `SHADOWBOXER | HITS: ${this.totalHits}`);
    const enCol = this.playerEnergy >= config.MAX_ENERGY ? config.GOLD_BRIGHT : config.VIOLET;
    const enLbl = this.playerEnergy >= config.MAX_ENERGY ? "OVERDRIVE READY! (PURPLE / DOMAIN)" : "CURSED ENERGY";
    this._drawBar(36, 52, 340, 16, this.playerEnergy, config.MAX_ENERGY, enCol, enLbl);
    this._drawBar(36, 72, 260, 12, this.playerStamina, config.STAMINA_MAX, this.playerStamina >= 25 ? "#32dc96" : config.ORANGE, "STAMINA");

    const camName = CAM_PRESETS[this.camPresetIdx][0];
    const modeLbl = this.sandboxMode === "ENDLESS SURVIVAL" ? `${this.sandboxMode} (WAVE ${this.endlessWave})` : this.sandboxMode;
    ctx.font = "bold 13px Consolas";
    ctx.textAlign = "center";
    ctx.fillStyle = config.CYAN;
    ctx.fillText(`${modeLbl} | ${this.keyboardMode ? "KB" : "WEBCAM"} | ${camName}`, config.WIDTH / 2, 32);

    this._drawBar(config.WIDTH - 456, 24, 420, 24, this.bossHp, this.levelCfg.boss_hp, config.CRIMSON, `MAHORAGA — ${this.levelCfg.name}`);

    const wx = config.WIDTH - 456, wy = 66;
    ctx.textAlign = "left";
    ctx.fillStyle = this.adapter.totalAdaptation ? config.CRIMSON : config.GOLD_BRIGHT;
    ctx.fillText(`WHEEL ${this.adapter.wheelSpins}/8${this.adapter.totalAdaptation ? " [TOTAL!]" : ""}`, wx, wy);

    let sx = wx + 175;
    for (const [key, short] of [["L", "L"], ["R", "R"], ["H_L", "HL"], ["H_R", "HR"], ["U", "UP"]]) {
      const res = this.adapter.moveResistance[key] || 0;
      const pct = Math.round(res * 100);
      const bCol = res >= 0.75 ? config.CRIMSON : (res >= 0.45 ? config.GOLD : config.CYAN_DIM);
      ctx.fillStyle = "#121622";
      ctx.fillRect(sx, wy - 14, 48, 20);
      ctx.strokeStyle = bCol;
      ctx.lineWidth = 1;
      ctx.strokeRect(sx, wy - 14, 48, 20);
      ctx.fillStyle = bCol;
      ctx.font = "bold 11px Consolas";
      ctx.fillText(`${short}:${pct}%`, sx + 3, wy);
      sx += 52;
    }

    let by = 96;
    ctx.textAlign = "center";
    if (this.sandboxMode === "TARGET RANGE") {
      const [dName, dSeq] = DRILLS[this.drillIdx];
      ctx.font = "bold 16px Consolas";
      ctx.fillStyle = config.CYAN;
      ctx.fillText(`DRILL: ${dName}  [${this.drillStep}/${dSeq.length}]  (DONE: ${this.drillsCompleted})`, config.WIDTH / 2, by);
      by += 32;
    }
    if (this.parryCounterTimer > 0.0) {
      ctx.font = "bold 16px Consolas";
      ctx.fillStyle = config.GOLD_BRIGHT;
      ctx.fillText("COUNTER WINDOW READY! (1.6x DMG)", config.WIDTH / 2, by);
      by += 32;
    }
    if (this.adaptBannerTimer > 0 && this.adaptBannerText) {
      ctx.font = "bold 18px Consolas";
      ctx.fillStyle = config.GOLD_BRIGHT;
      ctx.fillText(this.adaptBannerText, config.WIDTH / 2, by);
      by += 34;
    }
    if (this.activeComboTimer > 0 && this.activeComboBanner) {
      ctx.font = "bold 24px Consolas";
      ctx.fillStyle = this.activeComboColor;
      ctx.fillText(this.activeComboBanner, config.WIDTH / 2, by);
    }

    if (snapshot.miniCanvas) {
      const mw = snapshot.miniCanvas.width, mh = snapshot.miniCanvas.height;
      const mx = 28, my = config.HEIGHT - mh - 42;
      ctx.drawImage(snapshot.miniCanvas, mx, my);
      const slipping = Math.abs(this.playerLeanX) >= 0.35;
      const ducking = snapshot.isCrouching || this.kbCrouching;
      const bCol = (slipping || ducking) ? "#32eb82" : config.CYAN;
      ctx.strokeStyle = bCol;
      ctx.lineWidth = (slipping || ducking) ? 3 : 2;
      ctx.strokeRect(mx, my, mw, mh);
      if (slipping || ducking) {
        ctx.textAlign = "left";
        ctx.font = "bold 13px Consolas";
        ctx.fillStyle = "#32eb82";
        ctx.fillText(ducking ? "DUCK!" : (this.playerLeanX > 0 ? "SLIP R ->" : "<- SLIP L"), mx + 8, my + 18);
      }
    }

    if (this.showAiOverlay) {
      const px = 282, py = config.HEIGHT - 210;
      ctx.fillStyle = "rgba(10, 14, 24, 0.82)";
      ctx.fillRect(px, py, 400, 165);
      ctx.strokeStyle = config.GOLD;
      ctx.lineWidth = 1;
      ctx.strokeRect(px, py, 400, 165);
      ctx.textAlign = "left";
      ctx.font = "bold 12px Consolas";
      const pred = this.adapter.predictedMove || "NONE";
      const conf = Math.round(this.adapter.predictionConfidence * 100);
      ctx.fillStyle = config.GOLD_BRIGHT;
      ctx.fillText(`MAHORAGA AI BRAIN | N-GRAM: ${pred} (${conf}%)`, px + 12, py + 22);
      ctx.fillStyle = config.CYAN;
      ctx.fillText(`HAND BIAS: L=${this.adapter.leftHits} R=${this.adapter.rightHits} | FROZEN: ${this.adapter.wheelFrozenTimer.toFixed(1)}s`, px + 12, py + 44);
      ctx.fillStyle = config.WHITE;
      ctx.fillText(`CLEAVE RES: ${Math.round((this.adapter.techniqueResistance.CLEAVE || 0) * 100)}%  BF RES: ${Math.round((this.adapter.techniqueResistance.BLACK_FLASH || 0) * 100)}%`, px + 12, py + 66);
      ctx.fillStyle = config.GRAY;
      this.adapter.adaptationLog.slice(-4).forEach((e, idx) => {
        ctx.fillText(`> ${e[1]} (${e[2]}%)`, px + 12, py + 94 + idx * 18);
      });
    }

    // Visual Shortcut Pills
    const cleaveOk = this.hasEnergyPowers && this.playerEnergy >= config.CLEAVE_COST;
    const dashOk = this.hasEnergyPowers && this.playerEnergy >= config.DASH_COST;
    const bfOk = this.hasBlackFlash && this.playerEnergy >= config.BLACK_FLASH_COST;
    const bfLabel = !this.hasBlackFlash
      ? `[B] BLACK FLASH (${this.totalHits}/${config.UNLOCK_BLACK_FLASH_HITS} HITS)`
      : (bfOk ? "[B] BLACK FLASH (2-Hand / Click)" : "[B] BLACK FLASH (Need 40 EN)");
    const pills = [
      [this._btnSeatRect, `[Z] SEAT MODE: ${this.seatMode ? "ON" : "OFF"}`, this.seatMode ? "#32eb82" : config.CYAN_DIM],
      [this._btnCleaveRect, "[G] CLEAVE  (Slash / Click)", cleaveOk ? config.GOLD_BRIGHT : "#6e788a"],
      [this._btnDashRect, "[Shift] DASH (Lean / Click)", dashOk ? config.CYAN : "#6e788a"],
      [this._btnBfRect, bfLabel, bfOk ? config.VIOLET : (this.hasBlackFlash ? config.GOLD : "#6e788a")],
      [this._btnSoundRect, `[N] SOUND: ${this.sound.muted ? "MUTED" : "ON"}`, this.sound.muted ? config.CRIMSON : "#32eb82"],
      [this._btnGuideRect, `[?] MOVES & COMBOS`, this.showMoveGuide ? config.GOLD_BRIGHT : config.CYAN_DIM],
    ];
    ctx.textAlign = "left";
    ctx.font = "bold 12px Consolas";
    for (const [rect, txt, col] of pills) {
      ctx.fillStyle = "#0e121e";
      ctx.fillRect(rect.x, rect.y, rect.w, rect.h);
      ctx.strokeStyle = col;
      ctx.lineWidth = 1;
      ctx.strokeRect(rect.x, rect.y, rect.w, rect.h);
      ctx.fillStyle = col;
      ctx.fillText(txt, rect.x + 8, rect.y + 16);
    }

    if (this.showMoveGuide) this._drawMoveGuideOverlay();

    ctx.textAlign = "left";
    ctx.font = "bold 11px Consolas";
    ctx.fillStyle = rustCore.ready ? "#ff8c42" : "#64748b";
    ctx.fillText(rustCore.ready ? "ENGINE: RUST WASM" : "ENGINE: JS", 18, config.HEIGHT - 14);

    ctx.textAlign = "center";
    ctx.font = "bold 12px Consolas";
    ctx.fillStyle = "#919baf";
    ctx.fillText("[TAB]Cam/KB  [Z]Seat  [WASD]Move  [J/K/L/I/U]Punch  [F]Parry  [C]Duck  [B]BlackFlash  [G]Cleave  [N]Mute  [?]Moves  [P]Recalib", config.WIDTH / 2, config.HEIGHT - 14);
  }

  _drawMoveGuideOverlay() {
    const ctx = this.ctx;
    const w = 520, h = 250, x = config.WIDTH / 2 - w / 2, y = 112;
    ctx.fillStyle = "rgba(8, 12, 22, 0.92)";
    ctx.fillRect(x, y, w, h);
    ctx.strokeStyle = config.GOLD_BRIGHT;
    ctx.lineWidth = 2;
    ctx.strokeRect(x, y, w, h);

    ctx.textAlign = "center";
    ctx.font = "bold 15px Consolas";
    ctx.fillStyle = config.GOLD_BRIGHT;
    ctx.fillText("TECHNIQUES, COMBOS & WEBCAM GESTURES", x + w / 2, y + 26);

    ctx.textAlign = "left";
    ctx.font = "12px Consolas";
    const rows = [
      [config.VIOLET, "BLACK FLASH (10 Hits, 40 EN): 2-Hand Forward Thrust  |  [B]"],
      [config.VIOLET, "4-HIT BLACK FLASH COMBO: L Jab -> R Cross -> L Hook -> Upper"],
      [config.CYAN, "CURSED CLEAVE (30 EN): Horizontal Arm Slash  |  [G]"],
      [config.VIOLET, "HOLLOW PURPLE (22 Hits, 80 EN): Lift Only ONE Arm Up 0.8s  |  [Y]"],
      [config.CRIMSON, "DOMAIN EXPANSION (16 Hits, 75 EN): Hold Both Hands High 0.8s  |  [T]"],
      [config.GOLD, "COMBOS: L+R+HL (Void Burst) | L+R+U (Rising Dragon) | HL+HR+U (Typhoon)"],
      ["#32eb82", "DEFENSE: Hands at Nose = Guard/Parry  |  Tilt L/R = Slip  |  Drop = Duck"],
    ];
    rows.forEach(([col, txt], i) => {
      ctx.fillStyle = col;
      ctx.fillText(txt, x + 20, y + 56 + i * 24);
    });
    ctx.textAlign = "center";
    ctx.fillStyle = config.GRAY;
    ctx.fillText("Press [?] or click [?] MOVES & COMBOS to close", x + w / 2, y + h - 14);
  }

  _drawTitleScreen(snapshot) {
    const ctx = this.ctx;
    ctx.fillStyle = "rgba(6, 9, 16, 0.72)";
    ctx.fillRect(0, 0, config.WIDTH, config.HEIGHT);

    const w = 780;
    const h = 548;
    const x = config.WIDTH / 2 - w / 2;
    const y = 52;

    ctx.fillStyle = "rgba(10, 14, 24, 0.94)";
    ctx.fillRect(x, y, w, h);
    ctx.strokeStyle = config.GOLD_BRIGHT;
    ctx.lineWidth = 2;
    ctx.strokeRect(x, y, w, h);

    ctx.textAlign = "center";
    ctx.font = "bold 24px Consolas";
    ctx.fillStyle = config.GOLD_BRIGHT;
    ctx.fillText("MAHORAGA: ADAPTIVE SHADOWBOXING ARENA", config.WIDTH / 2, y + 38);

    ctx.font = "13px Consolas";
    ctx.fillStyle = config.CYAN;
    ctx.fillText("3D Motion-Capture & Keyboard Boss Combat  |  Read the Rules Before Calibration", config.WIDTH / 2, y + 60);

    ctx.strokeStyle = "#26324d";
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(x + 28, y + 74);
    ctx.lineTo(x + w - 28, y + 74);
    ctx.stroke();

    ctx.textAlign = "left";
    const lx = x + 32;
    let cy = y + 98;

    ctx.font = "bold 14px Consolas";
    ctx.fillStyle = config.GOLD_BRIGHT;
    ctx.fillText("1. RULES & HOW TO PLAY", lx, cy);
    cy += 20;
    ctx.font = "12px Consolas";
    ctx.fillStyle = "#dce3f2";
    const rules = [
      "- Step 1 (Calibration): After clicking Start, stand in frame for 2s to lock your neutral pose.",
      "- Step 2 (Combat): Land punches & Cursed Techniques while dodging Mahoraga's telegraphed strikes.",
      "- Adaptation Wheel: Repeating the same attack fills Mahoraga's 8-spoke wheel -> switch moves & combos!",
      "- Red Wireframe / Ring = Mahoraga is attacking -> Guard, Parry, Slip, or Duck before impact!",
    ];
    for (const line of rules) {
      ctx.fillText(line, lx + 8, cy);
      cy += 18;
    }

    cy += 10;
    ctx.font = "bold 14px Consolas";
    ctx.fillStyle = "#32eb82";
    ctx.fillText("2. MOVEMENT & DEFENSE (WEBCAM + KEYBOARD)", lx, cy);
    cy += 20;
    ctx.font = "12px Consolas";
    ctx.fillStyle = "#dce3f2";
    const moveRows = [
      "- Move Left/Right/Fwd/Back: Lean or step in frame, tilt head L/R, or use [W/A/S/D] (Seat Mode: upper-body)",
      "- High-Step / Footwork: Lift knees to dash & close distance  |  [E] Dash  |  [C] Duck",
      "- Guard / Perfect Parry: Raise both hands near nose/face or hold [F] right as Mahoraga strikes",
    ];
    for (const line of moveRows) {
      ctx.fillText(line, lx + 8, cy);
      cy += 18;
    }

    cy += 10;
    ctx.font = "bold 14px Consolas";
    ctx.fillStyle = config.VIOLET;
    ctx.fillText("3. ATTACKS & CURSED TECHNIQUES", lx, cy);
    cy += 20;
    ctx.font = "12px Consolas";
    ctx.fillStyle = "#dce3f2";
    const techRows = [
      "- Punches: Jab/Cross/Hook/Uppercut (or [J] [K] [L] [I] [U])  |  Chain 3-4 hits for Combos!",
      "- Black Flash [B]: 2-Hand Forward Thrust (40 EN)  |  Cursed Cleave [G]: Horizontal Slash (30 EN)",
      "- Hollow Purple [Y]: Lift ONLY ONE Arm Up for 0.8s (80 EN)  |  Domain [T]: Both Hands High 0.8s",
    ];
    for (const line of techRows) {
      ctx.fillText(line, lx + 8, cy);
      cy += 18;
    }

    ctx.textAlign = "center";
    ctx.font = "12px Consolas";
    const camMsg = snapshot.cameraInitializing
      ? "Camera Status: Initializing webcam..."
      : snapshot.cameraAvailable
        ? `Camera Status: READY (${snapshot.poseDetected ? "Pose Detected" : "Waiting for pose"})`
        : `Camera Status: ${snapshot.statusMessage || "Unavailable (Keyboard Mode ready)"}`;
    ctx.fillStyle = snapshot.cameraAvailable ? "#32eb82" : config.GOLD;
    ctx.fillText(camMsg, config.WIDTH / 2, this._btnIntroSeatRect.y - 16);

    const introBtns = [
      [
        this._btnIntroSeatRect,
        `[Z] SEAT MODE: ${this.seatMode ? "ON" : "OFF"}`,
        this.seatMode ? "#32eb82" : config.CYAN,
      ],
      [
        this._btnIntroModeRect,
        `[TAB] INPUT: ${this.keyboardMode ? "KEYBOARD" : "WEBCAM"}`,
        this.keyboardMode ? config.GOLD : "#32eb82",
      ],
    ];
    for (const [rect, label, col] of introBtns) {
      ctx.fillStyle = "#0e1424";
      ctx.fillRect(rect.x, rect.y, rect.w, rect.h);
      ctx.strokeStyle = col;
      ctx.lineWidth = 1.5;
      ctx.strokeRect(rect.x, rect.y, rect.w, rect.h);
      ctx.font = "bold 12px Consolas";
      ctx.fillStyle = col;
      ctx.fillText(label, rect.x + rect.w / 2, rect.y + 19);
    }

    const sb = this._btnStartRect;
    ctx.fillStyle = "#16241c";
    ctx.fillRect(sb.x, sb.y, sb.w, sb.h);
    ctx.strokeStyle = "#32eb82";
    ctx.lineWidth = 2.5;
    ctx.strokeRect(sb.x, sb.y, sb.w, sb.h);
    ctx.font = "bold 18px Consolas";
    ctx.fillStyle = "#32eb82";
    const startLabel = this.keyboardMode ? "START COMBAT (KEYBOARD)" : "START & CALIBRATE CAMERA";
    ctx.fillText(startLabel, sb.x + sb.w / 2, sb.y + 33);

    ctx.font = "12px Consolas";
    ctx.fillStyle = "#919baf";
    ctx.fillText("Click START or press [ENTER] / [SPACE] to begin", config.WIDTH / 2, sb.y + sb.h + 18);
  }

  _drawCalibrationOverlay(snapshot) {
    const ctx = this.ctx;
    if (this.calibPhase === "MARK_BODY") {
      const w = 520, h = 380, x = config.WIDTH / 2 - w / 2, y = config.HEIGHT / 2 - h / 2;
      ctx.fillStyle = "rgba(8, 12, 22, 0.90)";
      ctx.fillRect(x, y, w, h);
      ctx.strokeStyle = config.GOLD_BRIGHT;
      ctx.lineWidth = 2;
      ctx.strokeRect(x, y, w, h);

      ctx.textAlign = "center";
      ctx.font = "bold 17px Consolas";
      ctx.fillStyle = config.GOLD_BRIGHT;
      ctx.fillText("STEP 1/2: MARK YOUR BODY & CAMERA", x + w / 2, y + 30);

      ctx.font = "12px Consolas";
      ctx.fillStyle = config.WHITE;
      ctx.fillText("Stand or sit in your neutral guard stance & hold still", x + w / 2, y + 52);

      // Large live webcam preview inside calibration modal
      const pw = 352, ph = 198;
      const px = x + (w - pw) / 2, py = y + 66;
      ctx.fillStyle = "#060912";
      ctx.fillRect(px, py, pw, ph);
      if (snapshot && snapshot.miniCanvas) {
        ctx.drawImage(snapshot.miniCanvas, px, py, pw, ph);
      } else {
        ctx.fillStyle = config.GRAY;
        ctx.fillText(snapshot ? snapshot.statusMessage : "Starting webcam...", x + w / 2, py + ph / 2);
      }
      const prog = this.tracker.getBodyMarkProgress();
      ctx.strokeStyle = prog.poseDetected ? (prog.stable ? "#32eb82" : config.GOLD) : config.CRIMSON;
      ctx.lineWidth = 2;
      ctx.strokeRect(px, py, pw, ph);

      // Progress bar
      const bw = 352, bh = 16, bx = px, by = py + ph + 16;
      ctx.fillStyle = "#161c2e";
      ctx.fillRect(bx, by, bw, bh);
      ctx.fillStyle = prog.stable ? "#32eb82" : config.GOLD;
      ctx.fillRect(bx, by, bw * prog.progress, bh);
      ctx.strokeStyle = config.CYAN_DIM;
      ctx.lineWidth = 1;
      ctx.strokeRect(bx, by, bw, bh);

      ctx.font = "bold 12px Consolas";
      ctx.fillStyle = prog.poseDetected ? (prog.stable ? "#32eb82" : config.GOLD_BRIGHT) : config.CRIMSON;
      const statusTxt = !prog.poseDetected
        ? "NO BODY DETECTED — STEP INTO FRAME"
        : (prog.stable
          ? `MARKING BODY PROPORTIONS... ${Math.round(prog.progress * 100)}%`
          : "HOLD STILL TO LOCK NEUTRAL POSE...");
      ctx.fillText(statusTxt, x + w / 2, by + 36);

      ctx.font = "12px Consolas";
      ctx.fillStyle = config.CYAN_DIM;
      const audioHint = (!this.sound.isUnlocked && !this.sound.muted) ? "   |   Click anywhere for Sound" : "";
      ctx.fillText(`[SPACE] Lock Body Now   |   [Z] Seat Mode   |   [TAB] Keyboard Mode${audioHint}`, x + w / 2, y + h - 18);
      return;
    }

    const w = 440, h = 195, x = config.WIDTH / 2 - w / 2, y = config.HEIGHT - 265;
    ctx.fillStyle = "rgba(8, 12, 22, 0.85)";
    ctx.fillRect(x, y, w, h);
    ctx.strokeStyle = config.CYAN;
    ctx.lineWidth = 2;
    ctx.strokeRect(x, y, w, h);

    ctx.textAlign = "center";
    ctx.font = "bold 16px Consolas";
    ctx.fillStyle = config.CYAN;
    ctx.fillText(`STEP 2/2: MOVE CHECK (${Math.max(0, this.calibrationTimer).toFixed(1)}s)`, x + w / 2, y + 28);
    ctx.font = "12px Consolas";
    ctx.fillStyle = config.GRAY;
    ctx.fillText("Throw each move once (or press [SPACE] to fight now)", x + w / 2, y + 54);

    let cx = x + 36;
    for (const mv of ["JAB", "HOOK", "UPPER", "GUARD"]) {
      const done = this.calibDone[mv];
      const col = done ? config.GOLD_BRIGHT : "#6e788c";
      ctx.strokeStyle = col;
      ctx.strokeRect(cx, y + 84, 84, 44);
      ctx.fillStyle = col;
      ctx.fillText(mv, cx + 42, y + 102);
      ctx.fillText(done ? "OK" : "---", cx + 42, y + 120);
      cx += 96;
    }
    ctx.fillStyle = config.CYAN_DIM;
    ctx.fillText("Press [P] anytime to re-mark body   |   [TAB] Keyboard Mode", x + w / 2, y + 166);
  }

  _drawMatchOverOverlay() {
    const ctx = this.ctx;
    ctx.fillStyle = "rgba(6, 8, 16, 0.72)";
    ctx.fillRect(0, 0, config.WIDTH, config.HEIGHT);
    const w = 540, h = 390, x = config.WIDTH / 2 - w / 2, y = config.HEIGHT / 2 - h / 2;
    ctx.fillStyle = "#0e121e";
    ctx.fillRect(x, y, w, h);
    const isWin = this.matchOver === "VICTORY";
    const borderCol = isWin ? config.GOLD_BRIGHT : config.CRIMSON;
    ctx.strokeStyle = borderCol;
    ctx.lineWidth = 3;
    ctx.strokeRect(x, y, w, h);

    ctx.textAlign = "center";
    ctx.font = "bold 34px Consolas";
    ctx.fillStyle = borderCol;
    ctx.fillText(isWin ? "VICTORY!" : "DEFEATED", x + w / 2, y + 48);

    const score = (this.playerHp / config.PLAYER_MAX_HP) * 50 + this.blackFlashesLanded * 15 + Math.min(30, this.maxComboCount * 4) - this.fightTime * 0.2;
    const rank = isWin ? (score >= 65 ? "S" : (score >= 45 ? "A" : (score >= 25 ? "B" : "C"))) : "D";
    ctx.font = "bold 22px Consolas";
    ctx.fillStyle = config.CYAN;
    ctx.fillText(`COMBAT RANK: ${rank}`, x + w / 2, y + 92);

    const [topName, topVal] = this.adapter.topAdaptedMove();
    const lines = [
      `Fight Time: ${this.fightTime.toFixed(1)}s  (Fastest KO: ${this.leaderboard.fastestKo < 900 ? this.leaderboard.fastestKo : "-"}s)`,
      `Total Hits: ${this.totalHits}   Max Combo: ${this.maxComboCount}`,
      `Black Flashes: ${this.blackFlashesLanded}   Wheel Spins: ${this.adapter.wheelSpins} / 8`,
      `#1 Adapted Move: ${topName} (${Math.round(topVal * 100)}%)`,
      `Best Rank: ${this.leaderboard.bestRank}   Best Endless Wave: ${this.leaderboard.bestEndlessWave}`,
    ];
    ctx.textAlign = "left";
    ctx.font = "16px Consolas";
    ctx.fillStyle = config.WHITE;
    lines.forEach((line, idx) => ctx.fillText(line, x + 44, y + 138 + idx * 32));

    ctx.textAlign = "center";
    ctx.font = "13px Consolas";
    ctx.fillStyle = config.GOLD_BRIGHT;
    ctx.fillText("Raise BOTH HANDS (1.5s) or press [R] for Rematch", x + w / 2, y + 328);

    const prog = Math.max(0, Math.min(1, this.rematchHoldTimer / 1.5));
    ctx.fillStyle = "#1e2230";
    ctx.fillRect(x + 90, y + 346, w - 180, 14);
    if (prog > 0) {
      ctx.fillStyle = config.GOLD_BRIGHT;
      ctx.fillRect(x + 90, y + 346, (w - 180) * prog, 14);
    }
    ctx.strokeStyle = config.WHITE;
    ctx.lineWidth = 1;
    ctx.strokeRect(x + 90, y + 346, w - 180, 14);
  }
}

window.addEventListener("DOMContentLoaded", () => {
  new MahoragaArena3DGame();
});
