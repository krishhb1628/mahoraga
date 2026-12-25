import * as config from "./config.js";
import { rustCore, JOINT_ORDER, POSE_CODE_TO_MOVE } from "./wasm_bridge.js";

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
  left_knee: 25,
  right_knee: 26,
  left_foot: 27,
  right_foot: 28,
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
    this._smoothedZ = {};
    this._baselineNoseX = null;
    this._baselineNoseY = null;
    this._baselineTorsoX = null;
    this._baselineKneeY = null;
    this._baselineShoulderWidth = 0.22;
    this._baselineTorsoHeight = 0.28;
    this._armSpan = 0.25;
    this._seatMode = false;

    this._bodyMarked = false;
    this._calibCollecting = false;
    this._calibSamples = [];
    this._calibTargetSamples = 36;
    this._calibLastTorso = null;
    this._calibStable = false;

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
    this._moveZ = 0.0;
    this._prevTorsoMidX = null;
    this._prevNoseX = null;
    this._stillTimer = 0.0;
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
    if (rustCore.ready) rustCore.exports.pose_set_seat_mode(this._seatMode ? 1 : 0);
  }

  beginBodyMark() {
    if (rustCore.ready) rustCore.exports.pose_begin_body_mark();
    this._calibCollecting = true;
    this._calibSamples.length = 0;
    this._calibLastTorso = null;
    this._calibStable = false;
    this._leanX = 0.0;
    this._isCrouching = false;
  }

  getBodyMarkProgress() {
    if (rustCore.ready && this._calibCollecting) {
      return {
        active: true,
        sampleCount: Math.round(this._calibProgress * this._calibTargetSamples),
        targetSamples: this._calibTargetSamples,
        progress: this._calibProgress || 0.0,
        poseDetected: this.poseDetected,
        stable: this._calibStable,
        shoulderWidth: this._baselineShoulderWidth,
      };
    }
    const count = this._calibSamples.length;
    return {
      active: this._calibCollecting,
      sampleCount: count,
      targetSamples: this._calibTargetSamples,
      progress: Math.min(1.0, count / this._calibTargetSamples),
      poseDetected: this.poseDetected,
      stable: this._calibStable,
      shoulderWidth: this._baselineShoulderWidth,
    };
  }

  finalizeBodyMark() {
    if (rustCore.ready) {
      rustCore.exports.pose_finalize_body_mark();
      this._calibCollecting = false;
      this._bodyMarked = true;
      this._leanX = 0.0;
      this._moveZ = 0.0;
      this._isCrouching = false;
      return;
    }
    this._calibCollecting = false;
    const median = (arr) => {
      if (!arr.length) return null;
      const s = arr.slice().sort((a, b) => a - b);
      const mid = Math.floor(s.length / 2);
      return s.length % 2 ? s[mid] : 0.5 * (s[mid - 1] + s[mid]);
    };
    if (this._calibSamples.length >= 3) {
      this._baselineNoseX = median(this._calibSamples.map((s) => s.noseX));
      this._baselineNoseY = median(this._calibSamples.map((s) => s.noseY));
      this._baselineTorsoX = median(this._calibSamples.map((s) => s.torsoX));
      this._baselineShoulderWidth = Math.max(0.10, median(this._calibSamples.map((s) => s.shoulderW)));
      const th = median(this._calibSamples.map((s) => s.torsoH));
      if (th != null && th > 0.08) this._baselineTorsoHeight = th;
      const ky = median(this._calibSamples.filter((s) => s.kneeY != null).map((s) => s.kneeY));
      if (ky != null) this._baselineKneeY = ky;
      const as = median(this._calibSamples.map((s) => s.armSpan));
      if (as != null && as > 0.10) this._armSpan = as;
      this._bodyMarked = true;
    } else {
      this.calibrate();
    }
    this._calibSamples.length = 0;
    this._isCrouching = false;
    this._leanX = 0.0;
    this._moveZ = 0.0;
    this._stillTimer = 0.0;
    this._leftWristHist.length = 0;
    this._rightWristHist.length = 0;
  }

  calibrate() {
    if (rustCore.ready) rustCore.exports.pose_recenter_neutral();
    if (this._smoothed.nose) {
      this._baselineNoseX = this._smoothed.nose[0];
      this._baselineNoseY = this._smoothed.nose[1];
    } else {
      this._baselineNoseX = null;
      this._baselineNoseY = null;
    }
    if (this._smoothed.left_shoulder && this._smoothed.right_shoulder) {
      this._baselineTorsoX = 0.5 * (this._smoothed.left_shoulder[0] + this._smoothed.right_shoulder[0]);
      const sw = Math.abs(this._smoothed.left_shoulder[0] - this._smoothed.right_shoulder[0]);
      if (sw > 0.08) this._baselineShoulderWidth = sw;
    } else {
      this._baselineTorsoX = null;
    }
    this._bodyMarked = true;
    this._calibCollecting = false;
    this._isCrouching = false;
    this._leanX = 0.0;
    this._stillTimer = 0.0;
    this._leftWristHist.length = 0;
    this._rightWristHist.length = 0;
  }

  getBaseline() {
    return {
      baseline_nose_x: this._baselineNoseX,
      baseline_nose_y: this._baselineNoseY,
      baseline_torso_x: this._baselineTorsoX,
      shoulder_width: this._baselineShoulderWidth,
      torso_height: this._baselineTorsoHeight,
      arm_span: this._armSpan,
    };
  }

  setBaseline(noseY, torsoX, armSpan = null, shoulderWidth = null, torsoHeight = null, noseX = null) {
    if (noseX != null) this._baselineNoseX = Number(noseX);
    if (noseY != null) this._baselineNoseY = Number(noseY);
    if (torsoX != null) this._baselineTorsoX = Number(torsoX);
    if (armSpan != null && armSpan > 0.1) this._armSpan = Number(armSpan);
    if (shoulderWidth != null && shoulderWidth > 0.08) this._baselineShoulderWidth = Number(shoulderWidth);
    if (torsoHeight != null && torsoHeight > 0.08) this._baselineTorsoHeight = Number(torsoHeight);
    if (noseY != null && torsoX != null) this._bodyMarked = true;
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
      moveZ: this._moveZ,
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
      baselineShoulderWidth: this._baselineShoulderWidth,
      bodyMarked: this._bodyMarked,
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
        if (res.landmarks && res.landmarks.length > 0) {
          this._processLandmarks(res.landmarks[0], nowMs / 1000.0);
        } else {
          this.poseDetected = false;
        }
        this._drawMiniPreview(res);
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

    if (this._calibCollecting) {
      // Alignment guide during body calibration
      ctx.strokeStyle = "rgba(255, 190, 48, 0.45)";
      ctx.lineWidth = 1;
      ctx.setLineDash([4, 4]);
      ctx.beginPath();
      ctx.moveTo(w * 0.5, 8);
      ctx.lineTo(w * 0.5, h - 8);
      ctx.stroke();
      ctx.setLineDash([]);
    }

    if (this.poseDetected) {
      const sm = this._smoothed;
      const conns = [
        ["left_shoulder", "right_shoulder"],
        ["left_shoulder", "left_elbow"],
        ["left_elbow", "left_wrist"],
        ["right_shoulder", "right_elbow"],
        ["right_elbow", "right_wrist"],
        ["left_shoulder", "left_hip"],
        ["right_shoulder", "right_hip"],
        ["left_hip", "right_hip"],
        ["left_hip", "left_knee"],
        ["left_knee", "left_foot"],
        ["right_hip", "right_knee"],
        ["right_knee", "right_foot"],
      ];
      ctx.strokeStyle = this._calibCollecting ? "#ffbe30" : "#00e5ff";
      ctx.lineWidth = 2;
      for (const [a, b] of conns) {
        const pa = sm[a], pb = sm[b];
        if (pa && pb && pa[1] <= 1.04 && pb[1] <= 1.04) {
          ctx.beginPath();
          ctx.moveTo(pa[0] * w, pa[1] * h);
          ctx.lineTo(pb[0] * w, pb[1] * h);
          ctx.stroke();
        }
      }
      // Draw stabilized joint markers so player sees clean tracking without occlusion tangles
      ctx.fillStyle = this._calibCollecting ? "#32eb82" : "#ffe664";
      for (const name of Object.keys(LANDMARK_IDX)) {
        const pt = sm[name];
        if (pt && pt[1] <= 1.04) {
          ctx.beginPath();
          ctx.arc(pt[0] * w, pt[1] * h, 3, 0, Math.PI * 2);
          ctx.fill();
        }
      }
    }
  }

  _processLandmarks(lm, now) {
    if (rustCore.ready) {
      const rawBuf = rustCore.f32Raw();
      for (let i = 0; i < JOINT_ORDER.length; i++) {
        const pt = lm[LANDMARK_IDX[JOINT_ORDER[i]]];
        const base = i * 4;
        if (pt) {
          rawBuf[base] = pt.x;
          rawBuf[base + 1] = pt.y;
          rawBuf[base + 2] = pt.z != null ? pt.z : 0.0;
          rawBuf[base + 3] = pt.visibility != null ? pt.visibility : 1.0;
        } else {
          rawBuf[base] = NaN;
          rawBuf[base + 1] = NaN;
          rawBuf[base + 2] = 0.0;
          rawBuf[base + 3] = 0.0;
        }
      }
      rustCore.exports.pose_process_frame(now);
      const smBuf = rustCore.f32Smoothed();
      for (let i = 0; i < JOINT_ORDER.length; i++) {
        const base = i * 3;
        const sx = smBuf[base], sy = smBuf[base + 1], sz = smBuf[base + 2];
        if (Number.isFinite(sx) && Number.isFinite(sy)) {
          const name = JOINT_ORDER[i];
          this._smoothed[name] = [sx, sy];
          this._smoothedZ[name] = sz;
        }
      }
      const st = rustCore.f32State();
      this.poseDetected = st[0] > 0.5;
      this._isGuarding = st[1] > 0.5;
      this._isCrouching = st[2] > 0.5;
      this._leanX = st[3];
      this._moveZ = st[4];
      this._leftElbowAngle = st[5];
      this._rightElbowAngle = st[6];
      this._purpleHoldTimer = st[7];
      this._domainHoldTimer = st[8];
      this._bothHandsRaised = st[9] > 0.5;
      this._bodyMarked = st[10] > 0.5;
      this._calibProgress = st[11];
      this._calibStable = st[12] > 0.5;
      this._baselineShoulderWidth = st[13];
      this._baselineNoseY = st[14];
      let code;
      while ((code = rustCore.exports.pose_pop_move()) !== 0) {
        const mv = POSE_CODE_TO_MOVE[code];
        if (mv) this._moveQueue.push(mv);
      }
      return;
    }
    const candidates = {};
    for (const [name, idx] of Object.entries(LANDMARK_IDX)) {
      const pt = lm[idx];
      if (!pt) continue;
      const vis = pt.visibility != null ? pt.visibility : 1.0;
      // Ignore low-confidence occluded jumps once we have an initial position
      if (vis < 0.42 && this._smoothed[name]) continue;
      // Mirror X for natural shadowboxing
      candidates[name] = [1.0 - pt.x, pt.y, pt.z != null ? pt.z : 0.0, vis];
    }

    // Swap & occlusion-collapse guard for left/right elbows and wrists
    for (const [lKey, rKey] of [["left_wrist", "right_wrist"], ["left_elbow", "right_elbow"]]) {
      const cL = candidates[lKey], cR = candidates[rKey];
      const pL = this._smoothed[lKey], pR = this._smoothed[rKey];
      if (cL && cR && pL && pR && dist2d(pL, pR) > 0.12) {
        const sameCost = dist2d(cL, pL) + dist2d(cR, pR);
        const swapCost = dist2d(cL, pR) + dist2d(cR, pL);
        if (swapCost < sameCost * 0.65) {
          delete candidates[lKey];
          delete candidates[rKey];
          continue;
        }
      }
      if (cL && pL && ((dist2d(cL, pL) > 0.32 && cL[3] < 0.78) || (pR && dist2d(cL, pR) < 0.045 && cL[3] < 0.72))) {
        delete candidates[lKey];
      }
      if (cR && pR && ((dist2d(cR, pR) > 0.32 && cR[3] < 0.78) || (pL && dist2d(cR, pL) < 0.045 && cR[3] < 0.72))) {
        delete candidates[rKey];
      }
    }

    for (const [name, [mx, my, mz]] of Object.entries(candidates)) {
      if (this._smoothed[name]) {
        const delta = Math.hypot(mx - this._smoothed[name][0], my - this._smoothed[name][1]);
        // Velocity-adaptive EMA: crushes resting jitter, keeps fast punches/tilts crisp
        const alpha = delta < 0.012 ? 0.18 : (delta < 0.03 ? 0.38 : 0.62);
        this._smoothed[name] = [
          this._smoothed[name][0] * (1 - alpha) + mx * alpha,
          this._smoothed[name][1] * (1 - alpha) + my * alpha,
        ];
        const prevZ = this._smoothedZ[name] != null ? this._smoothedZ[name] : mz;
        this._smoothedZ[name] = prevZ * (1 - alpha) + mz * alpha;
      } else {
        this._smoothed[name] = [mx, my];
        this._smoothedZ[name] = mz;
      }
    }

    const req = ["nose", "left_shoulder", "right_shoulder", "left_elbow", "right_elbow", "left_wrist", "right_wrist"];
    this.poseDetected = req.every((k) => k in this._smoothed);
    if (!this.poseDetected) {
      this._calibStable = false;
      return;
    }

    const dt = Math.max(1e-3, now - this._prevTime);
    this._prevTime = now;

    const sm = this._smoothed;
    const nose = sm.nose;
    const lSh = sm.left_shoulder, rSh = sm.right_shoulder;
    const lEl = sm.left_elbow, rEl = sm.right_elbow;
    const lWr = sm.left_wrist, rWr = sm.right_wrist;

    const torsoMidX = 0.5 * (lSh[0] + rSh[0]);
    const shoulderY = 0.5 * (lSh[1] + rSh[1]);
    const shoulderW = Math.max(0.08, Math.abs(lSh[0] - rSh[0]));
    const curSpan = Math.max(dist2d(lSh, lWr), dist2d(rSh, rWr));
    const hipY = (sm.left_hip && sm.right_hip) ? 0.5 * (sm.left_hip[1] + sm.right_hip[1]) : (shoulderY + 0.28);
    const torsoH = Math.max(0.10, hipY - shoulderY);
    const kneeY = (sm.left_knee && sm.right_knee) ? 0.5 * (sm.left_knee[1] + sm.right_knee[1]) : null;

    // Body-Mark Calibration sample collection (wait for steady neutral stance)
    if (this._calibCollecting) {
      const prev = this._calibLastTorso;
      const delta = prev ? Math.hypot(torsoMidX - prev[0], nose[1] - prev[1]) : 0.0;
      this._calibLastTorso = [torsoMidX, nose[1]];
      if (delta < 0.012) {
        this._calibStable = true;
        this._calibSamples.push({
          noseX: nose[0],
          noseY: nose[1],
          torsoX: torsoMidX,
          shoulderW,
          torsoH,
          kneeY,
          armSpan: curSpan,
        });
      } else {
        this._calibStable = false;
      }
      this._leanX = 0.0;
      this._moveZ = 0.0;
      this._isCrouching = false;
      return;
    }

    if (this._baselineNoseX === null) this._baselineNoseX = nose[0];
    if (this._baselineNoseY === null) this._baselineNoseY = nose[1];
    if (this._baselineTorsoX === null) this._baselineTorsoX = torsoMidX;
    if (this._baselineKneeY === null && kneeY !== null) this._baselineKneeY = kneeY;

    // Track if BOTH torso and head are stationary; after 2.8s of stillness,
    // smoothly recenter both baselines so angled posture never causes constant drift.
    const torsoVel = this._prevTorsoMidX !== null ? Math.abs(torsoMidX - this._prevTorsoMidX) / dt : 0.0;
    const noseVel = this._prevNoseX !== null ? Math.abs(nose[0] - this._prevNoseX) / dt : 0.0;
    this._prevTorsoMidX = torsoMidX;
    this._prevNoseX = nose[0];
    if (torsoVel < 0.025 && noseVel < 0.028) {
      this._stillTimer += dt;
    } else {
      this._stillTimer = 0.0;
    }

    const sw = Math.max(0.15, this._baselineShoulderWidth);
    const crouchThresh = Math.max(0.05, sw * 0.36 * (this._seatMode ? 0.70 : 1.0));
    this._isCrouching = (nose[1] - this._baselineNoseY) > crouchThresh;

    // Responsive head-tilt + torso/hip lateral movement
    const torsoShift = torsoMidX - this._baselineTorsoX;
    const headShift = (nose[0] - this._baselineNoseX) * (this._seatMode ? 1.0 : 0.85);
    const primaryShift = Math.abs(headShift) > Math.abs(torsoShift) ? headShift : torsoShift;
    const normLean = primaryShift / sw;
    const deadzone = this._seatMode ? 0.16 : 0.18;
    let targetLean = 0.0;
    if (Math.abs(normLean) <= deadzone) {
      targetLean = 0.0;
      if (Math.abs(normLean) < deadzone * 0.45) {
        this._baselineTorsoX = 0.994 * this._baselineTorsoX + 0.006 * torsoMidX;
        this._baselineNoseX = 0.994 * this._baselineNoseX + 0.006 * nose[0];
      }
    } else if (this._stillTimer >= 2.8) {
      const k = 1.0 - Math.exp(-3.5 * dt);
      this._baselineTorsoX += (torsoMidX - this._baselineTorsoX) * k;
      this._baselineNoseX += (nose[0] - this._baselineNoseX) * k;
      targetLean = 0.0;
    } else {
      const sign = normLean > 0 ? 1 : -1;
      const excess = Math.abs(normLean) - deadzone;
      const range = this._seatMode ? 0.28 : 0.35;
      targetLean = sign * Math.min(1.0, excess / range);
    }
    if (targetLean === 0.0) {
      this._leanX = Math.abs(this._leanX) < 0.06 ? 0.0 : this._leanX * 0.55;
    } else {
      this._leanX = this._leanX * 0.55 + targetLean * 0.45;
    }

    // Leg-driven forward/back movement (Standing Mode only, zero backward drift from shoulder rotation)
    let targetMoveZ = 0.0;
    if (!this._seatMode && this._stillTimer < 1.2) {
      if (sm.left_knee && sm.right_knee && this._baselineKneeY !== null) {
        const minKneeY = Math.min(sm.left_knee[1], sm.right_knee[1]);
        if ((this._baselineKneeY - minKneeY) > sw * 0.26) {
          targetMoveZ = 0.85;
        }
      }
      // Require BOTH shoulderW AND torsoH to change together (prevents boxing-stance shoulder turn from walking backward)
      const wRatio = (shoulderW - this._baselineShoulderWidth) / sw;
      const hRatio = (torsoH - this._baselineTorsoHeight) / Math.max(0.14, this._baselineTorsoHeight);
      if (wRatio > 0.20 && hRatio > 0.14) {
        targetMoveZ = Math.max(targetMoveZ, Math.min(1.0, (wRatio - 0.20) / 0.25));
      } else if (wRatio < -0.24 && hRatio < -0.18) {
        targetMoveZ = -Math.min(1.0, (Math.abs(wRatio) - 0.24) / 0.25);
      }
    } else if (this._stillTimer >= 1.5) {
      const k = 1.0 - Math.exp(-2.5 * dt);
      this._baselineShoulderWidth += (Math.max(0.10, shoulderW) - this._baselineShoulderWidth) * k;
      this._baselineTorsoHeight += (torsoH - this._baselineTorsoHeight) * k;
      if (kneeY !== null && this._baselineKneeY !== null) {
        this._baselineKneeY += (kneeY - this._baselineKneeY) * k;
      }
      targetMoveZ = 0.0;
    }
    this._moveZ = targetMoveZ === 0.0 ? (Math.abs(this._moveZ) < 0.05 ? 0.0 : this._moveZ * 0.55) : (this._moveZ * 0.5 + targetMoveZ * 0.5);

    this._isGuarding = dist2d(lWr, nose) < config.GUARD_NOSE_DIST && dist2d(rWr, nose) < config.GUARD_NOSE_DIST;

    const lAngle = computeAngleDeg(lSh, lEl, lWr);
    const rAngle = computeAngleDeg(rSh, rEl, rWr);
    this._leftElbowAngle = lAngle;
    this._rightElbowAngle = rAngle;

    this._leftAngleHist.push([now, lAngle]);
    this._rightAngleHist.push([now, rAngle]);
    this._leftWristHist.push([now, lWr[0], lWr[1], this._smoothedZ.left_wrist ?? 0.0]);
    this._rightWristHist.push([now, rWr[0], rWr[1], this._smoothedZ.right_wrist ?? 0.0]);
    if (this._leftAngleHist.length > 20) this._leftAngleHist.shift();
    if (this._rightAngleHist.length > 20) this._rightAngleHist.shift();
    if (this._leftWristHist.length > 15) this._leftWristHist.shift();
    if (this._rightWristHist.length > 15) this._rightWristHist.shift();

    if (curSpan > 0.1) this._armSpan = 0.92 * this._armSpan + 0.08 * curSpan;

    // Hollow Purple hold (0.8s): ONLY ONE arm lifted up above nose/head
    const lRaised = lWr[1] < nose[1] - 0.05;
    const rRaised = rWr[1] < nose[1] - 0.05;
    const oneArmRaised = (lRaised !== rRaised);
    if (oneArmRaised && !this._isGuarding) {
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

    // Domain Expansion hold (0.8s): BOTH arms lifted up above nose/head
    const handsHigh = lRaised && rRaised && dist2d(lWr, rWr) >= 0.12;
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
      // Double-hand thrust -> Black Flash
      if (lAngle >= 132.0 && rAngle >= 132.0 && this._leftWristHist.length >= 3 && this._rightWristHist.length >= 3) {
        const [lt0, lx0, ly0] = this._leftWristHist[this._leftWristHist.length - 3];
        const [lt1, lx1, ly1] = this._leftWristHist[this._leftWristHist.length - 1];
        const [rt0, rx0, ry0] = this._rightWristHist[this._rightWristHist.length - 3];
        const [rt1, rx1, ry1] = this._rightWristHist[this._rightWristHist.length - 1];
        const lSpd = Math.hypot(lx1 - lx0, ly1 - ly0) / Math.max(1e-3, lt1 - lt0);
        const rSpd = Math.hypot(rx1 - rx0, ry1 - ry0) / Math.max(1e-3, rt1 - rt0);
        const lWasBent = this._leftAngleHist.some(([t, a]) => now - t <= 0.35 && a < 120.0);
        const rWasBent = this._rightAngleHist.some(([t, a]) => now - t <= 0.35 && a < 120.0);
        if (lWasBent && rWasBent && lSpd >= config.JAB_VEL_THRESHOLD * 0.85 * spanScale && rSpd >= config.JAB_VEL_THRESHOLD * 0.85 * spanScale) {
          this._moveQueue.push("DOUBLE_THRUST");
          this._lastSpecialTime = now;
          return;
        }
      }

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
    this._classifyHand("left", lAngle, this._leftAngleHist, this._leftWristHist, this._smoothedZ.left_shoulder ?? 0.0, spanScale, now);
    this._classifyHand("right", rAngle, this._rightAngleHist, this._rightWristHist, this._smoothedZ.right_shoulder ?? 0.0, spanScale, now);
  }

  _classifyHand(side, curAngle, angleHist, wristHist, shoulderZ, spanScale, now) {
    if (now - this._lastStrikeTime[side] < config.STRIKE_COOLDOWN || wristHist.length < 3) return;
    const [t0, x0, y0, z0 = 0.0] = wristHist[wristHist.length - 3];
    const [t1, x1, y1, z1 = 0.0] = wristHist[wristHist.length - 1];
    const hdt = Math.max(1e-3, t1 - t0);
    const vx = (x1 - x0) / hdt;
    const vy = (y1 - y0) / hdt;
    const vz = (z1 - z0) / hdt;
    const speed = Math.hypot(vx, vy);
    const zExtend = z1 - shoulderZ;
    const wasBent = angleHist.some(([t, a]) => now - t <= 0.30 && a < 118.0);

    if (vy < -config.UPPER_VEL_THRESHOLD * spanScale && curAngle < 135.0) {
      this._moveQueue.push("U");
      this._lastStrikeTime[side] = now;
    } else if (
      (curAngle >= config.ELBOW_EXTEND_MIN_ANGLE && wasBent && speed >= config.JAB_VEL_THRESHOLD * spanScale)
      || (wasBent && vz <= -0.72 * spanScale && zExtend <= -0.22)
    ) {
      this._moveQueue.push(side === "left" ? "L" : "R");
      this._lastStrikeTime[side] = now;
    } else if (curAngle <= config.ELBOW_HOOK_MAX_ANGLE && Math.abs(vx) >= config.HOOK_VEL_THRESHOLD * spanScale) {
      this._moveQueue.push(side === "left" ? "H_L" : "H_R");
      this._lastStrikeTime[side] = now;
    }
  }
}
