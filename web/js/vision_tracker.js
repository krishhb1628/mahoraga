import * as config from "./config.js";

const LANDMARK_IDX = {
  nose: 0,
  left_shoulder: 11,
  right_shoulder: 12,
  left_elbow: 13,
  right_elbow: 14,
  left_wrist: 15,
  right_wrist: 16,
  left_hip: 23,
  right_hip: 24,
};

function computeAngleDeg(a, b, c) {
  const bax = a[0] - b[0], bay = a[1] - b[1];
  const bcx = c[0] - b[0], bcy = c[1] - b[1];
  const m1 = Math.hypot(bax, bay), m2 = Math.hypot(bcx, bcy);
  if (m1 < 1e-6 || m2 < 1e-6) return 180.0;
  const cos = Math.max(-1.0, Math.min(1.0, (bax * bcx + bay * bcy) / (m1 * m2)));
  return (Math.acos(cos) * 180.0) / Math.PI;
}

function dist2d(a, b) {
  return Math.hypot(a[0] - b[0], a[1] - b[1]);
}

export class VisionTracker {
  constructor(videoEl) {
    this.videoEl = videoEl;
    this.poseLandmarker = null;
    this.cameraAvailable = false;
    this.cameraInitializing = true;
    this.statusMessage = "Initializing webcam & MediaPipe Pose...";
    this.poseDetected = false;

    this._smoothed = {};
    this._baselineNoseY = null;
    this._baselineTorsoX = null;
    this._armSpan = 0.25;
    this._seatMode = false;

    this._leftAngleHist = [];
    this._rightAngleHist = [];
    this._leftWristHist = [];
    this._rightWristHist = [];
    this._lastStrikeTime = { left: 0, right: 0 };
    this._lastSpecialTime = 0;
    this._moveQueue = [];

    this._isGuarding = false;
    this._isCrouching = false;
    this._leanX = 0.0;
    this._leftElbowAngle = 150.0;
    this._rightElbowAngle = 150.0;
    this._purpleHoldTimer = 0.0;
    this._domainHoldTimer = 0.0;
    this._bothHandsRaised = false;
    this._prevTime = performance.now() / 1000.0;
    this._lastVideoTime = -1;
    this._running = false;

    this.miniCanvas = document.createElement("canvas");
    this.miniCanvas.width = 240;
    this.miniCanvas.height = 135;
    this.miniCtx = this.miniCanvas.getContext("2d");
  }

  setSeatMode(enabled) {
    this._seatMode = !!enabled;
  }

  calibrate() {
    if (this._smoothed.nose) this._baselineNoseY = this._smoothed.nose[1];
    else this._baselineNoseY = null;
    if (this._smoothed.left_shoulder && this._smoothed.right_shoulder) {
      this._baselineTorsoX = 0.5 * (this._smoothed.left_shoulder[0] + this._smoothed.right_shoulder[0]);
    } else {
      this._baselineTorsoX = null;
    }
    this._isCrouching = false;
    this._leanX = 0.0;
    this._leftWristHist.length = 0;
    this._rightWristHist.length = 0;
  }

  getBaseline() {
    return {
      baseline_nose_y: this._baselineNoseY,
      baseline_torso_x: this._baselineTorsoX,
      arm_span: this._armSpan,
    };
  }

  setBaseline(noseY, torsoX, armSpan = null) {
    if (noseY != null) this._baselineNoseY = Number(noseY);
    if (torsoX != null) this._baselineTorsoX = Number(torsoX);
    if (armSpan != null && armSpan > 0.1) this._armSpan = Number(armSpan);
  }

  popMoves() {
    const out = this._moveQueue.slice();
    this._moveQueue.length = 0;
    return out;
  }

  getSnapshot() {
    return {
      landmarks: { ...this._smoothed },
      isGuarding: this._isGuarding,
      isCrouching: this._isCrouching,
      leanX: this._leanX,
      leftElbowAngle: this._leftElbowAngle,
      rightElbowAngle: this._rightElbowAngle,
      poseDetected: this.poseDetected,
      cameraAvailable: this.cameraAvailable,
      cameraInitializing: this.cameraInitializing,
      statusMessage: this.statusMessage,
      miniCanvas: this.cameraAvailable ? this.miniCanvas : null,
      purpleHoldProgress: Math.min(1.0, this._purpleHoldTimer / config.GESTURE_HOLD_TIME),
      domainHoldProgress: Math.min(1.0, this._domainHoldTimer / config.GESTURE_HOLD_TIME),
      bothHandsRaised: this._bothHandsRaised,
    };
  }

  async start() {
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      this.cameraInitializing = false;
      this.cameraAvailable = false;
      this.statusMessage = "No browser webcam API — Keyboard Mode active";
      return;
    }

    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        video: { width: { ideal: 640 }, height: { ideal: 360 }, facingMode: "user" },
        audio: false,
      });
      this.videoEl.srcObject = stream;
      await this.videoEl.play();

      const vision = await import("https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@0.10.14/vision_bundle.mjs");
      const fileset = await vision.FilesetResolver.forVisionTasks(
        "https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@0.10.14/wasm"
      );
      try {
        this.poseLandmarker = await vision.PoseLandmarker.createFromOptions(fileset, {
          baseOptions: {
            modelAssetPath: "https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_lite/float16/1/pose_landmarker_lite.task",
            delegate: "GPU",
          },
          runningMode: "VIDEO",
          numPoses: 1,
        });
      } catch {
        this.poseLandmarker = await vision.PoseLandmarker.createFromOptions(fileset, {
          baseOptions: {
            modelAssetPath: "https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_lite/float16/1/pose_landmarker_lite.task",
          },
          runningMode: "VIDEO",
          numPoses: 1,
        });
      }

      this.cameraAvailable = true;
      this.cameraInitializing = false;
      this.statusMessage = "Webcam Pose Active";
      this._running = true;
      this._pumpVideo();
    } catch (err) {
      this.cameraInitializing = false;
      this.cameraAvailable = false;
      this.statusMessage = "Webcam unavailable/denied — Keyboard Mode";
    }
  }

  _pumpVideo() {
    if (!this._running) return;
    if (this.videoEl.readyState >= 2 && this.poseLandmarker) {
      const vt = this.videoEl.currentTime;
      if (vt !== this._lastVideoTime) {
        this._lastVideoTime = vt;
        const nowMs = performance.now();
        const res = this.poseLandmarker.detectForVideo(this.videoEl, nowMs);
        this._drawMiniPreview(res);
        if (res.landmarks && res.landmarks.length > 0) {
          this._processLandmarks(res.landmarks[0], nowMs / 1000.0);
        } else {
          this.poseDetected = false;
        }
      }
    }
    requestAnimationFrame(() => this._pumpVideo());
  }

  _drawMiniPreview(res) {
    const ctx = this.miniCtx;
    const w = this.miniCanvas.width, h = this.miniCanvas.height;
    ctx.save();
    ctx.translate(w, 0);
    ctx.scale(-1, 1);
    ctx.drawImage(this.videoEl, 0, 0, w, h);
    ctx.restore();

    if (res.landmarks && res.landmarks.length > 0) {
      const lms = res.landmarks[0];
      const conns = [[11, 12], [11, 13], [13, 15], [12, 14], [14, 16], [11, 23], [12, 24]];
      ctx.strokeStyle = "#00e5ff";
      ctx.lineWidth = 2;
      for (const [a, b] of conns) {
        if (lms[a] && lms[b]) {
          ctx.beginPath();
          ctx.moveTo((1 - lms[a].x) * w, lms[a].y * h);
          ctx.lineTo((1 - lms[b].x) * w, lms[b].y * h);
          ctx.stroke();
        }
      }
    }
  }

  _processLandmarks(lm, now) {
    const alpha = 0.45;
    for (const [name, idx] of Object.entries(LANDMARK_IDX)) {
      const pt = lm[idx];
      if (!pt) continue;
      // Mirror X for natural shadowboxing
      const mx = 1.0 - pt.x;
      const my = pt.y;
      if (this._smoothed[name]) {
        this._smoothed[name] = [
          this._smoothed[name][0] * (1 - alpha) + mx * alpha,
          this._smoothed[name][1] * (1 - alpha) + my * alpha,
        ];
      } else {
        this._smoothed[name] = [mx, my];
      }
    }

    const req = ["nose", "left_shoulder", "right_shoulder", "left_elbow", "right_elbow", "left_wrist", "right_wrist"];
    this.poseDetected = req.every((k) => k in this._smoothed);
    if (!this.poseDetected) return;

    const dt = Math.max(1e-3, now - this._prevTime);
    this._prevTime = now;

    const sm = this._smoothed;
    const nose = sm.nose;
    const lSh = sm.left_shoulder, rSh = sm.right_shoulder;
    const lEl = sm.left_elbow, rEl = sm.right_elbow;
    const lWr = sm.left_wrist, rWr = sm.right_wrist;

    const torsoMidX = 0.5 * (lSh[0] + rSh[0]);
    const shoulderY = 0.5 * (lSh[1] + rSh[1]);

    if (this._baselineNoseY === null) this._baselineNoseY = nose[1];
    if (this._baselineTorsoX === null) this._baselineTorsoX = torsoMidX;

    const crouchThresh = config.CROUCH_DROP_THRESHOLD * (this._seatMode ? 0.60 : 1.0);
    this._isCrouching = (nose[1] - this._baselineNoseY) > crouchThresh;

    const deadzone = config.LEAN_DEADZONE * (this._seatMode ? 0.75 : 1.0);
    const leanGain = this._seatMode ? 5.2 : 4.0;
    const rawLean = torsoMidX - this._baselineTorsoX;
    if (Math.abs(rawLean) < deadzone) {
      this._leanX = 0.0;
      this._baselineTorsoX = 0.995 * this._baselineTorsoX + 0.005 * torsoMidX;
    } else {
      this._leanX = Math.max(-1.0, Math.min(1.0, rawLean * leanGain));
    }

    this._isGuarding = dist2d(lWr, nose) < config.GUARD_NOSE_DIST && dist2d(rWr, nose) < config.GUARD_NOSE_DIST;

    const lAngle = computeAngleDeg(lSh, lEl, lWr);
    const rAngle = computeAngleDeg(rSh, rEl, rWr);
    this._leftElbowAngle = lAngle;
    this._rightElbowAngle = rAngle;

    this._leftAngleHist.push([now, lAngle]);
    this._rightAngleHist.push([now, rAngle]);
    this._leftWristHist.push([now, lWr[0], lWr[1]]);
    this._rightWristHist.push([now, rWr[0], rWr[1]]);
    if (this._leftAngleHist.length > 20) this._leftAngleHist.shift();
    if (this._rightAngleHist.length > 20) this._rightAngleHist.shift();
    if (this._leftWristHist.length > 15) this._leftWristHist.shift();
    if (this._rightWristHist.length > 15) this._rightWristHist.shift();

    const curSpan = Math.max(dist2d(lSh, lWr), dist2d(rSh, rWr));
    if (curSpan > 0.1) this._armSpan = 0.92 * this._armSpan + 0.08 * curSpan;

    // Hollow Purple hold (0.8s)
    const wristsTogether = dist2d(lWr, rWr) < 0.12 &&
      lWr[1] >= shoulderY - 0.04 && lWr[1] <= shoulderY + 0.22 &&
      rWr[1] >= shoulderY - 0.04 && rWr[1] <= shoulderY + 0.22;
    if (wristsTogether && !this._isGuarding) {
      this._purpleHoldTimer += dt;
      if (this._purpleHoldTimer >= config.GESTURE_HOLD_TIME) {
        this._purpleHoldTimer = 0.0;
        if (now - this._lastSpecialTime >= 1.5) {
          this._moveQueue.push("PURPLE_HOLD");
          this._lastSpecialTime = now;
        }
      }
    } else {
      this._purpleHoldTimer = Math.max(0.0, this._purpleHoldTimer - dt * 2.0);
    }

    // Domain Expansion hold (0.8s)
    const handsHigh = lWr[1] < nose[1] - 0.04 && rWr[1] < nose[1] - 0.04 && dist2d(lWr, rWr) >= 0.12;
    this._bothHandsRaised = lWr[1] < nose[1] - 0.02 && rWr[1] < nose[1] - 0.02;
    if (handsHigh) {
      this._domainHoldTimer += dt;
      if (this._domainHoldTimer >= config.GESTURE_HOLD_TIME) {
        this._domainHoldTimer = 0.0;
        if (now - this._lastSpecialTime >= 1.5) {
          this._moveQueue.push("DOMAIN_HOLD");
          this._lastSpecialTime = now;
        }
      }
    } else {
      this._domainHoldTimer = Math.max(0.0, this._domainHoldTimer - dt * 2.0);
    }

    if (this._isGuarding) return;

    const spanScale = Math.max(0.7, Math.min(1.6, this._armSpan / 0.25));

    // Cleave horizontal slash gesture
    if (now - this._lastSpecialTime >= 0.90) {
      for (const [ang, hist] of [[lAngle, this._leftWristHist], [rAngle, this._rightWristHist]]) {
        if (ang > 125.0 && hist.length >= 3) {
          const [t0, x0, y0] = hist[hist.length - 3];
          const [t1, x1, y1] = hist[hist.length - 1];
          const hdt = Math.max(1e-3, t1 - t0);
          const vx = Math.abs(x1 - x0) / hdt;
          const vy = Math.abs(y1 - y0) / hdt;
          if (vx > 1.35 * spanScale && vy < 0.65 * vx) {
            this._moveQueue.push("CLEAVE_GESTURE");
            this._lastSpecialTime = now;
            return;
          }
        }
      }
    }

    // Standard punches (L, R, H_L, H_R, U)
    this._classifyHand("left", lAngle, this._leftAngleHist, this._leftWristHist, spanScale, now);
    this._classifyHand("right", rAngle, this._rightAngleHist, this._rightWristHist, spanScale, now);
  }

  _classifyHand(side, curAngle, angleHist, wristHist, spanScale, now) {
    if (now - this._lastStrikeTime[side] < config.STRIKE_COOLDOWN || wristHist.length < 3) return;
    const [t0, x0, y0] = wristHist[wristHist.length - 3];
    const [t1, x1, y1] = wristHist[wristHist.length - 1];
    const hdt = Math.max(1e-3, t1 - t0);
    const vx = (x1 - x0) / hdt;
    const vy = (y1 - y0) / hdt;
    const speed = Math.hypot(vx, vy);
    const wasBent = angleHist.some(([t, a]) => now - t <= 0.30 && a < 118.0);

    if (vy < -config.UPPER_VEL_THRESHOLD * spanScale && curAngle < 135.0) {
      this._moveQueue.push("U");
      this._lastStrikeTime[side] = now;
    } else if (curAngle >= config.ELBOW_EXTEND_MIN_ANGLE && wasBent && speed >= config.JAB_VEL_THRESHOLD * spanScale) {
      this._moveQueue.push(side === "left" ? "L" : "R");
      this._lastStrikeTime[side] = now;
    } else if (curAngle <= config.ELBOW_HOOK_MAX_ANGLE && Math.abs(vx) >= config.HOOK_VEL_THRESHOLD * spanScale) {
      this._moveQueue.push(side === "left" ? "H_L" : "H_R");
      this._lastStrikeTime[side] = now;
    }
  }
}
