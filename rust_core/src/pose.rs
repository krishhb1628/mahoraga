use std::collections::VecDeque;

pub const NUM_JOINTS: usize = 13;

// Joint indices matching JS LANDMARK_IDX order
pub const J_NOSE: usize = 0;
pub const J_L_SHOULDER: usize = 1;
pub const J_R_SHOULDER: usize = 2;
pub const J_L_ELBOW: usize = 3;
pub const J_R_ELBOW: usize = 4;
pub const J_L_WRIST: usize = 5;
pub const J_R_WRIST: usize = 6;
pub const J_L_HIP: usize = 7;
pub const J_R_HIP: usize = 8;
pub const J_L_KNEE: usize = 9;
pub const J_R_KNEE: usize = 10;
pub const J_L_FOOT: usize = 11;
pub const J_R_FOOT: usize = 12;

// Emitted move codes
pub const CODE_L: u8 = 1;
pub const CODE_R: u8 = 2;
pub const CODE_HL: u8 = 3;
pub const CODE_HR: u8 = 4;
pub const CODE_U: u8 = 5;
pub const CODE_PURPLE_HOLD: u8 = 6;
pub const CODE_DOMAIN_HOLD: u8 = 7;
pub const CODE_DOUBLE_THRUST: u8 = 8;
pub const CODE_CLEAVE_GESTURE: u8 = 9;

// Thresholds synced with config.js
const JAB_VEL_THRESHOLD: f32 = 0.82;
const HOOK_VEL_THRESHOLD: f32 = 0.95;
const UPPER_VEL_THRESHOLD: f32 = 0.92;
const ELBOW_EXTEND_MIN_ANGLE: f32 = 136.0;
const ELBOW_HOOK_MAX_ANGLE: f32 = 128.0;
const STRIKE_COOLDOWN: f32 = 0.24;
const GUARD_NOSE_DIST: f32 = 0.22;
const GESTURE_HOLD_TIME: f32 = 0.80;

#[inline]
pub fn dist2d(a: [f32; 2], b: [f32; 2]) -> f32 {
    let dx = a[0] - b[0];
    let dy = a[1] - b[1];
    (dx * dx + dy * dy).sqrt()
}

#[inline]
pub fn compute_angle_deg(a: [f32; 2], b: [f32; 2], c: [f32; 2]) -> f32 {
    let bax = a[0] - b[0];
    let bay = a[1] - b[1];
    let bcx = c[0] - b[0];
    let bcy = c[1] - b[1];
    let m1 = (bax * bax + bay * bay).sqrt();
    let m2 = (bcx * bcx + bcy * bcy).sqrt();
    if m1 < 1e-6 || m2 < 1e-6 {
        return 180.0;
    }
    let cos = ((bax * bcx + bay * bcy) / (m1 * m2)).clamp(-1.0, 1.0);
    cos.acos().to_degrees()
}

#[derive(Clone, Copy, Default)]
struct CalibSample {
    nose_x: f32,
    nose_y: f32,
    torso_x: f32,
    shoulder_w: f32,
    torso_h: f32,
    knee_y: Option<f32>,
    arm_span: f32,
}

pub struct PoseProcessor {
    pub has_joint: [bool; NUM_JOINTS],
    pub smoothed: [[f32; 3]; NUM_JOINTS],
    pub pose_detected: bool,
    pub seat_mode: bool,

    pub baseline_nose_x: Option<f32>,
    pub baseline_nose_y: Option<f32>,
    pub baseline_torso_x: Option<f32>,
    pub baseline_knee_y: Option<f32>,
    pub baseline_shoulder_w: f32,
    pub baseline_torso_h: f32,
    pub arm_span: f32,

    pub body_marked: bool,
    pub calib_collecting: bool,
    pub calib_stable: bool,
    calib_samples: Vec<CalibSample>,
    calib_target: usize,
    calib_last_torso: Option<[f32; 2]>,

    pub is_guarding: bool,
    pub is_crouching: bool,
    pub lean_x: f32,
    pub move_z: f32,
    pub left_elbow_angle: f32,
    pub right_elbow_angle: f32,
    pub purple_hold_timer: f32,
    pub domain_hold_timer: f32,
    pub both_hands_raised: bool,

    prev_torso_mid_x: Option<f32>,
    prev_nose_x: Option<f32>,
    still_timer: f32,
    prev_time: f32,

    left_angle_hist: VecDeque<(f32, f32)>,
    right_angle_hist: VecDeque<(f32, f32)>,
    left_wrist_hist: VecDeque<(f32, f32, f32, f32)>,
    right_wrist_hist: VecDeque<(f32, f32, f32, f32)>,
    last_strike_time: [f32; 2],
    last_special_time: f32,
    pub move_queue: Vec<u8>,
}

impl Default for PoseProcessor {
    fn default() -> Self {
        Self::new()
    }
}

impl PoseProcessor {
    pub fn new() -> Self {
        Self {
            has_joint: [false; NUM_JOINTS],
            smoothed: [[0.0; 3]; NUM_JOINTS],
            pose_detected: false,
            seat_mode: false,
            baseline_nose_x: None,
            baseline_nose_y: None,
            baseline_torso_x: None,
            baseline_knee_y: None,
            baseline_shoulder_w: 0.22,
            baseline_torso_h: 0.28,
            arm_span: 0.25,
            body_marked: false,
            calib_collecting: false,
            calib_stable: false,
            calib_samples: Vec::with_capacity(48),
            calib_target: 36,
            calib_last_torso: None,
            is_guarding: false,
            is_crouching: false,
            lean_x: 0.0,
            move_z: 0.0,
            left_elbow_angle: 150.0,
            right_elbow_angle: 150.0,
            purple_hold_timer: 0.0,
            domain_hold_timer: 0.0,
            both_hands_raised: false,
            prev_torso_mid_x: None,
            prev_nose_x: None,
            still_timer: 0.0,
            prev_time: 0.0,
            left_angle_hist: VecDeque::with_capacity(20),
            right_angle_hist: VecDeque::with_capacity(20),
            left_wrist_hist: VecDeque::with_capacity(15),
            right_wrist_hist: VecDeque::with_capacity(15),
            last_strike_time: [0.0; 2],
            last_special_time: 0.0,
            move_queue: Vec::new(),
        }
    }

    pub fn begin_body_mark(&mut self) {
        self.body_marked = false;
        self.calib_collecting = true;
        self.calib_samples.clear();
        self.calib_last_torso = None;
        self.calib_stable = false;
        self.lean_x = 0.0;
        self.move_z = 0.0;
        self.is_crouching = false;
    }

    pub fn finalize_body_mark(&mut self) -> bool {
        self.calib_collecting = false;
        if self.calib_samples.is_empty() {
            if self.has_joint[J_NOSE] && self.has_joint[J_L_SHOULDER] && self.has_joint[J_R_SHOULDER] {
                let l_sh = self.smoothed[J_L_SHOULDER];
                let r_sh = self.smoothed[J_R_SHOULDER];
                self.baseline_nose_x = Some(self.smoothed[J_NOSE][0]);
                self.baseline_nose_y = Some(self.smoothed[J_NOSE][1]);
                self.baseline_torso_x = Some(0.5 * (l_sh[0] + r_sh[0]));
                self.baseline_shoulder_w = (l_sh[0] - r_sh[0]).abs().max(0.08);
            } else {
                return false;
            }
        } else {
            let n = self.calib_samples.len() as f32;
            self.baseline_nose_x = Some(self.calib_samples.iter().map(|s| s.nose_x).sum::<f32>() / n);
            self.baseline_nose_y = Some(self.calib_samples.iter().map(|s| s.nose_y).sum::<f32>() / n);
            self.baseline_torso_x = Some(self.calib_samples.iter().map(|s| s.torso_x).sum::<f32>() / n);
            self.baseline_shoulder_w =
                (self.calib_samples.iter().map(|s| s.shoulder_w).sum::<f32>() / n).max(0.08);
            self.baseline_torso_h =
                (self.calib_samples.iter().map(|s| s.torso_h).sum::<f32>() / n).max(0.10);
            self.arm_span =
                (self.calib_samples.iter().map(|s| s.arm_span).sum::<f32>() / n).max(0.15);
            let knees: Vec<f32> = self.calib_samples.iter().filter_map(|s| s.knee_y).collect();
            if !knees.is_empty() {
                self.baseline_knee_y = Some(knees.iter().sum::<f32>() / knees.len() as f32);
            }
        }
        self.body_marked = true;
        self.lean_x = 0.0;
        self.move_z = 0.0;
        self.still_timer = 0.0;
        self.calib_samples.clear();
        true
    }

    pub fn calib_progress(&self) -> f32 {
        (self.calib_samples.len() as f32 / self.calib_target as f32).min(1.0)
    }

    pub fn recenter_neutral(&mut self) {
        if self.has_joint[J_NOSE] && self.has_joint[J_L_SHOULDER] && self.has_joint[J_R_SHOULDER] {
            let l_sh = self.smoothed[J_L_SHOULDER];
            let r_sh = self.smoothed[J_R_SHOULDER];
            self.baseline_nose_x = Some(self.smoothed[J_NOSE][0]);
            self.baseline_nose_y = Some(self.smoothed[J_NOSE][1]);
            self.baseline_torso_x = Some(0.5 * (l_sh[0] + r_sh[0]));
            self.baseline_shoulder_w = (l_sh[0] - r_sh[0]).abs().max(0.08);
            if self.has_joint[J_L_KNEE] && self.has_joint[J_R_KNEE] {
                self.baseline_knee_y = Some(
                    0.5 * (self.smoothed[J_L_KNEE][1] + self.smoothed[J_R_KNEE][1]),
                );
            }
            self.lean_x = 0.0;
            self.move_z = 0.0;
            self.still_timer = 0.0;
        }
    }

    /// Raw landmarks: 13 * 4 floats = [x, y, z, vis] (already unmirrored MediaPipe coords; we mirror X here)
    pub fn process_landmarks(&mut self, raw: &[[f32; 4]; NUM_JOINTS], now: f32) {
        let mut cand_ok = [false; NUM_JOINTS];
        let mut cand = [[0.0f32; 4]; NUM_JOINTS];

        for i in 0..NUM_JOINTS {
            let [rx, ry, rz, vis] = raw[i];
            if !rx.is_finite() || !ry.is_finite() {
                continue;
            }
            if vis < 0.42 && self.has_joint[i] {
                continue;
            }
            cand_ok[i] = true;
            cand[i] = [1.0 - rx, ry, rz, vis];
        }

        // Swap & occlusion-collapse guard for L/R wrists and elbows
        for (l_idx, r_idx) in [(J_L_WRIST, J_R_WRIST), (J_L_ELBOW, J_R_ELBOW)] {
            if cand_ok[l_idx] && cand_ok[r_idx] && self.has_joint[l_idx] && self.has_joint[r_idx] {
                let p_l = [self.smoothed[l_idx][0], self.smoothed[l_idx][1]];
                let p_r = [self.smoothed[r_idx][0], self.smoothed[r_idx][1]];
                if dist2d(p_l, p_r) > 0.12 {
                    let c_l = [cand[l_idx][0], cand[l_idx][1]];
                    let c_r = [cand[r_idx][0], cand[r_idx][1]];
                    let same_cost = dist2d(c_l, p_l) + dist2d(c_r, p_r);
                    let swap_cost = dist2d(c_l, p_r) + dist2d(c_r, p_l);
                    if swap_cost < same_cost * 0.65 {
                        cand_ok[l_idx] = false;
                        cand_ok[r_idx] = false;
                        continue;
                    }
                }
            }
            if cand_ok[l_idx] && self.has_joint[l_idx] {
                let c_l = [cand[l_idx][0], cand[l_idx][1]];
                let p_l = [self.smoothed[l_idx][0], self.smoothed[l_idx][1]];
                let teleport = dist2d(c_l, p_l) > 0.32 && cand[l_idx][3] < 0.78;
                let collapse = self.has_joint[r_idx]
                    && dist2d(c_l, [self.smoothed[r_idx][0], self.smoothed[r_idx][1]]) < 0.045
                    && cand[l_idx][3] < 0.72;
                if teleport || collapse {
                    cand_ok[l_idx] = false;
                }
            }
            if cand_ok[r_idx] && self.has_joint[r_idx] {
                let c_r = [cand[r_idx][0], cand[r_idx][1]];
                let p_r = [self.smoothed[r_idx][0], self.smoothed[r_idx][1]];
                let teleport = dist2d(c_r, p_r) > 0.32 && cand[r_idx][3] < 0.78;
                let collapse = self.has_joint[l_idx]
                    && dist2d(c_r, [self.smoothed[l_idx][0], self.smoothed[l_idx][1]]) < 0.045
                    && cand[r_idx][3] < 0.72;
                if teleport || collapse {
                    cand_ok[r_idx] = false;
                }
            }
        }

        for i in 0..NUM_JOINTS {
            if !cand_ok[i] {
                continue;
            }
            let [mx, my, mz, _] = cand[i];
            if self.has_joint[i] {
                let delta = dist2d([mx, my], [self.smoothed[i][0], self.smoothed[i][1]]);
                let alpha = if delta < 0.012 {
                    0.18
                } else if delta < 0.03 {
                    0.38
                } else {
                    0.62
                };
                self.smoothed[i][0] = self.smoothed[i][0] * (1.0 - alpha) + mx * alpha;
                self.smoothed[i][1] = self.smoothed[i][1] * (1.0 - alpha) + my * alpha;
                self.smoothed[i][2] = self.smoothed[i][2] * (1.0 - alpha) + mz * alpha;
            } else {
                self.has_joint[i] = true;
                self.smoothed[i] = [mx, my, mz];
            }
        }

        let core_ok = (0..=6).all(|i| self.has_joint[i]);
        self.pose_detected = core_ok;
        if !core_ok {
            self.calib_stable = false;
            return;
        }

        let dt = if self.prev_time > 0.0 {
            (now - self.prev_time).max(1e-3)
        } else {
            1.0 / 60.0
        };
        self.prev_time = now;

        let nose = [self.smoothed[J_NOSE][0], self.smoothed[J_NOSE][1]];
        let l_sh = [self.smoothed[J_L_SHOULDER][0], self.smoothed[J_L_SHOULDER][1]];
        let r_sh = [self.smoothed[J_R_SHOULDER][0], self.smoothed[J_R_SHOULDER][1]];
        let l_el = [self.smoothed[J_L_ELBOW][0], self.smoothed[J_L_ELBOW][1]];
        let r_el = [self.smoothed[J_R_ELBOW][0], self.smoothed[J_R_ELBOW][1]];
        let l_wr = [self.smoothed[J_L_WRIST][0], self.smoothed[J_L_WRIST][1]];
        let r_wr = [self.smoothed[J_R_WRIST][0], self.smoothed[J_R_WRIST][1]];

        let torso_mid_x = 0.5 * (l_sh[0] + r_sh[0]);
        let shoulder_y = 0.5 * (l_sh[1] + r_sh[1]);
        let shoulder_w = (l_sh[0] - r_sh[0]).abs().max(0.08);
        let cur_span = dist2d(l_sh, l_wr).max(dist2d(r_sh, r_wr));
        let hip_y = if self.has_joint[J_L_HIP] && self.has_joint[J_R_HIP] {
            0.5 * (self.smoothed[J_L_HIP][1] + self.smoothed[J_R_HIP][1])
        } else {
            shoulder_y + 0.28
        };
        let torso_h = (hip_y - shoulder_y).max(0.10);
        let knee_y = if self.has_joint[J_L_KNEE] && self.has_joint[J_R_KNEE] {
            Some(0.5 * (self.smoothed[J_L_KNEE][1] + self.smoothed[J_R_KNEE][1]))
        } else {
            None
        };

        if self.calib_collecting {
            let delta = self
                .calib_last_torso
                .map(|p| dist2d([torso_mid_x, nose[1]], p))
                .unwrap_or(0.0);
            self.calib_last_torso = Some([torso_mid_x, nose[1]]);
            if delta < 0.012 {
                self.calib_stable = true;
                self.calib_samples.push(CalibSample {
                    nose_x: nose[0],
                    nose_y: nose[1],
                    torso_x: torso_mid_x,
                    shoulder_w,
                    torso_h,
                    knee_y,
                    arm_span: cur_span,
                });
            } else {
                self.calib_stable = false;
            }
            self.lean_x = 0.0;
            self.move_z = 0.0;
            self.is_crouching = false;
            return;
        }

        if self.baseline_nose_x.is_none() {
            self.baseline_nose_x = Some(nose[0]);
        }
        if self.baseline_nose_y.is_none() {
            self.baseline_nose_y = Some(nose[1]);
        }
        if self.baseline_torso_x.is_none() {
            self.baseline_torso_x = Some(torso_mid_x);
        }
        if self.baseline_knee_y.is_none() && knee_y.is_some() {
            self.baseline_knee_y = knee_y;
        }

        let torso_vel = self
            .prev_torso_mid_x
            .map(|p| (torso_mid_x - p).abs() / dt)
            .unwrap_or(0.0);
        let nose_vel = self
            .prev_nose_x
            .map(|p| (nose[0] - p).abs() / dt)
            .unwrap_or(0.0);
        self.prev_torso_mid_x = Some(torso_mid_x);
        self.prev_nose_x = Some(nose[0]);
        if torso_vel < 0.025 && nose_vel < 0.028 {
            self.still_timer += dt;
        } else {
            self.still_timer = 0.0;
        }
        if self.still_timer >= 2.8 {
            let b_tx = self.baseline_torso_x.unwrap_or(torso_mid_x);
            let b_nx = self.baseline_nose_x.unwrap_or(nose[0]);
            self.baseline_torso_x = Some(b_tx * 0.94 + torso_mid_x * 0.06);
            self.baseline_nose_x = Some(b_nx * 0.94 + nose[0] * 0.06);
        }

        let sw = self.baseline_shoulder_w.max(0.08);
        let b_ny = self.baseline_nose_y.unwrap_or(nose[1]);
        let crouch_thresh = (sw * 0.36 * if self.seat_mode { 0.70 } else { 1.0 }).max(0.05);
        self.is_crouching = (nose[1] - b_ny) > crouch_thresh;

        let b_nx = self.baseline_nose_x.unwrap_or(nose[0]);
        let b_tx = self.baseline_torso_x.unwrap_or(torso_mid_x);
        let head_shift = (nose[0] - b_nx) * if self.seat_mode { 1.0 } else { 0.85 };
        let torso_shift = torso_mid_x - b_tx;
        let combined_shift = (head_shift * 0.65 + torso_shift * 0.35) / sw;
        let deadzone = if self.seat_mode { 0.16 } else { 0.18 };
        if combined_shift.abs() < deadzone {
            self.lean_x = if self.lean_x.abs() < 0.06 {
                0.0
            } else {
                self.lean_x * 0.55
            };
        } else {
            let sign = if combined_shift > 0.0 { 1.0 } else { -1.0 };
            let range = if self.seat_mode { 0.28 } else { 0.35 };
            let raw_lean = ((combined_shift.abs() - deadzone) / range).min(1.0) * sign;
            let target_lean = if raw_lean.abs() < 0.15 { 0.0 } else { raw_lean };
            self.lean_x = if target_lean == 0.0 {
                if self.lean_x.abs() < 0.06 {
                    0.0
                } else {
                    self.lean_x * 0.55
                }
            } else {
                self.lean_x * 0.55 + target_lean * 0.45
            };
        }

        let mut target_move_z = 0.0f32;
        if !self.seat_mode && self.still_timer < 1.2 {
            if let (Some(ky), Some(b_ky)) = (knee_y, self.baseline_knee_y) {
                let knee_lift = b_ky - ky;
                if knee_lift > 0.035 {
                    target_move_z = 0.85;
                }
            }
            let w_ratio = (shoulder_w - self.baseline_shoulder_w) / self.baseline_shoulder_w.max(0.08);
            let h_ratio = (torso_h - self.baseline_torso_h) / self.baseline_torso_h.max(0.10);
            if w_ratio > 0.20 && h_ratio > -0.10 {
                target_move_z = target_move_z.max(((w_ratio - 0.20) / 0.25).min(1.0));
            } else if w_ratio < -0.24 {
                target_move_z = -((w_ratio.abs() - 0.24) / 0.25).min(1.0);
            }
            if target_move_z != 0.0 {
                if self.still_timer > 0.9 {
                    target_move_z = 0.0;
                } else if self.still_timer > 0.6 {
                    target_move_z *= (0.9 - self.still_timer) / 0.3;
                }
            }
        }
        self.move_z = if target_move_z == 0.0 {
            if self.move_z.abs() < 0.05 {
                0.0
            } else {
                self.move_z * 0.55
            }
        } else {
            self.move_z * 0.5 + target_move_z * 0.5
        };

        self.is_guarding =
            dist2d(l_wr, nose) < GUARD_NOSE_DIST && dist2d(r_wr, nose) < GUARD_NOSE_DIST;

        let l_angle = compute_angle_deg(l_sh, l_el, l_wr);
        let r_angle = compute_angle_deg(r_sh, r_el, r_wr);
        self.left_elbow_angle = l_angle;
        self.right_elbow_angle = r_angle;

        if self.left_angle_hist.len() == 20 {
            self.left_angle_hist.pop_front();
        }
        self.left_angle_hist.push_back((now, l_angle));
        if self.right_angle_hist.len() == 20 {
            self.right_angle_hist.pop_front();
        }
        self.right_angle_hist.push_back((now, r_angle));

        if self.left_wrist_hist.len() == 15 {
            self.left_wrist_hist.pop_front();
        }
        self.left_wrist_hist
            .push_back((now, l_wr[0], l_wr[1], self.smoothed[J_L_WRIST][2]));
        if self.right_wrist_hist.len() == 15 {
            self.right_wrist_hist.pop_front();
        }
        self.right_wrist_hist
            .push_back((now, r_wr[0], r_wr[1], self.smoothed[J_R_WRIST][2]));

        if cur_span > 0.1 {
            self.arm_span = 0.92 * self.arm_span + 0.08 * cur_span;
        }

        // Hollow Purple (1 arm up 0.8s)
        let l_raised = l_wr[1] < nose[1] - 0.05;
        let r_raised = r_wr[1] < nose[1] - 0.05;
        if (l_raised ^ r_raised) && !self.is_guarding {
            self.purple_hold_timer += dt;
            if self.purple_hold_timer >= GESTURE_HOLD_TIME {
                self.purple_hold_timer = 0.0;
                if now - self.last_special_time >= 1.5 {
                    self.move_queue.push(CODE_PURPLE_HOLD);
                    self.last_special_time = now;
                }
            }
        } else {
            self.purple_hold_timer = (self.purple_hold_timer - dt * 2.0).max(0.0);
        }

        // Domain Expansion (both arms high 0.8s)
        let hands_high = l_raised && r_raised && dist2d(l_wr, r_wr) >= 0.12;
        self.both_hands_raised = l_wr[1] < nose[1] - 0.02 && r_wr[1] < nose[1] - 0.02;
        if hands_high {
            self.domain_hold_timer += dt;
            if self.domain_hold_timer >= GESTURE_HOLD_TIME {
                self.domain_hold_timer = 0.0;
                if now - self.last_special_time >= 1.5 {
                    self.move_queue.push(CODE_DOMAIN_HOLD);
                    self.last_special_time = now;
                }
            }
        } else {
            self.domain_hold_timer = (self.domain_hold_timer - dt * 2.0).max(0.0);
        }

        if self.is_guarding {
            return;
        }

        let span_scale = (self.arm_span / 0.25).clamp(0.7, 1.6);

        if now - self.last_special_time >= 0.90 {
            if l_angle >= 132.0
                && r_angle >= 132.0
                && self.left_wrist_hist.len() >= 3
                && self.right_wrist_hist.len() >= 3
            {
                let (lt0, lx0, ly0, _) = self.left_wrist_hist[self.left_wrist_hist.len() - 3];
                let (lt1, lx1, ly1, _) = self.left_wrist_hist[self.left_wrist_hist.len() - 1];
                let (rt0, rx0, ry0, _) = self.right_wrist_hist[self.right_wrist_hist.len() - 3];
                let (rt1, rx1, ry1, _) = self.right_wrist_hist[self.right_wrist_hist.len() - 1];
                let l_spd = dist2d([lx1, ly1], [lx0, ly0]) / (lt1 - lt0).max(1e-3);
                let r_spd = dist2d([rx1, ry1], [rx0, ry0]) / (rt1 - rt0).max(1e-3);
                let l_bent = self.left_angle_hist.iter().any(|&(t, a)| now - t <= 0.35 && a < 120.0);
                let r_bent = self.right_angle_hist.iter().any(|&(t, a)| now - t <= 0.35 && a < 120.0);
                if l_bent
                    && r_bent
                    && l_spd >= JAB_VEL_THRESHOLD * 0.85 * span_scale
                    && r_spd >= JAB_VEL_THRESHOLD * 0.85 * span_scale
                {
                    self.move_queue.push(CODE_DOUBLE_THRUST);
                    self.last_special_time = now;
                    return;
                }
            }

            for (ang, hist) in [(l_angle, &self.left_wrist_hist), (r_angle, &self.right_wrist_hist)] {
                if ang > 125.0 && hist.len() >= 3 {
                    let (t0, x0, y0, _) = hist[hist.len() - 3];
                    let (t1, x1, y1, _) = hist[hist.len() - 1];
                    let hdt = (t1 - t0).max(1e-3);
                    let vx = (x1 - x0).abs() / hdt;
                    let vy = (y1 - y0).abs() / hdt;
                    if vx > 1.35 * span_scale && vy < 0.65 * vx {
                        self.move_queue.push(CODE_CLEAVE_GESTURE);
                        self.last_special_time = now;
                        return;
                    }
                }
            }
        }

        Self::classify_hand(
            0,
            l_angle,
            &self.left_angle_hist,
            &self.left_wrist_hist,
            self.smoothed[J_L_SHOULDER][2],
            span_scale,
            now,
            &mut self.last_strike_time,
            &mut self.move_queue,
        );
        Self::classify_hand(
            1,
            r_angle,
            &self.right_angle_hist,
            &self.right_wrist_hist,
            self.smoothed[J_R_SHOULDER][2],
            span_scale,
            now,
            &mut self.last_strike_time,
            &mut self.move_queue,
        );
    }

    #[allow(clippy::too_many_arguments)]
    fn classify_hand(
        side: usize,
        cur_angle: f32,
        angle_hist: &VecDeque<(f32, f32)>,
        wrist_hist: &VecDeque<(f32, f32, f32, f32)>,
        shoulder_z: f32,
        span_scale: f32,
        now: f32,
        last_strike_time: &mut [f32; 2],
        move_queue: &mut Vec<u8>,
    ) {
        if now - last_strike_time[side] < STRIKE_COOLDOWN || wrist_hist.len() < 3 {
            return;
        }
        let (t0, x0, y0, z0) = wrist_hist[wrist_hist.len() - 3];
        let (t1, x1, y1, z1) = wrist_hist[wrist_hist.len() - 1];
        let hdt = (t1 - t0).max(1e-3);
        let vx = (x1 - x0) / hdt;
        let vy = (y1 - y0) / hdt;
        let vz = (z1 - z0) / hdt;
        let speed = (vx * vx + vy * vy).sqrt();
        let z_extend = z1 - shoulder_z;
        let was_bent = angle_hist.iter().any(|&(t, a)| now - t <= 0.30 && a < 118.0);

        if vy < -UPPER_VEL_THRESHOLD * span_scale && cur_angle < 135.0 {
            move_queue.push(CODE_U);
            last_strike_time[side] = now;
        } else if cur_angle <= ELBOW_HOOK_MAX_ANGLE && vx.abs() >= HOOK_VEL_THRESHOLD * span_scale {
            move_queue.push(if side == 0 { CODE_HL } else { CODE_HR });
            last_strike_time[side] = now;
        } else if (cur_angle >= ELBOW_EXTEND_MIN_ANGLE
            && was_bent
            && speed >= JAB_VEL_THRESHOLD * span_scale)
            || (was_bent && vz <= -0.72 * span_scale && z_extend <= -0.22)
        {
            move_queue.push(if side == 0 { CODE_L } else { CODE_R });
            last_strike_time[side] = now;
        }
    }
}
