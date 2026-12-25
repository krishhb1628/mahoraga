pub mod adapter;
pub mod pose;
pub mod render_math;

use adapter::{MahoragaAdapter, NUM_MOVES, NUM_TECHS};
use pose::{PoseProcessor, NUM_JOINTS};
use render_math::{CameraBasis, Particle, ParticlePool, MAX_PARTICLES, PARTICLE_OUT_STRIDE};

struct CoreState {
    adapter: MahoragaAdapter,
    pose: PoseProcessor,
    particles: ParticlePool,
    camera: CameraBasis,
    // Shared linear-memory I/O buffers for zero-copy JS <-> Rust WASM exchange
    raw_landmarks_buf: [f32; NUM_JOINTS * 4],
    smoothed_out_buf: [f32; NUM_JOINTS * 3],
    state_out_buf: [f32; 32],
    particles_out_buf: Vec<f32>,
    banner_out_buf: [u8; 256],
    banner_len: usize,
    banner_reason: u8, // 0=none, 1=anti_turtle, 2=technique, 3=ngram, 4=resistance, 5=handedness
}

impl CoreState {
    fn new() -> Self {
        Self {
            adapter: MahoragaAdapter::new(),
            pose: PoseProcessor::new(),
            particles: ParticlePool::new(),
            camera: CameraBasis::default(),
            raw_landmarks_buf: [0.0; NUM_JOINTS * 4],
            smoothed_out_buf: [0.0; NUM_JOINTS * 3],
            state_out_buf: [0.0; 32],
            particles_out_buf: vec![0.0; MAX_PARTICLES * PARTICLE_OUT_STRIDE],
            banner_out_buf: [0; 256],
            banner_len: 0,
            banner_reason: 0,
        }
    }
}

static mut STATE: Option<CoreState> = None;

#[inline]
#[allow(static_mut_refs)]
unsafe fn st() -> &'static mut CoreState {
    if STATE.is_none() {
        STATE = Some(CoreState::new());
    }
    STATE.as_mut().unwrap_unchecked()
}

// ---------- Buffer Pointers ----------
#[no_mangle]
pub extern "C" fn get_raw_landmarks_ptr() -> *mut f32 {
    unsafe { st().raw_landmarks_buf.as_mut_ptr() }
}

#[no_mangle]
pub extern "C" fn get_smoothed_out_ptr() -> *const f32 {
    unsafe { st().smoothed_out_buf.as_ptr() }
}

#[no_mangle]
pub extern "C" fn get_state_out_ptr() -> *const f32 {
    unsafe { st().state_out_buf.as_ptr() }
}

#[no_mangle]
pub extern "C" fn get_banner_ptr() -> *const u8 {
    unsafe { st().banner_out_buf.as_ptr() }
}

#[no_mangle]
pub extern "C" fn get_banner_len() -> usize {
    unsafe { st().banner_len }
}

#[no_mangle]
pub extern "C" fn get_banner_reason() -> u8 {
    unsafe { st().banner_reason }
}

// ---------- Mahoraga Adapter Exports ----------
#[no_mangle]
pub extern "C" fn adapter_reset(clear_memory: u32) {
    unsafe { st().adapter.reset(clear_memory != 0) };
}

#[no_mangle]
pub extern "C" fn adapter_configure_level(max_res: f32, res_gain: f32) {
    unsafe { st().adapter.configure_level(max_res, res_gain) };
}

#[no_mangle]
pub extern "C" fn adapter_freeze_wheel(duration: f32) {
    unsafe { st().adapter.freeze_wheel(duration) };
}

#[no_mangle]
pub extern "C" fn adapter_strip_resistances() {
    unsafe { st().adapter.strip_resistances() };
}

#[no_mangle]
pub extern "C" fn adapter_update(dt: f32, is_guarding: u32) -> u32 {
    unsafe { if st().adapter.update(dt, is_guarding != 0) { 1 } else { 0 } }
}

#[no_mangle]
pub extern "C" fn adapter_register_strike(token: usize, base_damage: f32) -> f32 {
    unsafe {
        let s = st();
        let out = s.adapter.register_strike(token, base_damage);
        s.state_out_buf[0] = if out.parried { 1.0 } else { 0.0 };
        s.state_out_buf[1] = if out.immune { 1.0 } else { 0.0 };
        s.state_out_buf[2] = out.damage_dealt;
        s.state_out_buf[3] = out.resistance_applied;
        s.state_out_buf[4] = if out.counter_triggered { 1.0 } else { 0.0 };
        out.damage_dealt
    }
}

#[no_mangle]
pub extern "C" fn adapter_register_technique(tech_idx: usize, base_damage: f32) -> f32 {
    unsafe {
        let s = st();
        let out = s.adapter.register_technique(tech_idx, base_damage);
        s.state_out_buf[0] = if out.parried { 1.0 } else { 0.0 };
        s.state_out_buf[1] = if out.immune { 1.0 } else { 0.0 };
        s.state_out_buf[2] = out.damage_dealt;
        s.state_out_buf[3] = out.resistance_applied;
        s.state_out_buf[4] = if out.counter_triggered { 1.0 } else { 0.0 };
        out.damage_dealt
    }
}

#[no_mangle]
pub extern "C" fn adapter_pop_spin() -> u32 {
    unsafe {
        let s = st();
        if s.adapter.pending_spins.is_empty() {
            s.banner_len = 0;
            s.banner_reason = 0;
            return 0;
        }
        let spin = s.adapter.pending_spins.remove(0);
        let bytes = spin.banner.as_bytes();
        let n = bytes.len().min(s.banner_out_buf.len());
        s.banner_out_buf[..n].copy_from_slice(&bytes[..n]);
        s.banner_len = n;
        s.banner_reason = match spin.reason {
            "anti_turtle" => 1,
            "technique" => 2,
            "ngram" => 3,
            "resistance" => 4,
            "handedness" => 5,
            _ => 0,
        };
        1
    }
}

#[no_mangle]
pub extern "C" fn adapter_choose_attack(is_guarding: u32, dist: f32, roll: f32) -> u32 {
    unsafe {
        let (atk, arm) = st().adapter.choose_attack_strategy(is_guarding != 0, dist, roll);
        ((atk as u32) << 8) | (arm as u32)
    }
}

#[no_mangle]
pub extern "C" fn adapter_sync_state() {
    unsafe {
        let s = st();
        let a = &s.adapter;
        for i in 0..NUM_MOVES {
            s.state_out_buf[i] = a.move_resistance[i];
        }
        for i in 0..NUM_TECHS {
            s.state_out_buf[5 + i] = a.technique_resistance[i];
        }
        s.state_out_buf[9] = a.predicted_move.map(|m| m as f32).unwrap_or(-1.0);
        s.state_out_buf[10] = a.prediction_confidence;
        s.state_out_buf[11] = a.wheel_spins as f32;
        s.state_out_buf[12] = a.wheel_frozen_timer;
        s.state_out_buf[13] = a.left_hits as f32;
        s.state_out_buf[14] = a.right_hits as f32;
        s.state_out_buf[15] = if a.total_adaptation() { 1.0 } else { 0.0 };
        let (top_idx, top_val) = a.top_adapted_move();
        s.state_out_buf[16] = top_idx as f32;
        s.state_out_buf[17] = top_val;
        s.state_out_buf[18] = a.replicated_combo.len() as f32;
        for i in 0..3 {
            s.state_out_buf[19 + i] = a
                .replicated_combo
                .get(i)
                .map(|&m| m as f32)
                .unwrap_or(-1.0);
        }
    }
}

// ---------- Pose Processor Exports ----------
#[no_mangle]
pub extern "C" fn pose_set_seat_mode(enabled: u32) {
    unsafe { st().pose.seat_mode = enabled != 0 };
}

#[no_mangle]
pub extern "C" fn pose_begin_body_mark() {
    unsafe { st().pose.begin_body_mark() };
}

#[no_mangle]
pub extern "C" fn pose_finalize_body_mark() -> u32 {
    unsafe { if st().pose.finalize_body_mark() { 1 } else { 0 } }
}

#[no_mangle]
pub extern "C" fn pose_recenter_neutral() {
    unsafe { st().pose.recenter_neutral() };
}

#[no_mangle]
pub extern "C" fn pose_process_frame(now: f32) -> u32 {
    unsafe {
        let s = st();
        let mut raw = [[0.0f32; 4]; NUM_JOINTS];
        for i in 0..NUM_JOINTS {
            let base = i * 4;
            raw[i] = [
                s.raw_landmarks_buf[base],
                s.raw_landmarks_buf[base + 1],
                s.raw_landmarks_buf[base + 2],
                s.raw_landmarks_buf[base + 3],
            ];
        }
        s.pose.process_landmarks(&raw, now);
        for i in 0..NUM_JOINTS {
            let base = i * 3;
            if s.pose.has_joint[i] {
                s.smoothed_out_buf[base] = s.pose.smoothed[i][0];
                s.smoothed_out_buf[base + 1] = s.pose.smoothed[i][1];
                s.smoothed_out_buf[base + 2] = s.pose.smoothed[i][2];
            } else {
                s.smoothed_out_buf[base] = f32::NAN;
                s.smoothed_out_buf[base + 1] = f32::NAN;
                s.smoothed_out_buf[base + 2] = f32::NAN;
            }
        }
        s.state_out_buf[0] = if s.pose.pose_detected { 1.0 } else { 0.0 };
        s.state_out_buf[1] = if s.pose.is_guarding { 1.0 } else { 0.0 };
        s.state_out_buf[2] = if s.pose.is_crouching { 1.0 } else { 0.0 };
        s.state_out_buf[3] = s.pose.lean_x;
        s.state_out_buf[4] = s.pose.move_z;
        s.state_out_buf[5] = s.pose.left_elbow_angle;
        s.state_out_buf[6] = s.pose.right_elbow_angle;
        s.state_out_buf[7] = s.pose.purple_hold_timer;
        s.state_out_buf[8] = s.pose.domain_hold_timer;
        s.state_out_buf[9] = if s.pose.both_hands_raised { 1.0 } else { 0.0 };
        s.state_out_buf[10] = if s.pose.body_marked { 1.0 } else { 0.0 };
        s.state_out_buf[11] = s.pose.calib_progress();
        s.state_out_buf[12] = if s.pose.calib_stable { 1.0 } else { 0.0 };
        s.state_out_buf[13] = s.pose.baseline_shoulder_w;
        s.state_out_buf[14] = s.pose.baseline_nose_y.unwrap_or(0.5);
        s.pose.move_queue.len() as u32
    }
}

#[no_mangle]
pub extern "C" fn pose_pop_move() -> u8 {
    unsafe {
        let s = st();
        if s.pose.move_queue.is_empty() {
            0
        } else {
            s.pose.move_queue.remove(0)
        }
    }
}

// ---------- 3D Camera & Particle Pool Exports ----------
#[no_mangle]
pub extern "C" fn get_particles_out_ptr() -> *const f32 {
    unsafe { st().particles_out_buf.as_ptr() }
}

#[no_mangle]
pub extern "C" fn particles_clear() {
    unsafe { st().particles.particles.clear() };
}

#[no_mangle]
pub extern "C" fn particles_emit(
    x: f32,
    y: f32,
    z: f32,
    vx: f32,
    vy: f32,
    vz: f32,
    r: f32,
    g: f32,
    b: f32,
    radius: f32,
    life: f32,
    kind: u8,
    spin: f32,
) {
    unsafe {
        st().particles.emit(Particle {
            x,
            y,
            z,
            vx,
            vy,
            vz,
            r,
            g,
            b,
            radius,
            life,
            max_life: life,
            kind,
            spin,
        });
    }
}

#[no_mangle]
pub extern "C" fn particles_update(dt: f32) {
    unsafe { st().particles.update(dt) };
}

#[no_mangle]
#[allow(clippy::too_many_arguments)]
pub extern "C" fn particles_project(
    cam_x: f32,
    cam_y: f32,
    cam_z: f32,
    rx: f32,
    ry: f32,
    rz: f32,
    ux: f32,
    uy: f32,
    uz: f32,
    fx: f32,
    fy: f32,
    fz: f32,
    fov_scale: f32,
    half_w: f32,
    half_h: f32,
    shake_x: f32,
    shake_y: f32,
    near_plane: f32,
) -> usize {
    unsafe {
        let s = st();
        s.camera = CameraBasis {
            cam_pos: [cam_x, cam_y, cam_z],
            right: [rx, ry, rz],
            up: [ux, uy, uz],
            forward: [fx, fy, fz],
            fov_scale,
            half_w,
            half_h,
            shake_x,
            shake_y,
            near_plane,
        };
        s.particles.project_all(&s.camera, &mut s.particles_out_buf)
    }
}

#[cfg(test)]
mod tests {
    use super::adapter::*;
    use super::pose::*;

    #[test]
    fn ngram_predicts_and_parries_repeated_combo() {
        let mut ad = MahoragaAdapter::new();
        ad.configure_level(1.0, 0.20);

        // Repeat L -> R -> U three times
        for _ in 0..3 {
            ad.register_strike(MOVE_L, 12.0);
            ad.register_strike(MOVE_R, 14.0);
            ad.register_strike(MOVE_U, 18.0);
        }
        // Now after L -> R, Mahoraga should predict U and parry it
        ad.register_strike(MOVE_L, 12.0);
        ad.register_strike(MOVE_R, 14.0);
        assert_eq!(ad.predicted_move, Some(MOVE_U));
        let out = ad.register_strike(MOVE_U, 18.0);
        assert!(out.parried);
        assert_eq!(out.damage_dealt, 0.0);
    }

    #[test]
    fn hollow_purple_strips_resistances_and_rematch_resets() {
        let mut ad = MahoragaAdapter::new();
        for _ in 0..5 {
            ad.register_strike(MOVE_L, 12.0);
        }
        assert!(ad.move_resistance[MOVE_L] >= 0.99);
        assert!(ad.wheel_spins > 0);

        ad.strip_resistances();
        assert_eq!(ad.move_resistance[MOVE_L], 0.0);
        assert_eq!(ad.wheel_spins, 0);

        ad.register_strike(MOVE_R, 14.0);
        ad.reset(true);
        assert_eq!(ad.move_resistance[MOVE_R], 0.0);
        assert_eq!(ad.left_hits, 0);
        assert_eq!(ad.right_hits, 0);
    }

    #[test]
    fn anti_turtle_triggers_after_two_seconds_guarding() {
        let mut ad = MahoragaAdapter::new();
        let mut triggered = false;
        for _ in 0..25 {
            if ad.update(0.1, true) {
                triggered = true;
                break;
            }
        }
        assert!(triggered);
    }

    #[test]
    fn pose_swap_guard_rejects_crossed_wrists() {
        let mut p = PoseProcessor::new();
        let mut raw = [[0.5f32, 0.5, 0.0, 0.95]; NUM_JOINTS];
        raw[J_NOSE] = [0.50, 0.25, 0.0, 0.99];
        raw[J_L_SHOULDER] = [0.40, 0.42, 0.0, 0.99];
        raw[J_R_SHOULDER] = [0.60, 0.42, 0.0, 0.99];
        raw[J_L_ELBOW] = [0.35, 0.55, 0.0, 0.99];
        raw[J_R_ELBOW] = [0.65, 0.55, 0.0, 0.99];
        raw[J_L_WRIST] = [0.35, 0.45, 0.0, 0.99];
        raw[J_R_WRIST] = [0.65, 0.45, 0.0, 0.99];
        p.process_landmarks(&raw, 1.0);
        let prev_lw_x = p.smoothed[J_L_WRIST][0];
        let prev_rw_x = p.smoothed[J_R_WRIST][0];

        // Swap left and right wrists abruptly
        raw[J_L_WRIST] = [0.65, 0.45, 0.0, 0.60];
        raw[J_R_WRIST] = [0.35, 0.45, 0.0, 0.60];
        p.process_landmarks(&raw, 1.03);
        assert!((p.smoothed[J_L_WRIST][0] - prev_lw_x).abs() < 1e-4);
        assert!((p.smoothed[J_R_WRIST][0] - prev_rw_x).abs() < 1e-4);
    }

    #[test]
    fn pose_z_thrust_detects_straight_camera_punch() {
        let mut p = PoseProcessor::new();
        let mut raw = [[0.5f32, 0.5, 0.0, 0.95]; NUM_JOINTS];
        raw[J_NOSE] = [0.50, 0.25, 0.0, 0.99];
        raw[J_L_SHOULDER] = [0.40, 0.42, 0.0, 0.99];
        raw[J_R_SHOULDER] = [0.60, 0.42, 0.0, 0.99];
        raw[J_L_ELBOW] = [0.38, 0.58, 0.0, 0.99];
        raw[J_R_ELBOW] = [0.65, 0.55, 0.0, 0.99];
        // Bent arm at rest
        raw[J_L_WRIST] = [0.38, 0.44, -0.02, 0.99];
        raw[J_R_WRIST] = [0.65, 0.44, -0.02, 0.99];
        p.process_landmarks(&raw, 1.00);
        p.process_landmarks(&raw, 1.02);

        // Straight punch toward camera (Z drops sharply negative while 2D angle stays ~105 deg)
        raw[J_L_WRIST] = [0.39, 0.43, -0.45, 0.99];
        p.process_landmarks(&raw, 1.05);
        raw[J_L_WRIST] = [0.39, 0.43, -0.60, 0.99];
        p.process_landmarks(&raw, 1.08);
        assert!(p.move_queue.contains(&CODE_L));
    }

    #[test]
    fn particle_pool_updates_and_projects() {
        use super::render_math::*;
        let mut pool = ParticlePool::new();
        pool.emit(Particle {
            x: 0.0,
            y: 120.0,
            z: 0.0,
            vx: 10.0,
            vy: 20.0,
            vz: 0.0,
            r: 255.0,
            g: 200.0,
            b: 40.0,
            radius: 3.0,
            life: 0.5,
            max_life: 0.5,
            kind: 5,
            spin: 0.0,
        });
        pool.update(0.05);
        assert_eq!(pool.particles.len(), 1);
        let cam = CameraBasis::default();
        let mut out = vec![0.0f32; PARTICLE_OUT_STRIDE * 4];
        let count = pool.project_all(&cam, &mut out);
        assert_eq!(count, 1);
        assert!(out[0].is_finite() && out[1].is_finite());
    }
}
