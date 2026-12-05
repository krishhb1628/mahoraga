"""MAHORAGA: Adaptive Shadowboxing Arena — 60 FPS Pure-Pygame 3D Edition."""

from __future__ import annotations

import json
import math
import os
import random
import sys
import time
from collections import deque
from dataclasses import dataclass
from typing import Deque, Dict, List, Optional, Tuple

import numpy as np
import pygame

import config
from mahoraga_ai import MahoragaAdapter
from renderer_3d import Camera3D, DrawQueue3D, ParticleSystem, Vec3
from sound_synth import SoundSynth
from vision_tracker import PoseSnapshot, VisionTracker

_BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CALIB_PROFILE_FILE = os.path.join(_BASE_DIR, "calib_profile.json")
LEADERBOARD_FILE = os.path.join(_BASE_DIR, "leaderboard.json")


@dataclass
class FloatingText3D:
    x: float
    y: float
    z: float
    vy: float
    text: str
    color: Tuple[int, int, int]
    life: float
    max_life: float


@dataclass
class Shockwave3D:
    x: float
    y: float
    z: float
    max_radius: float
    color: Tuple[int, int, int]
    life: float
    max_life: float


@dataclass
class SlashProjectile3D:
    x: float
    y: float
    z: float
    vx: float
    vz: float
    yaw: float
    color: Tuple[int, int, int]
    life: float
    hit_boss: bool = False
    is_purple: bool = False
    damage: float = config.CLEAVE_DAMAGE
    radius: float = 42.0


@dataclass
class Afterimage3D:
    x: float
    y: float
    z: float
    radius: float
    color: Tuple[int, int, int]
    life: float
    max_life: float


@dataclass
class Ember3D:
    x: float
    y: float
    z: float
    vy: float
    drift_phase: float
    color: Tuple[int, int, int]


@dataclass
class ImpactBurst3D:
    x: float
    y: float
    z: float
    color: Tuple[int, int, int]
    rays: int
    radius: float
    life: float
    max_life: float
    seed: int


@dataclass
class FloorScar3D:
    x: float
    z: float
    radius: float
    yaw: float
    color: Tuple[int, int, int]
    life: float
    max_life: float


@dataclass
class SandboxBag:
    x: float
    z: float
    sway_x: float = 0.0
    sway_z: float = 0.0
    vel_x: float = 0.0
    vel_z: float = 0.0
    hits: int = 0
    flash_timer: float = 0.0


class MahoragaArena3DGame:
    """Main 60 FPS pure-Pygame 3D sandbox controller and renderer."""

    MODES = ("BOSS FIGHT", "TRAINING SANDBOX", "TARGET RANGE", "OVERDRIVE POWER", "ENDLESS SURVIVAL")
    DRILLS = (
        ("JAB -> CROSS", ("L", "R")),
        ("1-2-HOOK", ("L", "R", "H_L")),
        ("HOOK -> HOOK -> UPPER", ("H_L", "H_R", "U")),
        ("CROSS -> HOOK -> UPPER", ("R", "H_L", "U")),
    )
    CAM_PRESETS = (
        ("3RD PERSON", 0.35, 0.28, 560.0),
        ("SIDE ARENA", 1.57, 0.22, 680.0),
        ("HIGH TACTICAL", 0.55, 0.68, 780.0),
    )

    def __init__(self) -> None:
        pygame.init()
        self.screen = pygame.display.set_mode((config.WIDTH, config.HEIGHT))
        pygame.display.set_caption(config.TITLE)
        self.clock = pygame.time.Clock()

        self.font_xs = pygame.font.SysFont("consolas", 13)
        self.font_sm = pygame.font.SysFont("consolas", 16, bold=True)
        self.font_md = pygame.font.SysFont("consolas", 22, bold=True)
        self.font_lg = pygame.font.SysFont("consolas", 34, bold=True)
        self.font_xl = pygame.font.SysFont("consolas", 52, bold=True)

        self.camera = Camera3D()
        self.dq = DrawQueue3D(self.camera)
        self.cam_preset_idx = 0
        self.auto_follow_cam = True
        self.dragging_mouse = False

        self.sound = SoundSynth()
        self.tracker = VisionTracker(config.CAMERA_INDEX)
        self.tracker.start()
        self.adapter = MahoragaAdapter()

        self.keyboard_mode = False
        self.auto_fallback_noticed = False
        self.mode_idx = 0
        self.boss_aggressive = True
        self.show_ai_overlay = False
        self.show_move_guide = False
        self.level_idx = 0
        self.total_hits = 0
        self.seat_mode = False
        self._btn_seat_rect = pygame.Rect(config.WIDTH - 244, 94, 214, 24)
        self._btn_cleave_rect = pygame.Rect(config.WIDTH - 244, 122, 214, 24)
        self._btn_dash_rect = pygame.Rect(config.WIDTH - 244, 150, 214, 24)
        self._btn_bf_rect = pygame.Rect(config.WIDTH - 244, 178, 214, 24)
        self._btn_guide_rect = pygame.Rect(config.WIDTH - 244, 206, 214, 24)
        self.on_title_screen = True
        self._btn_start_rect = pygame.Rect(config.WIDTH // 2 - 190, 530, 380, 52)
        self._btn_intro_seat_rect = pygame.Rect(config.WIDTH // 2 - 210, 482, 200, 30)
        self._btn_intro_mode_rect = pygame.Rect(config.WIDTH // 2 + 10, 482, 200, 30)
        self.profile_calibrated = self._load_calib_profile()
        self.leaderboard = self._load_leaderboard()

        self.reset_match()

    def _load_calib_profile(self) -> bool:
        try:
            if os.path.isfile(CALIB_PROFILE_FILE):
                with open(CALIB_PROFILE_FILE, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if data.get("calibrated", False) and data.get("baseline_nose_x") is not None:
                    self.tracker.set_baseline(
                        data.get("baseline_nose_y"),
                        data.get("baseline_torso_x"),
                        data.get("arm_span"),
                        data.get("shoulder_width"),
                        data.get("torso_height"),
                        data.get("baseline_nose_x"),
                    )
                    return True
        except (OSError, ValueError, TypeError):
            pass
        return False

    def _save_calib_profile(self) -> None:
        self.profile_calibrated = True
        base = self.tracker.get_baseline()
        try:
            with open(CALIB_PROFILE_FILE, "w", encoding="utf-8") as f:
                json.dump(
                    {
                        "calibrated": True,
                        "baseline_nose_x": base.get("baseline_nose_x"),
                        "baseline_nose_y": base.get("baseline_nose_y"),
                        "baseline_torso_x": base.get("baseline_torso_x"),
                        "shoulder_width": base.get("shoulder_width"),
                        "torso_height": base.get("torso_height"),
                        "arm_span": base.get("arm_span"),
                        "saved_at": time.time(),
                    },
                    f,
                    indent=2,
                )
        except OSError:
            pass

    def _load_leaderboard(self) -> Dict[str, object]:
        default = {"best_rank": "-", "fastest_ko": 999.9, "longest_combo": 0, "best_endless_wave": 0}
        try:
            if os.path.isfile(LEADERBOARD_FILE):
                with open(LEADERBOARD_FILE, "r", encoding="utf-8") as f:
                    data = json.load(f)
                default.update(data)
        except (OSError, ValueError, TypeError):
            pass
        return default

    def _record_leaderboard(self, rank: str) -> None:
        rank_order = {"S": 4, "A": 3, "B": 2, "C": 1, "D": 0, "-": -1}
        cur_best = str(self.leaderboard.get("best_rank", "-"))
        if rank_order.get(rank, 0) > rank_order.get(cur_best, -1):
            self.leaderboard["best_rank"] = rank
        if self.match_over == "VICTORY":
            prev_fast = float(self.leaderboard.get("fastest_ko", 999.9))
            self.leaderboard["fastest_ko"] = round(min(prev_fast, self.fight_time), 2)
        self.leaderboard["longest_combo"] = max(int(self.leaderboard.get("longest_combo", 0)), self.max_combo_count)
        if self.sandbox_mode == "ENDLESS SURVIVAL":
            self.leaderboard["best_endless_wave"] = max(int(self.leaderboard.get("best_endless_wave", 0)), self.endless_wave)
        try:
            with open(LEADERBOARD_FILE, "w", encoding="utf-8") as f:
                json.dump(self.leaderboard, f, indent=2)
        except OSError:
            pass

    @property
    def sandbox_mode(self) -> str:
        return self.MODES[self.mode_idx]

    @property
    def level_cfg(self) -> dict:
        return config.LEVELS[self.level_idx]

    @property
    def has_energy_powers(self) -> bool:
        return self.sandbox_mode == "OVERDRIVE POWER" or self.level_idx >= 1 or self.total_hits >= config.UNLOCK_ENERGY_HITS

    @property
    def has_black_flash(self) -> bool:
        return self.sandbox_mode == "OVERDRIVE POWER" or self.level_idx >= 2 or self.total_hits >= config.UNLOCK_BLACK_FLASH_HITS

    @property
    def has_domain(self) -> bool:
        return self.sandbox_mode == "OVERDRIVE POWER" or self.level_idx >= 3 or self.total_hits >= config.UNLOCK_DOMAIN_HITS

    @property
    def has_purple(self) -> bool:
        return self.sandbox_mode == "OVERDRIVE POWER" or self.level_idx >= 4 or self.total_hits >= config.UNLOCK_PURPLE_HITS

    def reset_match(self, keep_progression: bool = False) -> None:
        if not keep_progression:
            self.level_idx = 0
            self.total_hits = 0
        self.adapter.reset(clear_memory=not keep_progression)
        cfg = self.level_cfg
        self.adapter.configure_level(cfg["max_res"], cfg["res_gain"])

        self.player_hp = config.PLAYER_MAX_HP
        self.player_energy = 50.0 if self.has_energy_powers else 0.0
        self.player_stamina = config.STAMINA_MAX
        self.boss_hp = cfg["boss_hp"]
        self.boss_enraged = False
        self.endless_wave = 1
        self.guard_start_time = -10.0
        self.was_guarding = False
        self.parry_counter_timer = 0.0
        self._purple_charge_sound_played = False

        self.px, self.py, self.pz = 0.0, 0.0, -170.0
        self.p_vx = 0.0
        self.p_vy = 0.0
        self.p_vz = 0.0
        self.p_yaw = 0.0
        self.bx, self.by, self.bz = 0.0, 0.0, 170.0
        self.b_vx = 0.0
        self.b_vz = 0.0
        self.b_yaw = math.pi
        self.player_lean_x = 0.0
        self.dodge_cooldown = 0.0

        self.dash_timer = 0.0
        self.dash_vx = 0.0
        self.dash_vz = 0.0
        self.dash_invuln_timer = 0.0

        self.awakened_mode = self.sandbox_mode == "OVERDRIVE POWER"
        self.domain_timer = 0.0
        self.domain_dome_timer = 0.0
        self.domain_motes_spawned = False
        self.domain_center: Tuple[float, float] = (0.0, 0.0)
        self.auto_dash_cooldown = 0.0

        self.bags: List[SandboxBag] = []
        if self.sandbox_mode == "TARGET RANGE":
            self.bags = [SandboxBag(-180.0, 140.0), SandboxBag(0.0, 220.0), SandboxBag(180.0, 140.0)]

        self.kb_crouching = False
        self.kb_guarding = False
        self.kb_active_move: Optional[str] = None
        self.kb_move_timer = 0.0
        self.kb_move_duration = 0.22
        self.webcam_punch_anim: Optional[str] = None
        self.webcam_punch_timer = 0.0

        self.combo_buffer: Deque[Tuple[float, str]] = deque()
        self.last_detected_move = "NONE"
        self.active_combo_banner = ""
        self.active_combo_color: Tuple[int, int, int] = config.GOLD
        self.active_combo_timer = 0.0

        self.boss_state = "IDLE"
        self.boss_attack_type = "BLUE"
        self.boss_strike_arm = "RIGHT"
        self.boss_move_token = "R"
        self.boss_combo_queue: List[str] = []
        self.boss_footwork_timer = 0.35
        self.boss_strafe_dir = 1.0
        self.player_punch_times: Deque[float] = deque(maxlen=10)
        self.boss_state_timer = 0.0
        self.boss_attack_cooldown = cfg["attack_interval"]
        self.boss_hit_resolved = False
        self.world_slash_triggered = False

        self._boss_l_el: Vec3 = (-60.0, 148.0, 16.0)
        self._boss_l_wr: Vec3 = (-46.0, 128.0, 44.0)
        self._boss_r_el: Vec3 = (60.0, 150.0, 18.0)
        self._boss_r_wr: Vec3 = (48.0, 125.0, 48.0)
        self._boss_recoil = 0.0

        self.calibrating = self.sandbox_mode == "BOSS FIGHT" and not keep_progression and not self.profile_calibrated
        self.calib_phase = "MARK_BODY"
        self.calibration_timer = config.CALIBRATION_DURATION
        self.calib_done = {"JAB": False, "HOOK": False, "UPPER": False, "GUARD": False}
        self._prev_snapshot_lean_x = 0.0
        self.boss_poise = 100.0
        self.boss_hyper_armor = False
        self.boss_windup_total = 0.55
        self.last_player_strike_time = -10.0
        if self.calibrating:
            self.tracker.begin_body_mark()
        self.drill_idx = 0
        self.drill_step = 0
        self.drills_completed = 0
        self.floor_scars: List[FloorScar3D] = []

        self.fight_time = 0.0
        self.max_combo_count = 0
        self.black_flashes_landed = 0
        self.total_punches_thrown = 0
        self.rematch_hold_timer = 0.0
        self.wrist_trails: Dict[str, Deque[Vec3]] = {
            "left_wrist": deque(maxlen=5),
            "right_wrist": deque(maxlen=5),
        }
        self.invert_flash_timer = 0.0
        self.damage_flash_timer = 0.0
        self.lightning_center: Optional[Vec3] = None
        self.lightning_color: Tuple[int, int, int] = (230, 40, 70)
        self.lightning_core: Tuple[int, int, int] = (10, 10, 15)

        self.wheel_angle_deg = 0.0
        self.wheel_target_deg = 0.0
        self.wheel_idle_deg = 0.0
        self.wheel_flash_timer = 0.0
        self.adapt_banner_text = ""
        self.adapt_banner_timer = 0.0
        self.arena_pulse_color: Tuple[int, int, int] = config.CYAN_DIM
        self.arena_pulse_timer = 0.0

        self.hitstop_timer = 0.0
        self.slowmo_timer = 0.0
        self.shake_intensity = 0.0
        self.particle_sys = ParticleSystem()
        self.cross_flares: List[Tuple[Vec3, Tuple[int, int, int], float, float]] = []
        self.floating_texts: List[FloatingText3D] = []
        self.shockwaves: List[Shockwave3D] = []
        self.projectiles: List[SlashProjectile3D] = []
        self.afterimages: List[Afterimage3D] = []
        self.impact_bursts: List[ImpactBurst3D] = []
        self.embers: List[Ember3D] = [
            Ember3D(
                x=random.uniform(-760.0, 760.0),
                y=random.uniform(10.0, 340.0),
                z=random.uniform(-760.0, 760.0),
                vy=random.uniform(18.0, 46.0),
                drift_phase=random.uniform(0.0, math.tau),
                color=random.choice((config.CYAN, config.CRIMSON, config.GOLD)),
            )
            for _ in range(36)
        ]

        self.elapsed = 0.0
        self.match_over: Optional[str] = None

    def run(self) -> None:
        running = True
        while running:
            raw_dt = self.clock.tick(config.FPS) / 1000.0
            dt = min(raw_dt, 0.05)

            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    running = False
                elif event.type == pygame.KEYDOWN:
                    running = self._handle_keydown(event.key)
                elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                    if self.on_title_screen:
                        if self._btn_start_rect.collidepoint(event.pos):
                            self._start_from_title()
                        elif self._btn_intro_seat_rect.collidepoint(event.pos):
                            self._toggle_seat_mode()
                        elif self._btn_intro_mode_rect.collidepoint(event.pos):
                            self.keyboard_mode = not self.keyboard_mode
                        else:
                            self.dragging_mouse = True
                    elif self._btn_seat_rect.collidepoint(event.pos):
                        self._toggle_seat_mode()
                    elif self._btn_cleave_rect.collidepoint(event.pos):
                        self._trigger_cursed_cleave()
                    elif self._btn_dash_rect.collidepoint(event.pos):
                        self._trigger_shadow_dash()
                    elif self._btn_bf_rect.collidepoint(event.pos):
                        self._trigger_black_flash()
                    elif self._btn_guide_rect.collidepoint(event.pos):
                        self.show_move_guide = not self.show_move_guide
                    else:
                        self.dragging_mouse = True
                elif event.type == pygame.MOUSEBUTTONUP and event.button == 1:
                    self.dragging_mouse = False
                elif event.type == pygame.MOUSEMOTION and self.dragging_mouse:
                    dx, dy = event.rel
                    self.camera.yaw += dx * 0.007
                    self.camera.pitch += dy * 0.007
                elif event.type == pygame.MOUSEWHEEL:
                    self.camera.distance -= event.y * 35.0

            snapshot = self.tracker.get_snapshot()

            if not snapshot.camera_initializing and not snapshot.camera_available and not self.keyboard_mode:
                self.keyboard_mode = True
                if not self.auto_fallback_noticed:
                    self.auto_fallback_noticed = True
                    self.adapt_banner_text = snapshot.status_message.upper()
                    self.adapt_banner_timer = 3.5

            if self.on_title_screen:
                self.camera.yaw += 0.22 * dt
                self._update_visuals_only(dt)
                self.tracker.pop_moves()
            elif self.hitstop_timer > 0.0:
                self.hitstop_timer = max(0.0, self.hitstop_timer - dt)
                self.camera.update_cinematics(dt)
            elif self.match_over is None:
                if self.calibrating:
                    self._update_calibration(dt, snapshot)
                else:
                    sim_dt = dt
                    if self.slowmo_timer > 0.0:
                        self.slowmo_timer = max(0.0, self.slowmo_timer - dt)
                        sim_dt = dt * 0.25
                    self._update(sim_dt, snapshot, cam_dt=dt)
            else:
                self._update_visuals_only(dt)
                self.tracker.pop_moves()
                if snapshot.both_hands_raised:
                    self.rematch_hold_timer += dt
                    if self.rematch_hold_timer >= 1.5:
                        self.reset_match()
                else:
                    self.rematch_hold_timer = max(0.0, self.rematch_hold_timer - dt * 2.0)

            self._render(snapshot)

        self.tracker.stop()
        pygame.quit()
        sys.exit(0)

    def _start_from_title(self) -> None:
        if not self.on_title_screen:
            return
        self.on_title_screen = False
        self.tracker.pop_moves()
        self.reset_match()

    def _handle_keydown(self, key: int) -> bool:
        if key == pygame.K_ESCAPE:
            return False
        if self.on_title_screen:
            if key in (pygame.K_RETURN, pygame.K_SPACE):
                self._start_from_title()
                return True
            if key == pygame.K_z:
                self._toggle_seat_mode()
                return True
            if key == pygame.K_TAB:
                self.keyboard_mode = not self.keyboard_mode
                return True
            return True
        if key == pygame.K_TAB:
            self.keyboard_mode = not self.keyboard_mode
            self.adapt_banner_text = f"SWITCHED TO {'KEYBOARD' if self.keyboard_mode else 'WEBCAM'} MODE"
            self.adapt_banner_timer = 2.0
            return True
        if key == pygame.K_h:
            self.show_ai_overlay = not self.show_ai_overlay
            return True
        if key in (pygame.K_SLASH, pygame.K_F1):
            self.show_move_guide = not self.show_move_guide
            return True
        if key == pygame.K_z:
            self._toggle_seat_mode()
            return True
        if key == pygame.K_SPACE and self.calibrating:
            if self.calib_phase == "MARK_BODY":
                self.tracker.finalize_body_mark()
                self._save_calib_profile()
                self.calib_phase = "WARMUP"
                self.calibration_timer = config.CALIBRATION_DURATION
                self.adapt_banner_text = "BODY MARKED! QUICK MOVE CHECK (OR [SPACE])"
                self.adapt_banner_timer = 2.0
            else:
                self.calibrating = False
                self._save_calib_profile()
                self.adapt_banner_text = "CALIBRATION COMPLETE — FIGHT!"
                self.adapt_banner_timer = 2.0
            return True
        if key == pygame.K_p:
            self.calibrating = True
            self.calib_phase = "MARK_BODY"
            self.calibration_timer = config.CALIBRATION_DURATION
            self.calib_done = {"JAB": False, "HOOK": False, "UPPER": False, "GUARD": False}
            self.tracker.begin_body_mark()
            self.adapt_banner_text = "RECALIBRATING BODY & POSE..."
            self.adapt_banner_timer = 2.0
            return True
        if key == pygame.K_r:
            if self.match_over is not None:
                self.reset_match()
            else:
                self.tracker.calibrate()
                self.adapt_banner_text = "POSE BASELINE CALIBRATED"
                self.adapt_banner_timer = 1.8
            return True
        if key == pygame.K_m:
            self.mode_idx = (self.mode_idx + 1) % len(self.MODES)
            self.reset_match()
            self.adapt_banner_text = f"SANDBOX MODE: {self.sandbox_mode}"
            self.adapt_banner_timer = 2.2
            return True
        if key == pygame.K_v:
            self.cam_preset_idx = (self.cam_preset_idx + 1) % len(self.CAM_PRESETS)
            name, yaw, pitch, dist = self.CAM_PRESETS[self.cam_preset_idx]
            self.auto_follow_cam = self.cam_preset_idx == 0
            self.camera.yaw = yaw
            self.camera.pitch = pitch
            self.camera.distance = dist
            self.adapt_banner_text = f"CAMERA: {name}"
            self.adapt_banner_timer = 1.6
            return True
        if key == pygame.K_1:
            fx, fz = math.sin(self.p_yaw), math.cos(self.p_yaw)
            self.bags.append(SandboxBag(max(-580.0, min(580.0, self.px + fx * 150.0)), max(-580.0, min(580.0, self.pz + fz * 150.0))))
            self.adapt_banner_text = f"SPAWNED 3D HEAVY BAG ({len(self.bags)})"
            self.adapt_banner_timer = 1.5
            return True
        if key == pygame.K_2:
            self.adapter.reset(clear_memory=True)
            self.wheel_target_deg = 0.0
            self.adapt_banner_text = "MAHORAGA MEMORY & ADAPTATION WIPED"
            self.adapt_banner_timer = 1.8
            return True
        if key == pygame.K_3:
            self.boss_aggressive = not self.boss_aggressive
            self.adapt_banner_text = f"MAHORAGA AI: {'ACTIVE' if self.boss_aggressive else 'PASSIVE DUMMY'}"
            self.adapt_banner_timer = 1.8
            return True
        if key == pygame.K_4:
            self.bags.clear()
            self.adapt_banner_text = "CLEARED ALL 3D BAGS"
            self.adapt_banner_timer = 1.5
            return True

        if self.match_over is not None:
            return True

        if key == pygame.K_x:
            if not self.has_domain:
                self.adapt_banner_text = f"AWAKENED LOCKED ({self.total_hits}/{config.UNLOCK_DOMAIN_HITS} HITS)"
                self.adapt_banner_timer = 1.6
                return True
            self.awakened_mode = not self.awakened_mode
            self.adapt_banner_text = f"POWER MODE: {'AWAKENED' if self.awakened_mode else 'BASE'}"
            self.adapt_banner_timer = 2.0
            return True
        if key == pygame.K_t:
            self._trigger_domain_expansion()
            return True
        if key == pygame.K_y:
            self._trigger_hollow_purple()
            return True
        if key == pygame.K_b:
            self._trigger_black_flash()
            return True
        if key == pygame.K_g:
            self._trigger_cursed_cleave()
            return True
        if key in (pygame.K_LSHIFT, pygame.K_RSHIFT):
            self._trigger_shadow_dash()
            return True

        if self.keyboard_mode:
            if key == pygame.K_SPACE and self.py <= 0.01:
                self.p_vy = config.PLAYER_JUMP_VELOCITY
                return True
            kb_map = {pygame.K_j: "L", pygame.K_k: "R", pygame.K_l: "H_L", pygame.K_i: "H_R", pygame.K_u: "U"}
            if key in kb_map:
                if self.calibrating:
                    self._mark_calib_token(kb_map[key])
                    return True
                self.kb_active_move = kb_map[key]
                self.kb_move_duration = 0.24 if kb_map[key] in ("H_L", "H_R", "U") else 0.19
                self.kb_move_timer = self.kb_move_duration
                self._process_player_strike(kb_map[key])
        return True

    def _toggle_seat_mode(self) -> None:
        self.seat_mode = not self.seat_mode
        self.tracker.set_seat_mode(self.seat_mode)
        self.adapt_banner_text = f"SEAT MODE: {'ON (DESK/CHAIR)' if self.seat_mode else 'OFF (STANDING)'}"
        self.adapt_banner_timer = 2.0

    def _mark_calib_token(self, token: str) -> None:
        if token in ("L", "R"):
            self.calib_done["JAB"] = True
        elif token in ("H_L", "H_R"):
            self.calib_done["HOOK"] = True
        elif token == "U":
            self.calib_done["UPPER"] = True

    def _update_calibration(self, dt: float, snapshot: PoseSnapshot) -> None:
        self.elapsed += dt
        self.camera.target = (0.0, 95.0, 0.0)
        self._update_visuals_only(dt)

        if self.calib_phase == "MARK_BODY":
            if not snapshot.camera_available and not snapshot.camera_initializing:
                self.calibrating = False
                self.keyboard_mode = True
                self.adapt_banner_text = "NO WEBCAM — KEYBOARD MODE ACTIVE"
                self.adapt_banner_timer = 2.2
                return
            prog = self.tracker.get_body_mark_progress()
            if prog["progress"] >= 1.0:
                self.tracker.finalize_body_mark()
                self._save_calib_profile()
                self.calib_phase = "WARMUP"
                self.calibration_timer = config.CALIBRATION_DURATION
                self.tracker.pop_moves()
                self.sound.play("mimic_chime")
                self.adapt_banner_text = "BODY MARKED! QUICK MOVE CHECK (OR [SPACE])"
                self.adapt_banner_timer = 2.2
            return

        self.calibration_timer -= dt
        if snapshot.is_guarding or (self.keyboard_mode and pygame.key.get_pressed()[pygame.K_f]):
            self.calib_done["GUARD"] = True
        for tok in self.tracker.pop_moves():
            self._mark_calib_token(tok)
        if all(self.calib_done.values()) or self.calibration_timer <= 0.0:
            self.calibrating = False
            self._save_calib_profile()
            self.sound.play("wheel_spin")
            self.adapt_banner_text = "DOJO CALIBRATION COMPLETE — MAHORAGA AWAKENS!"
            self.adapt_banner_timer = 2.4

    def _trigger_shadow_dash(self) -> None:
        if not self.has_energy_powers or self.player_energy < config.DASH_COST or self.dash_timer > 0.0:
            return
        self.player_stamina = max(0.0, self.player_stamina - config.STAMINA_DASH_COST)
        keys = pygame.key.get_pressed()
        cam_fx, cam_fz = math.sin(self.camera.yaw), math.cos(self.camera.yaw)
        cam_rx, cam_rz = cam_fz, -cam_fx
        mf = (1.0 if keys[pygame.K_w] else 0.0) - (1.0 if keys[pygame.K_s] else 0.0)
        mr = (1.0 if keys[pygame.K_d] else 0.0) - (1.0 if keys[pygame.K_a] else 0.0)
        if abs(mf) < 0.1 and abs(mr) < 0.1:
            dx, dz = math.sin(self.p_yaw), math.cos(self.p_yaw)
        else:
            mag = math.hypot(mf, mr)
            dx = (cam_fx * mf + cam_rx * mr) / mag
            dz = (cam_fz * mf + cam_rz * mr) / mag
        self.player_energy -= config.DASH_COST
        self.dash_vx, self.dash_vz = dx * config.DASH_SPEED, dz * config.DASH_SPEED
        self.dash_timer = config.DASH_DURATION
        self.dash_invuln_timer = config.DASH_DURATION + 0.08
        self.sound.play("punch_light")

    def _trigger_black_flash(self) -> None:
        if not self.has_black_flash or self.player_energy < config.BLACK_FLASH_COST:
            return
        self.player_energy -= config.BLACK_FLASH_COST
        self.kb_active_move = "BF"
        self.kb_move_duration = 0.34
        self.kb_move_timer = 0.34
        self.sound.play("combo_finisher")
        self.hitstop_timer = 0.06
        self.invert_flash_timer = 0.07
        self.slowmo_timer = 0.25
        self.camera.trigger_impact_swing(side=random.choice((-1, 1)))
        self.lightning_center = (self.bx, 145.0, self.bz)
        self.lightning_color = (230, 40, 70)
        self.lightning_core = (10, 10, 15)
        self.shake_intensity = 24.0
        self.shockwaves.append(Shockwave3D(self.px, 4.0, self.pz, 340.0, config.VIOLET, 0.55, 0.55))

        if math.hypot(self.bx - self.px, self.bz - self.pz) <= 310.0 and self.sandbox_mode != "TARGET RANGE":
            outcome = self.adapter.register_technique("BLACK_FLASH", config.BLACK_FLASH_DAMAGE)
            if outcome.immune:
                self.sound.play("parry")
                self.floating_texts.append(FloatingText3D(self.bx, 200.0, self.bz, 55.0, "ADAPTED! 0 DMG", config.GOLD_BRIGHT, 1.0, 1.0))
                return
            self.black_flashes_landed += 1
            self.boss_hp = max(0.0, self.boss_hp - outcome.damage_dealt)
            self.boss_state = "STAGGER"
            self.boss_state_timer = 0.55
            self._boss_recoil = -48.0
            dfx, dfz = self.bx - self.px, self.bz - self.pz
            dl = math.hypot(dfx, dfz) or 1.0
            self.b_vx += (dfx / dl) * 540.0
            self.b_vz += (dfz / dl) * 540.0
            self.p_vx -= (dfx / dl) * 220.0
            self.p_vz -= (dfz / dl) * 220.0
            self.p_vy = max(self.p_vy, 85.0)
            self.active_combo_banner = f"BLACK FLASH! (-{int(round(outcome.damage_dealt))})"
            self.active_combo_color = config.VIOLET
            self.active_combo_timer = 1.6
            self.particle_sys.spawn_black_flash(self.bx, 145.0, self.bz)
            self.impact_bursts.append(ImpactBurst3D(self.bx, 145.0, self.bz, (230, 40, 70), 45, 520.0, 0.32, 0.32, random.randint(1, 9999)))

    def _trigger_cursed_cleave(self) -> None:
        if not self.has_energy_powers or self.player_energy < config.CLEAVE_COST:
            return
        self.player_energy -= config.CLEAVE_COST
        fx, fz = math.sin(self.p_yaw), math.cos(self.p_yaw)
        self.projectiles.append(SlashProjectile3D(self.px + fx * 40.0, 120.0 + self.py, self.pz + fz * 40.0, fx * 760.0, fz * 760.0, self.p_yaw, config.CYAN, 1.1))
        self.sound.play("punch_heavy")

    def _trigger_domain_expansion(self) -> None:
        if not self.has_domain:
            return
        cost = 0.0 if self.awakened_mode else config.DOMAIN_COST
        if self.player_energy < cost:
            return
        self.player_energy -= cost
        self.domain_timer = config.DOMAIN_DURATION
        self.domain_dome_timer = 0.80
        self.domain_motes_spawned = False
        self.domain_center = (self.px, self.pz)
        self.adapter.freeze_wheel(config.DOMAIN_WHEEL_FREEZE)
        self.sound.play("wheel_spin")
        self.hitstop_timer = 0.06
        self.camera.trigger_impact_swing(1)
        self.shake_intensity = 14.0
        self.shockwaves.append(Shockwave3D(self.px, 4.0, self.pz, config.DOMAIN_RADIUS, config.VIOLET, 0.65, 0.65))
        self.active_combo_banner = "DOMAIN EXPANSION: CURSED VOID"
        self.active_combo_color = config.VIOLET
        self.active_combo_timer = 2.0

    def _trigger_hollow_purple(self) -> None:
        if not self.has_purple:
            return
        cost = 0.0 if self.awakened_mode else config.HOLLOW_PURPLE_COST
        if self.player_energy < cost:
            return
        self.player_energy -= cost
        fx, fz = math.sin(self.p_yaw), math.cos(self.p_yaw)
        self.projectiles.append(SlashProjectile3D(self.px + fx * 55.0, 130.0 + self.py, self.pz + fz * 55.0, fx * 540.0, fz * 540.0, self.p_yaw, config.VIOLET, 1.6, is_purple=True, damage=config.HOLLOW_PURPLE_DAMAGE, radius=62.0))
        # Physical Hollow Purple blast recoil on the player
        self.p_vx -= fx * 380.0
        self.p_vz -= fz * 380.0
        self.p_vy = max(self.p_vy, 115.0)
        self.sound.play("combo_finisher")
        self.hitstop_timer = config.HITSTOP_DURATION
        self.invert_flash_timer = 0.07
        self.slowmo_timer = 0.35
        self.camera.trigger_impact_swing(-1)
        self.lightning_center = (self.px, 130.0 + self.py, self.pz)
        self.shake_intensity = 16.0
        self.active_combo_banner = "HOLLOW TECHNIQUE: PURPLE"
        self.active_combo_color = config.VIOLET
        self.active_combo_timer = 1.6

    def _update(self, dt: float, snapshot: PoseSnapshot, cam_dt: Optional[float] = None) -> None:
        self.elapsed += dt
        self.fight_time += dt
        v_dt = cam_dt if cam_dt is not None else dt
        keys = pygame.key.get_pressed()

        if self.has_energy_powers:
            regen = config.AWAKENED_ENERGY_REGEN if self.awakened_mode else 3.5
            self.player_energy = min(config.MAX_ENERGY, self.player_energy + regen * dt)
        else:
            self.player_energy = 0.0

        if self.domain_dome_timer > 0.0:
            self.domain_dome_timer = max(0.0, self.domain_dome_timer - dt)
            if self.domain_dome_timer <= 0.0 and not self.domain_motes_spawned:
                self.domain_motes_spawned = True
                self.particle_sys.spawn_domain_motes(self.px, 120.0, self.pz)

        if self.domain_timer > 0.0:
            self.domain_timer = max(0.0, self.domain_timer - v_dt)
            if self.sandbox_mode != "TARGET RANGE":
                self.boss_hp = max(0.0, self.boss_hp - 8.0 * dt)

        if keys[pygame.K_LEFT]:
            self.camera.yaw -= config.CAMERA_ORBIT_SPEED * v_dt
            self.auto_follow_cam = False
        if keys[pygame.K_RIGHT]:
            self.camera.yaw += config.CAMERA_ORBIT_SPEED * v_dt
            self.auto_follow_cam = False

        cam_fx, cam_fz = math.sin(self.camera.yaw), math.cos(self.camera.yaw)
        cam_rx, cam_rz = cam_fz, -cam_fx

        if self.dash_invuln_timer > 0.0:
            self.dash_invuln_timer = max(0.0, self.dash_invuln_timer - dt)
        if self.dodge_cooldown > 0.0:
            self.dodge_cooldown = max(0.0, self.dodge_cooldown - dt)
        if self.auto_dash_cooldown > 0.0:
            self.auto_dash_cooldown = max(0.0, self.auto_dash_cooldown - dt)
        if self.parry_counter_timer > 0.0:
            self.parry_counter_timer = max(0.0, self.parry_counter_timer - dt)
        if not (self.kb_active_move or self.webcam_punch_anim or self.dash_timer > 0.0):
            self.player_stamina = min(config.STAMINA_MAX, self.player_stamina + config.STAMINA_REGEN * dt)

        # Integrate player & boss physical recoil/knockback velocities
        self.px += self.p_vx * dt
        self.pz += self.p_vz * dt
        p_drag = math.exp(-9.0 * dt)
        self.p_vx *= p_drag
        self.p_vz *= p_drag

        self.bx += self.b_vx * dt
        self.bz += self.b_vz * dt
        b_drag = math.exp(-8.5 * dt)
        self.b_vx *= b_drag
        self.b_vz *= b_drag

        if self.dash_timer > 0.0:
            self.dash_timer = max(0.0, self.dash_timer - dt)
            self.px += self.dash_vx * dt
            self.pz += self.dash_vz * dt
            self.afterimages.append(Afterimage3D(self.px, 110.0 + self.py, self.pz, 22.0, config.CYAN, 0.22, 0.22))
        elif self.keyboard_mode:
            mf = (1.0 if keys[pygame.K_w] else 0.0) - (1.0 if keys[pygame.K_s] else 0.0)
            mr = (1.0 if keys[pygame.K_d] else 0.0) - (1.0 if keys[pygame.K_a] else 0.0)
            if abs(mf) > 0 or abs(mr) > 0:
                mag = math.hypot(mf, mr)
                spd = config.PLAYER_MOVE_SPEED_3D * (config.AWAKENED_SPEED_MULT if self.awakened_mode else 1.0)
                self.px += ((cam_fx * mf + cam_rx * mr) / mag) * spd * dt
                self.pz += ((cam_fz * mf + cam_rz * mr) / mag) * spd * dt

        if self.keyboard_mode:
            self.kb_crouching = bool(keys[pygame.K_c])
            self.kb_guarding = bool(keys[pygame.K_f]) and not self.kb_crouching
            self.player_lean_x = (1.0 if keys[pygame.K_d] else 0.0) - (1.0 if keys[pygame.K_a] else 0.0)
            if self.kb_move_timer > 0.0:
                self.kb_move_timer = max(0.0, self.kb_move_timer - dt)
                if self.kb_move_timer <= 0.0:
                    self.kb_active_move = None
            is_guarding, is_crouching = self.kb_guarding, self.kb_crouching
            self.tracker.pop_moves()
        else:
            rx, rz = math.cos(self.p_yaw), -math.sin(self.p_yaw)
            fx, fz = math.sin(self.p_yaw), math.cos(self.p_yaw)
            if abs(snapshot.lean_x) >= 0.12:
                eff_lean = ((abs(snapshot.lean_x) - 0.12) / 0.88) * (1.0 if snapshot.lean_x > 0 else -1.0)
                self.px += rx * eff_lean * config.PLAYER_MOVE_SPEED_3D * 0.95 * dt
                self.pz += rz * eff_lean * config.PLAYER_MOVE_SPEED_3D * 0.95 * dt
            if abs(snapshot.move_z) >= 0.12:
                self.px += fx * snapshot.move_z * config.PLAYER_MOVE_SPEED_3D * 0.85 * dt
                self.pz += fz * snapshot.move_z * config.PLAYER_MOVE_SPEED_3D * 0.85 * dt
            self.player_lean_x = snapshot.lean_x
            is_guarding, is_crouching = snapshot.is_guarding, snapshot.is_crouching
            if (
                abs(snapshot.lean_x) >= 0.78
                and abs(self._prev_snapshot_lean_x) < 0.78
                and self.auto_dash_cooldown <= 0.0
                and self.dash_timer <= 0.0
                and self.has_energy_powers
                and self.player_energy >= config.DASH_COST
            ):
                side_d = 1.0 if snapshot.lean_x > 0 else -1.0
                self.player_energy -= config.DASH_COST
                self.player_stamina = max(0.0, self.player_stamina - config.STAMINA_DASH_COST)
                self.dash_vx, self.dash_vz = rx * side_d * config.DASH_SPEED, rz * side_d * config.DASH_SPEED
                self.dash_timer = config.DASH_DURATION
                self.dash_invuln_timer = config.DASH_DURATION + 0.08
                self.auto_dash_cooldown = 0.90
                self.sound.play("dodge_whoosh")
                self.floating_texts.append(FloatingText3D(self.px, 175.0 + self.py, self.pz, 35.0, "WEBCAM DASH!", config.CYAN, 0.8, 0.8))
            self._prev_snapshot_lean_x = snapshot.lean_x
            if snapshot.purple_hold_progress > 0.50:
                if not self._purple_charge_sound_played:
                    self._purple_charge_sound_played = True
                    self.sound.play("purple_charge")
            else:
                self._purple_charge_sound_played = False
            charge = max(snapshot.purple_hold_progress, snapshot.domain_hold_progress)
            if charge > 0.08 and (self.awakened_mode or self.player_energy >= config.DOMAIN_COST):
                self.camera.set_handsign_charge(charge, True)
            if self.webcam_punch_timer > 0.0:
                self.webcam_punch_timer = max(0.0, self.webcam_punch_timer - dt)
                if self.webcam_punch_timer <= 0.0:
                    self.webcam_punch_anim = None
            for tok in self.tracker.pop_moves():
                if tok == "PURPLE_HOLD":
                    self._trigger_hollow_purple()
                elif tok == "DOMAIN_HOLD":
                    self._trigger_domain_expansion()
                elif tok == "DOUBLE_THRUST":
                    self._trigger_black_flash()
                elif tok == "CLEAVE_GESTURE":
                    self._trigger_cursed_cleave()
                elif tok in config.MOVE_DAMAGE:
                    self.webcam_punch_anim = tok
                    self.webcam_punch_timer = 0.22
                    self._process_player_strike(tok)

        if self.py > 0.0 or self.p_vy > 0.0:
            self.py += self.p_vy * dt
            self.p_vy -= config.GRAVITY_3D * dt
            if self.py <= 0.0:
                self.py = 0.0
                self.p_vy = 0.0

        lim = config.WORLD_HALF_SIZE - 55.0
        self.px = max(-lim, min(lim, self.px))
        self.pz = max(-lim, min(lim, self.pz))
        self.bx = max(-lim, min(lim, self.bx))
        self.bz = max(-lim, min(lim, self.bz))

        if self.sandbox_mode != "TARGET RANGE":
            dx, dz = self.bx - self.px, self.bz - self.pz
            if math.hypot(dx, dz) > 10.0:
                self.p_yaw = math.atan2(dx, dz)
                self.b_yaw = math.atan2(-dx, -dz)

        self._update_projectiles(dt)

        now = time.perf_counter()
        while self.combo_buffer and (now - self.combo_buffer[0][0]) > config.COMBO_WINDOW:
            self.combo_buffer.popleft()

        if self.sandbox_mode != "TARGET RANGE":
            if is_guarding and not self.was_guarding:
                self.guard_start_time = self.elapsed
            self.was_guarding = is_guarding

            if (
                not self.boss_enraged
                and self.sandbox_mode in ("BOSS FIGHT", "OVERDRIVE POWER", "ENDLESS SURVIVAL")
                and (self.boss_hp <= self.level_cfg["boss_hp"] * 0.50 or self.adapter.wheel_spins >= 6)
            ):
                self.boss_enraged = True
                self.adapt_banner_text = "MAHORAGA ENRAGED: PHASE 2!"
                self.adapt_banner_timer = 2.4
                self.sound.play("wheel_spin")
                self.shake_intensity = max(self.shake_intensity, 12.0)

            if self.adapter.update(dt, is_guarding) and self.boss_aggressive and self.boss_state in ("IDLE", "WINDUP"):
                self.boss_state = "OVERHEAD_TELEGRAPH"
                self.boss_state_timer = config.OVERHEAD_SLAM_TELEGRAPH
                self.sound.play("slam_warning")

            for spin in self.adapter.pop_wheel_spins():
                self.wheel_target_deg += config.WHEEL_STEP_DEG
                self.wheel_flash_timer = 0.55
                self.boss_hp = min(self.level_cfg["boss_hp"], self.boss_hp + config.WHEEL_SPIN_HEAL)
                self.adapt_banner_text = f"{spin.banner_text} (+15 HP | {self.adapter.wheel_spins}/8)"
                self.adapt_banner_timer = 2.6
                self.sound.play("wheel_spin")
                self.camera.trigger_wheel_tilt()
                self.shockwaves.append(Shockwave3D(self.bx, 250.0, self.bz, 175.0, (255, 200, 40), 0.55, 0.55))
                self.particle_sys.spawn_wheel_dust(self.bx, 250.0, self.bz)

            self._update_boss(dt, is_guarding, is_crouching)

        if self.auto_follow_cam and not self.dragging_mouse and not (keys[pygame.K_LEFT] or keys[pygame.K_RIGHT]):
            desired_yaw = self.p_yaw + 0.22
            yaw_diff = ((desired_yaw - self.camera.yaw + math.pi) % math.tau) - math.pi
            self.camera.yaw += yaw_diff * min(1.0, v_dt * 2.2)

        tx = 0.42 * self.px + 0.58 * self.bx
        ty = 105.0 + self.py * 0.25
        tz = 0.42 * self.pz + 0.58 * self.bz
        self.camera.target = (
            self.camera.target[0] + (tx - self.camera.target[0]) * min(1.0, v_dt * 8.0),
            self.camera.target[1] + (ty - self.camera.target[1]) * min(1.0, v_dt * 8.0),
            self.camera.target[2] + (tz - self.camera.target[2]) * min(1.0, v_dt * 8.0),
        )

        self._update_visuals_only(v_dt)

        if self.sandbox_mode in ("BOSS FIGHT", "OVERDRIVE POWER", "ENDLESS SURVIVAL"):
            if self.boss_hp <= 0.0:
                if self.sandbox_mode == "ENDLESS SURVIVAL":
                    self.endless_wave += 1
                    self.boss_enraged = False
                    scale = 1.0 + 0.15 * (self.endless_wave - 1)
                    self.boss_hp = self.level_cfg["boss_hp"] * scale
                    self.player_hp = min(config.PLAYER_MAX_HP, self.player_hp + 60.0)
                    self.adapt_banner_text = f"WAVE {self.endless_wave}: MAHORAGA RETURNS!"
                    self.adapt_banner_timer = 2.8
                    self.sound.play("wheel_spin")
                elif self.level_idx < len(config.LEVELS) - 1:
                    self.level_idx += 1
                    self.boss_enraged = False
                    cfg = self.level_cfg
                    self.adapter.configure_level(cfg["max_res"], cfg["res_gain"])
                    self.boss_hp = cfg["boss_hp"]
                    self.player_hp = min(config.PLAYER_MAX_HP, self.player_hp + (config.PLAYER_MAX_HP - self.player_hp) * 0.5)
                    self.adapt_banner_text = f"LEVEL CLEAR! NEXT: {cfg['name']}"
                    self.adapt_banner_timer = 3.0
                else:
                    self.boss_hp = 0.0
                    self.match_over = "VICTORY"
                    score = (self.player_hp / config.PLAYER_MAX_HP) * 50 + self.black_flashes_landed * 15 + min(30, self.max_combo_count * 4) - self.fight_time * 0.2
                    rank = "S" if score >= 65 else ("A" if score >= 45 else ("B" if score >= 25 else "C"))
                    self._record_leaderboard(rank)
            elif self.player_hp <= 0.0:
                self.player_hp = 0.0
                self.match_over = "DEFEAT"
                self._record_leaderboard("D")

    def _update_projectiles(self, dt: float) -> None:
        alive: List[SlashProjectile3D] = []
        for proj in self.projectiles:
            proj.life -= dt
            if proj.life <= 0.0:
                continue
            proj.x += proj.vx * dt
            proj.z += proj.vz * dt
            if not proj.hit_boss and math.hypot(self.bx - proj.x, self.bz - proj.z) < proj.radius + 32.0:
                proj.hit_boss = True
                tech = "HOLLOW_PURPLE" if proj.is_purple else "CLEAVE"
                outcome = self.adapter.register_technique(tech, proj.damage)
                if proj.is_purple:
                    self.adapter.strip_resistances()
                    self.wheel_target_deg = 0.0
                    self.boss_state = "STAGGER"
                    self.boss_state_timer = 0.65
                    p_spd = math.hypot(proj.vx, proj.vz) or 1.0
                    self.b_vx += (proj.vx / p_spd) * 460.0
                    self.b_vz += (proj.vz / p_spd) * 460.0
                    self.floor_scars.append(FloorScar3D(self.bx, self.bz, 115.0, proj.yaw, (160, 32, 240), 4.0, 4.0))
                else:
                    p_spd = math.hypot(proj.vx, proj.vz) or 1.0
                    self.b_vx += (proj.vx / p_spd) * 180.0
                    self.b_vz += (proj.vz / p_spd) * 180.0
                self.boss_hp = max(0.0, self.boss_hp - outcome.damage_dealt)
                self.sound.play("combo_finisher" if proj.is_purple else "punch_heavy")
                self.shockwaves.append(Shockwave3D(self.bx, 4.0, self.bz, 280.0, proj.color, 0.45, 0.45))
                if not proj.is_purple:
                    continue
            if abs(proj.x) < config.WORLD_HALF_SIZE + 80.0 and abs(proj.z) < config.WORLD_HALF_SIZE + 80.0:
                alive.append(proj)
        self.projectiles = alive

    def _process_player_strike(self, token: str) -> None:
        now = time.perf_counter()
        self.last_detected_move = token
        self.total_punches_thrown += 1
        self.last_player_strike_time = self.elapsed
        self.player_punch_times.append(now)
        self.combo_buffer.append((now, token))
        exhausted = self.player_stamina < config.STAMINA_PUNCH_COST
        self.player_stamina = max(0.0, self.player_stamina - config.STAMINA_PUNCH_COST)

        if self.sandbox_mode == "TARGET RANGE":
            drill_name, seq = self.DRILLS[self.drill_idx]
            if token == seq[self.drill_step]:
                self.drill_step += 1
                if self.drill_step >= len(seq):
                    self.drills_completed += 1
                    self.drill_step = 0
                    self.drill_idx = (self.drill_idx + 1) % len(self.DRILLS)
                    self.active_combo_banner = f"DRILL COMPLETE: {drill_name}!"
                    self.active_combo_color = config.GOLD_BRIGHT
                    self.active_combo_timer = 1.4
                    self.sound.play("combo_finisher")
            else:
                self.drill_step = 1 if token == seq[0] else 0
            for bag in self.bags:
                if math.hypot(bag.x - self.px, bag.z - self.pz) <= config.STRIKE_REACH_3D + 25.0:
                    bag.hits += 1
                    bag.flash_timer = 0.16
                    dx_b, dz_b = bag.x - self.px, bag.z - self.pz
                    dl_b = math.hypot(dx_b, dz_b) or 1.0
                    bag.vel_x += (dx_b / dl_b) * 180.0
                    bag.vel_z += (dz_b / dl_b) * 180.0
                    self.particle_sys.spawn_hit_impact(bag.x, 145.0, bag.z, config.CYAN)
            self.sound.play("punch_heavy" if token in ("H_L", "H_R", "U") else "punch_light")
            return

        dist_to_boss = math.hypot(self.bx - self.px, self.bz - self.pz)
        if config.STRIKE_REACH_3D < dist_to_boss <= config.STRIKE_REACH_3D + 55.0:
            step = dist_to_boss - config.STRIKE_REACH_3D + 14.0
            self.px += ((self.bx - self.px) / dist_to_boss) * step
            self.pz += ((self.bz - self.pz) / dist_to_boss) * step
        elif dist_to_boss > config.STRIKE_REACH_3D + 55.0:
            if not self.keyboard_mode and self.has_energy_powers and self.player_energy >= config.CLEAVE_COST:
                self._trigger_cursed_cleave()
            else:
                self.sound.play("punch_light")
            return

        base_dmg = config.MOVE_DAMAGE.get(token, 10.0) * (config.AWAKENED_DAMAGE_MULT if self.awakened_mode else 1.0)
        if exhausted:
            base_dmg *= 0.60
        if self.parry_counter_timer > 0.0:
            base_dmg *= 1.60
            self.parry_counter_timer = 0.0
            self.floating_texts.append(FloatingText3D(self.bx, 200.0, self.bz, 40.0, "COUNTER HIT!", config.GOLD_BRIGHT, 0.9, 0.9))
        outcome = self.adapter.register_strike(token, base_dmg)
        ix, iy, iz = 0.5 * (self.px + self.bx), 145.0 + self.py, 0.5 * (self.pz + self.bz)

        if (outcome.parried or outcome.immune) and self.domain_timer <= 0.0:
            self.sound.play("parry")
            self.hitstop_timer = config.HITSTOP_DURATION
            self.cross_flares.append(((ix, iy, iz), config.GOLD_BRIGHT, 0.25, 0.25))
            self.particle_sys.spawn_sword_sparks(ix, iy, iz, config.GOLD_BRIGHT)
            self.floating_texts.append(FloatingText3D(ix, iy + 25.0, iz, 45.0, "ADAPTED! 0 DMG" if outcome.immune else "PARRIED!", config.GOLD_BRIGHT, 1.0, 1.0))
            if self.boss_aggressive:
                self.boss_state = "PARRY_COUNTER"
                self.boss_state_timer = 0.35
                self.boss_hit_resolved = False
            return

        dealt = base_dmg if self.domain_timer > 0.0 else outcome.damage_dealt
        self.total_hits += 1
        self.max_combo_count = max(self.max_combo_count, len(self.combo_buffer))
        if self.has_energy_powers:
            self.player_energy = min(config.MAX_ENERGY, self.player_energy + config.ENERGY_PER_HIT)
        self.boss_hp = max(0.0, self.boss_hp - dealt)
        is_heavy = token in ("H_L", "H_R", "U")
        self.sound.play("punch_heavy" if is_heavy else "punch_light")
        self.shake_intensity = max(self.shake_intensity, 10.5 if is_heavy else 6.0)
        if is_heavy:
            self.hitstop_timer = max(self.hitstop_timer, 0.03)
        # Physical punch lunge & knockback impulse
        kdx, kdz = self.bx - self.px, self.bz - self.pz
        kdl = math.hypot(kdx, kdz) or 1.0
        kb_force = 240.0 if token in ("H_L", "H_R", "U") else 145.0
        self.b_vx += (kdx / kdl) * kb_force
        self.b_vz += (kdz / kdl) * kb_force
        self.p_vx += (kdx / kdl) * 90.0
        self.p_vz += (kdz / kdl) * 90.0
        self.boss_poise = max(0.0, self.boss_poise - (28.0 if is_heavy else 18.0))
        if self.boss_state == "IDLE":
            self.boss_attack_cooldown = min(0.75, self.boss_attack_cooldown + (0.26 if is_heavy else 0.18))
        if self.boss_poise <= 0.0 and self.boss_state != "STAGGER" and not self.boss_hyper_armor:
            self.boss_poise = 100.0
            self.boss_hyper_armor = True
            self.boss_state = "STAGGER"
            self.boss_state_timer = 0.36
            self.floating_texts.append(FloatingText3D(self.bx, 235.0, self.bz, 32.0, "POISE BREAK!", config.GOLD_BRIGHT, 0.9, 0.9))
        spark_col = config.CYAN if outcome.resistance_applied < 0.35 else config.ORANGE
        self.particle_sys.spawn_hit_impact(ix, iy, iz, spark_col)
        self.shockwaves.append(Shockwave3D(ix, iy, iz, 95.0, spark_col, 0.25, 0.25))
        self.floating_texts.append(FloatingText3D(ix, iy + 20.0, iz, 40.0, f"-{int(round(dealt))}", spark_col, 0.8, 0.8))

        combo_info = None
        if len(self.combo_buffer) >= 4:
            combo_info = config.FOUR_HIT_COMBOS.get(tuple(t for _, t in list(self.combo_buffer)[-4:]))
        if combo_info is None and len(self.combo_buffer) >= 3:
            combo_info = config.COMBOS.get(tuple(t for _, t in list(self.combo_buffer)[-3:]))
        if combo_info is not None:
            self.boss_hp = max(0.0, self.boss_hp - combo_info["bonus_damage"])
            self.sound.play("combo_finisher")
            self.hitstop_timer = 0.06
            self.invert_flash_timer = 0.07
            self.slowmo_timer = 0.15
            self.camera.trigger_impact_swing(side=random.choice((-1, 1)))
            self.lightning_center = (ix, iy, iz)
            self.lightning_color = (255, 242, 178)
            self.lightning_core = (255, 255, 255)
            self.active_combo_banner = f"COMBO FINISHER: {combo_info['name'].upper()}!"
            self.active_combo_color = combo_info["color"]
            self.active_combo_timer = 1.6
            self.impact_bursts.append(ImpactBurst3D(ix, iy, iz, (255, 242, 178), 35, 580.0, 0.38, 0.38, random.randint(1, 9999)))
            self.shockwaves.append(Shockwave3D(ix, 3.0, iz, 240.0, (255, 242, 178), 0.45, 0.45))
            self.shockwaves.append(Shockwave3D(ix, 3.0, iz, 150.0, (255, 255, 255), 0.35, 0.35))
            self.boss_state = "STAGGER"
            self.boss_state_timer = 0.45
            self.b_vx += (kdx / kdl) * 260.0
            self.b_vz += (kdz / kdl) * 260.0
            self.combo_buffer.clear()

    def _get_boss_adapt_speed(self) -> Tuple[float, float]:
        """Return (adapt_progress 0..1, player_cadence_mult) so Mahoraga starts slow and ramps to player's speed."""
        time_prog = min(1.0, self.fight_time / 75.0)
        spin_prog = min(1.0, self.adapter.wheel_spins / float(config.TOTAL_ADAPTATION_SPINS))
        adapt_prog = min(1.0, 0.55 * time_prog + 0.45 * spin_prog + 0.25 * max(time_prog, spin_prog))

        player_mult = 1.0
        if len(self.player_punch_times) >= 3:
            pts = list(self.player_punch_times)
            intervals = [pts[i] - pts[i - 1] for i in range(1, len(pts)) if 0.08 <= (pts[i] - pts[i - 1]) <= 2.5]
            if intervals:
                avg_iv = sum(intervals) / len(intervals)
                # Faster player punches (smaller interval) -> higher multiplier (up to 1.55x)
                player_mult = max(0.75, min(1.55, 0.48 / max(0.22, avg_iv)))
        return adapt_prog, player_mult

    def _update_boss(self, dt: float, is_guarding: bool, is_crouching: bool) -> None:
        if not self.boss_aggressive:
            self.boss_state = "IDLE"
            return
        dx, dz = self.px - self.bx, self.pz - self.bz
        dist = math.hypot(dx, dz)
        cfg = self.level_cfg
        adapt_prog, player_mult = self._get_boss_adapt_speed()
        # Start slow (0.58x) -> ramp smoothly up to player's speed (1.0..1.55x)
        boss_tempo = (0.58 + (1.05 * player_mult - 0.58) * adapt_prog) * (1.18 if self.boss_enraged else 1.0)

        # Smoothly rotate Mahoraga to face the player
        target_yaw = math.atan2(dx, dz)
        yaw_diff = (target_yaw - self.b_yaw + math.pi) % math.tau - math.pi
        self.b_yaw += yaw_diff * (1.0 - math.exp(-10.0 * dt))

        if self.boss_state == "IDLE":
            # Human-like randomized boxing footwork & rhythm scaling with boss_tempo
            self.boss_footwork_timer -= dt * boss_tempo
            if self.boss_footwork_timer <= 0.0:
                self.boss_footwork_timer = random.uniform(0.35, 0.90)
                self.boss_strafe_dir = random.choice((-1.0, 1.0, -0.5, 0.5, 0.0))
                if dist > 225.0 and random.random() < (0.35 + 0.40 * adapt_prog):
                    self.b_vx += (dx / max(1.0, dist)) * (210.0 * boss_tempo)
                    self.b_vz += (dz / max(1.0, dist)) * (210.0 * boss_tempo)
                elif dist < 130.0 and random.random() < 0.45:
                    self.b_vx -= (dx / max(1.0, dist)) * (160.0 * boss_tempo)
                    self.b_vz -= (dz / max(1.0, dist)) * (160.0 * boss_tempo)

            if dist > 165.0:
                self.bx += (dx / max(1.0, dist)) * cfg["stalk_speed"] * boss_tempo * dt
                self.bz += (dz / max(1.0, dist)) * cfg["stalk_speed"] * boss_tempo * dt

            strafe = (self.boss_strafe_dir * 88.0 + math.sin(self.elapsed * 2.6) * 28.0) * boss_tempo * dt
            self.bx += (-dz / max(1.0, dist)) * strafe
            self.bz += (dx / max(1.0, dist)) * strafe

            cd_rate = boss_tempo * (1.18 if self.adapter.predicted_move else 1.0)
            self.boss_attack_cooldown -= dt * cd_rate
            if self.boss_attack_cooldown <= 0.0 and dist <= 315.0:
                rep_combo = self.adapter.get_replicated_combo()
                windup_scale = max(0.38, min(1.08, 1.05 / max(0.55, boss_tempo)))
                if rep_combo and not is_guarding and random.random() < (0.28 + 0.35 * adapt_prog):
                    self.boss_combo_queue = rep_combo
                    tok = self.boss_combo_queue.pop(0)
                    self._start_replicated_boss_move(tok, windup_mult=0.58 * windup_scale)
                    seq_lbl = " -> ".join(config.MOVE_NAMES.get(t, t).split()[0] for t in rep_combo)
                    self.sound.play("mimic_chime")
                    self.floating_texts.append(FloatingText3D(self.bx, 255.0, self.bz, 30.0, f"MIMIC: {seq_lbl}", config.GOLD_BRIGHT, 1.1, 1.1))
                elif not is_guarding and random.random() < (0.25 + 0.45 * adapt_prog):
                    combos = (
                        ["L", "R"],
                        ["L", "R", "H_L"],
                        ["R", "H_L", "U"],
                        ["L", "H_R"],
                        ["H_L", "R"],
                        ["L", "U"],
                    )
                    self.boss_combo_queue = list(random.choice(combos))
                    tok = self.boss_combo_queue.pop(0)
                    self._start_replicated_boss_move(tok, windup_mult=random.uniform(0.48, 0.65) * windup_scale)
                else:
                    self.boss_combo_queue.clear()
                    atk_type, arm = self.adapter.choose_attack_strategy(is_guarding, dist, random.random())
                    if atk_type == "OVERHEAD_TELEGRAPH":
                        self.boss_state = "OVERHEAD_TELEGRAPH"
                        self.boss_state_timer = max(0.68, 0.78 * windup_scale)
                        self.boss_windup_total = self.boss_state_timer
                        self.sound.play("warning_tone")
                    else:
                        self.boss_attack_type = atk_type
                        self.boss_strike_arm = arm
                        self.boss_move_token = "R" if arm == "RIGHT" else "L"
                        self.boss_state = "WINDUP"
                        self.boss_state_timer = max(0.52, random.uniform(0.46, 0.60) * windup_scale)
                        self.boss_windup_total = self.boss_state_timer
        elif self.boss_state == "WINDUP":
            if dist > 170.0:
                self.bx += (dx / max(1.0, dist)) * cfg["stalk_speed"] * 1.15 * boss_tempo * dt
                self.bz += (dz / max(1.0, dist)) * cfg["stalk_speed"] * 1.15 * boss_tempo * dt
            self.boss_state_timer -= dt
            if self.boss_state_timer <= 0.0:
                self.boss_state = "STRIKE"
                self.boss_state_timer = 0.18
                if dist > 90.0:
                    self.b_vx += (dx / max(1.0, dist)) * 320.0
                    self.b_vz += (dz / max(1.0, dist)) * 320.0
                is_sword = self.boss_attack_type in ("GOLD", "WORLD_SLASH")
                reach = (275.0 * config.SWORD_REACH_MULT) if is_sword else 280.0
                if self.boss_attack_type == "WORLD_SLASH":
                    reach += 45.0
                    self.cross_flares.append(((self.px, 130.0 + self.py, self.pz), config.CRIMSON, 0.28, 0.28))
                    self.floor_scars.append(FloorScar3D(self.px, self.pz, 95.0, self.b_yaw, config.CRIMSON, 3.8, 3.8))
                if dist <= reach:
                    dmg = cfg["damage"] * (1.25 if self.boss_attack_type == "WORLD_SLASH" else 1.0)
                    self._resolve_boss_hit(dmg, self.boss_attack_type == "WORLD_SLASH", is_guarding, is_crouching, is_sword)
        elif self.boss_state in ("STRIKE", "PARRY_COUNTER", "OVERHEAD_SLAM", "STAGGER"):
            self.boss_state_timer -= dt
            if self.boss_state == "PARRY_COUNTER" and not self.boss_hit_resolved and self.boss_state_timer <= 0.14:
                self.boss_hit_resolved = True
                if dist <= 265.0:
                    self._resolve_boss_hit(cfg["counter_damage"], False, is_guarding, is_crouching, False)
            if self.boss_state_timer <= 0.0:
                if self.boss_state == "STRIKE" and self.boss_combo_queue and dist <= 290.0 * config.SWORD_REACH_MULT:
                    next_tok = self.boss_combo_queue.pop(0)
                    chain_mult = max(0.28, 0.56 - 0.24 * adapt_prog) / max(0.65, player_mult)
                    self._start_replicated_boss_move(next_tok, windup_mult=chain_mult)
                else:
                    self.boss_combo_queue.clear()
                    self.boss_hyper_armor = False
                    self.boss_state = "IDLE"
                    base_cd = random.uniform(0.32, 0.78)
                    self.boss_attack_cooldown = max(0.18, base_cd / max(0.55, boss_tempo))
        elif self.boss_state == "OVERHEAD_TELEGRAPH":
            if self.boss_enraged and dist > 180.0:
                self.bx += (dx / max(1.0, dist)) * 260.0 * dt
                self.bz += (dz / max(1.0, dist)) * 260.0 * dt
            self.boss_state_timer -= dt
            if self.boss_state_timer <= 0.0:
                self.boss_state = "OVERHEAD_SLAM"
                self.boss_state_timer = 0.35
                self.sound.play("slam_hit")
                self.floor_scars.append(FloorScar3D(self.px, self.pz, 105.0, self.b_yaw, config.CRIMSON, 3.8, 3.8))
                if dist <= 320.0:
                    self._resolve_boss_hit(cfg["slam_damage"], True, is_guarding, is_crouching, False)

    def _start_replicated_boss_move(self, token: str, windup_mult: float = 1.0) -> None:
        self.boss_move_token = token
        if token in ("R", "H_R"):
            self.boss_strike_arm = "RIGHT"
            self.boss_attack_type = "GOLD"
        else:
            self.boss_strike_arm = "LEFT"
            self.boss_attack_type = "BLUE"
        self.boss_state = "WINDUP"
        self.boss_state_timer = max(0.52, config.BOSS_HEAVY_WINDUP * windup_mult)
        self.boss_windup_total = self.boss_state_timer

    def _resolve_boss_hit(self, dmg: float, unblockable: bool, is_guarding: bool, is_crouching: bool, sword: bool) -> None:
        ddx, ddz = self.px - self.bx, self.pz - self.bz
        ddl = math.hypot(ddx, ddz) or 1.0
        nx, nz = ddx / ddl, ddz / ddl

        # Active real-life dodge: Shift Dash OR Duck/Crouch OR Lateral Slip/Lean (+ 0.20s combo-cancel grace)
        cancel_grace = (self.elapsed - self.last_player_strike_time) <= 0.20
        slip_thresh = 0.25 if cancel_grace else 0.35
        slipped = (not unblockable) and abs(self.player_lean_x) >= slip_thresh
        ducked = is_crouching
        if self.dash_invuln_timer > 0.0 or slipped or ducked:
            self.kb_active_move = None
            self.webcam_punch_anim = None
            if self.dodge_cooldown <= 0.0:
                self.dodge_cooldown = 0.35
                if self.has_energy_powers:
                    self.player_energy = min(config.MAX_ENERGY, self.player_energy + 12.0)
                self.sound.play("dash")
                self.slowmo_timer = max(self.slowmo_timer, 0.10)
                label = "DUCK DODGE!" if ducked else ("SLIP DODGE!" if slipped else "PERFECT DODGE!")
                self.floating_texts.append(FloatingText3D(self.px, 185.0 + self.py, self.pz, 40.0, label, config.CYAN, 0.9, 0.9))
                # Snappy lateral slip velocity perpendicular to Mahoraga
                side = -1.0 if self.player_lean_x < 0 else 1.0
                self.p_vx += (-nz * side) * 240.0
                self.p_vz += (nx * side) * 240.0
            return

        if unblockable:
            self.player_hp = max(0.0, self.player_hp - dmg)
            self.p_vx += nx * 380.0
            self.p_vz += nz * 380.0
            self.p_vy = max(self.p_vy, 135.0)
            self.shake_intensity = max(self.shake_intensity, 26.0)
            self.hitstop_timer = max(self.hitstop_timer, 0.06)
            self.damage_flash_timer = 0.30
            self.camera.trigger_impact_swing(side=random.choice((-1, 1)))
            self.particle_sys.spawn_hit_impact(self.px, 135.0 + self.py, self.pz, config.CRIMSON)
            self.floating_texts.append(FloatingText3D(self.px, 180.0, self.pz, 40.0, f"SLAM -{int(dmg)}!", config.CRIMSON, 1.0, 1.0))
        elif is_guarding:
            # Active Player Parry window (0.24s after raising guard)
            if (self.elapsed - self.guard_start_time) <= 0.24:
                self.sound.play("parry")
                self.hitstop_timer = 0.06
                self.boss_state = "STAGGER"
                self.boss_state_timer = 0.65
                self.parry_counter_timer = 1.4
                if self.has_energy_powers:
                    self.player_energy = min(config.MAX_ENERGY, self.player_energy + 20.0)
                self.cross_flares.append(((self.px, 135.0 + self.py, self.pz), config.GOLD_BRIGHT, 0.28, 0.28))
                self.particle_sys.spawn_sword_sparks(self.px, 135.0 + self.py, self.pz, config.GOLD_BRIGHT)
                self.floating_texts.append(FloatingText3D(self.px, 185.0 + self.py, self.pz, 45.0, "PARRY! COUNTER READY!", config.GOLD_BRIGHT, 1.0, 1.0))
                return
            chip = dmg * config.SWORD_CHIP_RATIO if sword else 0.0
            self.player_hp = max(0.0, self.player_hp - chip)
            self.p_vx += nx * 150.0
            self.p_vz += nz * 150.0
            self.shake_intensity = max(self.shake_intensity, 10.0 if sword else 6.0)
            self.hitstop_timer = max(self.hitstop_timer, 0.025)
            self.sound.play("guard_block")
            if sword:
                self.cross_flares.append(((self.px, 135.0 + self.py, self.pz), config.GOLD_BRIGHT, 0.25, 0.25))
                self.particle_sys.spawn_sword_sparks(self.px, 135.0 + self.py, self.pz, config.GOLD_BRIGHT)
        else:
            self.player_hp = max(0.0, self.player_hp - dmg)
            self.p_vx += nx * 300.0
            self.p_vz += nz * 300.0
            self.shake_intensity = max(self.shake_intensity, 18.0)
            self.hitstop_timer = max(self.hitstop_timer, 0.045)
            self.damage_flash_timer = 0.22
            self.camera.trigger_impact_swing(side=random.choice((-1, 1)))
            self.particle_sys.spawn_hit_impact(self.px, 135.0 + self.py, self.pz, config.CRIMSON)
            self.sound.play("punch_heavy")

    def _update_visuals_only(self, dt: float) -> None:
        diff = self.wheel_target_deg - self.wheel_angle_deg
        self.wheel_angle_deg += diff * (1.0 - math.exp(-7.5 * dt)) if abs(diff) > 0.05 else diff
        if self.adapter.wheel_frozen_timer <= 0.0:
            self.wheel_idle_deg = (self.wheel_idle_deg + 8.0 * dt) % 360.0
        self.wheel_flash_timer = max(0.0, self.wheel_flash_timer - dt)
        self.adapt_banner_timer = max(0.0, self.adapt_banner_timer - dt)
        self.active_combo_timer = max(0.0, self.active_combo_timer - dt)
        self.shake_intensity = max(0.0, self.shake_intensity - config.SCREEN_SHAKE_DECAY * dt)
        self.invert_flash_timer = max(0.0, self.invert_flash_timer - dt)
        self.damage_flash_timer = max(0.0, self.damage_flash_timer - dt)
        self.camera.update_cinematics(dt)
        self._update_boss_pose_smoothing(dt)
        self.particle_sys.update(dt)

        self.shockwaves = [sw for sw in self.shockwaves if (setattr(sw, "life", sw.life - dt) or True) and sw.life > 0.0]
        self.impact_bursts = [ib for ib in self.impact_bursts if (setattr(ib, "life", ib.life - dt) or True) and ib.life > 0.0]
        self.floating_texts = [ft for ft in self.floating_texts if (setattr(ft, "life", ft.life - dt) or True) and ft.life > 0.0]
        self.floor_scars = [sc for sc in self.floor_scars if (setattr(sc, "life", sc.life - dt) or True) and sc.life > 0.0]
        self.cross_flares = [(p, c, l - dt, m) for p, c, l, m in self.cross_flares if l - dt > 0.0]

    def _update_boss_pose_smoothing(self, dt: float) -> None:
        sx = math.sin(self.elapsed * 4.8) * 10.0
        sy = math.cos(self.elapsed * 5.6) * 7.0
        t_rec = -24.0 if self.boss_state == "STAGGER" else (32.0 if self.boss_state in ("STRIKE", "PARRY_COUNTER") else 0.0)
        tl_el: Vec3 = (-60.0 + sx, 152.0 + sy, 20.0)
        tl_wr: Vec3 = (-26.0 + sx, 162.0 + sy, 58.0) if self.adapter.predicted_move else (-44.0 + sx, 134.0 + sy, 46.0)
        tr_el: Vec3 = (60.0 - sx, 150.0 - sy, 18.0)
        tr_wr: Vec3 = (46.0 - sx, 128.0 - sy, 48.0)
        if self.boss_state == "WINDUP":
            wp = max(0.0, min(1.0, 1.0 - self.boss_state_timer / max(0.1, self.boss_windup_total)))
            ease_out = 1.0 - (1.0 - min(1.0, wp / 0.72)) ** 2
            t_rec = -18.0 * ease_out
            if self.boss_move_token == "H_L":
                tl_el, tl_wr = (-98.0, 176.0, 2.0), (-108.0, 182.0, 26.0)
            elif self.boss_move_token == "H_R":
                tr_el, tr_wr = (98.0, 176.0, 2.0), (108.0, 182.0, 26.0)
            elif self.boss_move_token == "U":
                tl_el, tl_wr = (-58.0, 114.0, 6.0), (-44.0, 90.0, 20.0)
            elif self.boss_strike_arm == "LEFT":
                tl_el, tl_wr = (-70.0, 196.0, -14.0), (-56.0, 218.0, -26.0)
            else:
                tr_el, tr_wr = (68.0, 202.0, -10.0), (58.0, 226.0, -22.0)
        elif self.boss_state in ("STRIKE", "PARRY_COUNTER"):
            if self.boss_move_token == "H_L" and self.boss_state == "STRIKE":
                tl_el, tl_wr = (-18.0, 172.0, 88.0), (24.0, 168.0, 126.0)
            elif self.boss_move_token == "H_R" and self.boss_state == "STRIKE":
                tr_el, tr_wr = (18.0, 172.0, 88.0), (-24.0, 168.0, 126.0)
            elif self.boss_move_token == "U" and self.boss_state == "STRIKE":
                tl_el, tl_wr = (-26.0, 186.0, 70.0), (-6.0, 232.0, 106.0)
            elif self.boss_strike_arm == "LEFT" and self.boss_state == "STRIKE":
                tl_el, tl_wr = (-34.0, 154.0, 78.0), (-10.0, 144.0, 134.0)
            else:
                tr_el, tr_wr = (36.0, 152.0, 76.0), (12.0, 140.0, 130.0)
        elif self.boss_state == "OVERHEAD_TELEGRAPH":
            t_rec = -14.0
            tl_el, tl_wr = (-42.0, 248.0, 10.0), (-22.0, 290.0, 24.0)
            tr_el, tr_wr = (42.0, 250.0, 10.0), (22.0, 292.0, 24.0)
        elif self.boss_state == "OVERHEAD_SLAM":
            tl_el, tl_wr = (-24.0, 112.0, 82.0), (-12.0, 38.0, 132.0)
            tr_el, tr_wr = (24.0, 110.0, 82.0), (12.0, 35.0, 135.0)
        adapt_prog, player_mult = self._get_boss_adapt_speed()
        is_snap = self.boss_state in ("STRIKE", "OVERHEAD_SLAM", "PARRY_COUNTER")
        arm_rate = 38.0 if is_snap else (14.0 + (26.0 * min(1.3, player_mult) - 14.0) * adapt_prog)
        k = 1.0 - math.exp(-arm_rate * dt)
        self._boss_recoil += (t_rec - self._boss_recoil) * k
        self._boss_l_el = tuple(c + (t - c) * k for c, t in zip(self._boss_l_el, tl_el))  # type: ignore
        self._boss_l_wr = tuple(c + (t - c) * k for c, t in zip(self._boss_l_wr, tl_wr))  # type: ignore
        self._boss_r_el = tuple(c + (t - c) * k for c, t in zip(self._boss_r_el, tr_el))  # type: ignore
        self._boss_r_wr = tuple(c + (t - c) * k for c, t in zip(self._boss_r_wr, tr_wr))  # type: ignore

    def _local_to_world(self, ox: float, oy: float, oz: float, yaw: float, lx: float, ly: float, lz: float) -> Vec3:
        cy, sy = math.cos(yaw), math.sin(yaw)
        return (ox + lx * cy + lz * sy, oy + ly, oz - lx * sy + lz * cy)

    def _render(self, snapshot: PoseSnapshot) -> None:
        if self.shake_intensity > 0.2:
            self.camera.shake_x = random.uniform(-self.shake_intensity, self.shake_intensity)
            self.camera.shake_y = random.uniform(-self.shake_intensity, self.shake_intensity)
        else:
            self.camera.shake_x = 0.0
            self.camera.shake_y = 0.0

        self.camera.update_basis()
        self.dq.clear()

        if self.invert_flash_timer > 0.0:
            bg = (242, 242, 248) if int(self.invert_flash_timer * 60) % 2 == 0 else (10, 10, 14)
        elif self.domain_timer > 0.0:
            bg = (4, 4, 10)
        else:
            bg = config.BG_COLOR
        self.screen.fill(bg)

        lim = config.WORLD_HALF_SIZE
        lvl_grid, lvl_edge = config.LEVEL_THEMES[min(self.level_idx, len(config.LEVEL_THEMES) - 1)]
        pulse_col = self.arena_pulse_color if self.arena_pulse_timer > 0.0 else lvl_edge
        grid_col = (120, 45, 195) if self.domain_timer > 0.0 else lvl_grid
        edge_col = (175, 70, 245) if self.domain_timer > 0.0 else pulse_col
        v = -lim
        while v <= lim + 1.0:
            is_edge = abs(abs(v) - lim) < 1.0
            col = edge_col if is_edge else grid_col
            self.dq.add_line((v, 0.0, -lim), (v, 0.0, lim), col, 4.0 if is_edge else 1.5)
            self.dq.add_line((-lim, 0.0, v), (lim, 0.0, v), col, 4.0 if is_edge else 1.5)
            v += config.GRID_STEP_3D

        # Center Dojo Circles & Persistent Floor Scars
        ring_col = config.CRIMSON if self.domain_timer > 0.0 else (config.GOLD if self.awakened_mode else lvl_edge)
        self.dq.add_floor_ring((0.0, 1.0, 0.0), 210.0, ring_col, segments=32, world_width=3.5)
        self.dq.add_floor_ring((0.0, 1.0, 0.0), 110.0, grid_col, segments=24, world_width=2.0)
        for sc in self.floor_scars:
            sa = int(155 * max(0.05, sc.life / sc.max_life))
            fx_s, fz_s = math.sin(sc.yaw) * sc.radius, math.cos(sc.yaw) * sc.radius
            rx_s, rz_s = math.cos(sc.yaw) * sc.radius * 0.55, -math.sin(sc.yaw) * sc.radius * 0.55
            self.dq.add_alpha_line((sc.x - fx_s, 1.2, sc.z - fz_s), (sc.x + fx_s, 1.2, sc.z + fz_s), sc.color, 4.0, alpha=sa)
            self.dq.add_alpha_line((sc.x - rx_s, 1.2, sc.z - rz_s), (sc.x + rx_s, 1.2, sc.z + rz_s), sc.color, 3.0, alpha=sa)
            self.dq.add_floor_ring((sc.x, 1.2, sc.z), sc.radius * 0.65, sc.color, segments=16, world_width=2.0)

        # 3-Tier Glowing Ring Ropes & 4 Corner Pillars + Vertical Light Beams
        corners = [(-lim, -lim), (lim, -lim), (lim, lim), (-lim, lim)]
        rope_col = config.CRIMSON if self.domain_timer > 0.0 else config.CYAN_DIM
        for ry in (62.0, 118.0, 174.0):
            for idx in range(4):
                c1, c2 = corners[idx], corners[(idx + 1) % 4]
                self.dq.add_alpha_line((c1[0], ry, c1[1]), (c2[0], ry, c2[1]), rope_col, 2.5, alpha=145)
        for cx_p, cz_p in corners:
            self.dq.add_box((cx_p, 115.0, cz_p), (22.0, 230.0, 22.0), (16, 22, 34), config.CYAN_DIM)
            self.dq.add_glow_line((cx_p, 230.0, cz_p), (cx_p, 480.0, cz_p), config.CRIMSON if self.domain_timer > 0.0 else config.CYAN, world_width=10.0, alpha=70)

        # Torii Gates (with Gold Crossbeams & Domain Expansion rising glow)
        torii_y_off = 0.0
        if self.domain_timer > 0.0:
            torii_y_off = -290.0 * (1.0 - min(1.0, (config.DOMAIN_DURATION - self.domain_timer) / 0.70))
        gd = lim + 115.0
        for gx, gz, along_x in ((0.0, gd, True), (0.0, -gd, True), (gd, 0.0, False), (-gd, 0.0, False)):
            sp = 110.0
            top_y, beam_y, bot_y = 270.0 + torii_y_off, 280.0 + torii_y_off, max(0.0, torii_y_off)
            sub_y = 225.0 + torii_y_off
            if along_x:
                p_l, p_r = (gx - sp, bot_y, gz), (gx + sp, bot_y, gz)
                t_l, t_r = (gx - sp, top_y, gz), (gx + sp, top_y, gz)
                b_l, b_r = (gx - sp * 1.24, beam_y, gz), (gx + sp * 1.24, beam_y, gz)
                s_l, s_r = (gx - sp * 1.08, sub_y, gz), (gx + sp * 1.08, sub_y, gz)
            else:
                p_l, p_r = (gx, bot_y, gz - sp), (gx, bot_y, gz + sp)
                t_l, t_r = (gx, top_y, gz - sp), (gx, top_y, gz + sp)
                b_l, b_r = (gx, beam_y, gz - sp * 1.24), (gx, beam_y, gz + sp * 1.24)
                s_l, s_r = (gx, sub_y, gz - sp * 1.08), (gx, sub_y, gz + sp * 1.08)
            if top_y > 5.0:
                self.dq.add_line(p_l, t_l, config.CRIMSON_DARK, 10.0)
                self.dq.add_line(p_r, t_r, config.CRIMSON_DARK, 10.0)
                self.dq.add_line(b_l, b_r, config.CRIMSON, 12.0)
                self.dq.add_line(s_l, s_r, config.GOLD, 5.0)
                if self.domain_timer > 0.0:
                    self.dq.add_glow_line(b_l, b_r, config.CRIMSON, world_width=24.0, alpha=110)

        # Expanding Translucent Cyan Geodesic Dome (#32E6FF, alpha=75) over 0.8s
        if self.domain_dome_timer > 0.0:
            dome_prog = 1.0 - (self.domain_dome_timer / 0.80)
            dome_r = 55.0 + 360.0 * dome_prog
            self.dq.add_geodesic_dome((self.px, 0.0, self.pz), dome_r, color=(50, 230, 255), alpha=75)

        # 4 Floating Outer Monoliths
        for idx, (mx, mz) in enumerate(((-lim - 150.0, -lim - 150.0), (lim + 150.0, -lim - 150.0), (lim + 150.0, lim + 150.0), (-lim - 150.0, lim + 150.0))):
            bob_y = 185.0 + math.sin(self.elapsed * 1.6 + idx * 1.5) * 18.0
            self.dq.add_box((mx, bob_y, mz), (38.0, 140.0, 38.0), (14, 18, 30), config.VIOLET if self.domain_timer > 0.0 else config.CYAN_DIM)

        # Ambient Drifting Embers
        for em in self.embers:
            ex = em.x + math.sin(self.elapsed * 1.5 + em.drift_phase) * 18.0
            self.dq.add_alpha_sphere((ex, em.y, em.z), 3.2, em.color, alpha=115)

        # 3D Heavy Bags (Target Range)
        for bag in self.bags:
            anchor = (bag.x, 260.0, bag.z)
            top_pt = (bag.x + bag.sway_x * 0.4, 210.0, bag.z + bag.sway_z * 0.4)
            bot_pt = (bag.x + bag.sway_x, 90.0, bag.z + bag.sway_z)
            self.dq.add_line(anchor, top_pt, config.GRAY, 3.0)
            b_col = config.GOLD if bag.flash_timer > 0.0 else (28, 34, 48)
            self.dq.add_tapered_capsule(top_pt, bot_pt, 26.0, 28.0, b_col, config.CYAN, 2)
            self.dq.add_text((bag.x + bag.sway_x, 232.0, bag.z + bag.sway_z), f"HITS: {bag.hits}", self.font_xs, config.CYAN)

        self._queue_player(snapshot)
        if self.sandbox_mode != "TARGET RANGE":
            self._queue_boss()

        for proj in self.projectiles:
            if proj.is_purple:
                p_pos = (proj.x, proj.y, proj.z)
                fx_p, fz_p = math.sin(proj.yaw), math.cos(proj.yaw)
                tail_pos = (proj.x - fx_p * 180.0, proj.y, proj.z - fz_p * 180.0)
                self.dq.add_glow_line(tail_pos, p_pos, (160, 32, 240), world_width=46.0, alpha=130)
                self.dq.add_glow_sphere(p_pos, proj.radius * 1.15, (160, 32, 240), alpha=150)
                self.dq.add_sphere(p_pos, proj.radius * 0.65, (15, 5, 25), (160, 32, 240), 3)
            else:
                self.dq.add_crescent_slash((proj.x, proj.y, proj.z), proj.yaw, radius=proj.radius * 1.35, color_core=(230, 255, 255), color_edge=proj.color)

        for pos, col, life, max_l in self.cross_flares:
            self.dq.add_cross_slash_flare(pos, col, size_px=68.0, intensity=max(0.1, life / max_l))
        for sw in self.shockwaves:
            r_cur = max(10.0, sw.max_radius * (1.0 - sw.life / sw.max_life))
            for i in range(24):
                a1, a2 = i * (math.tau / 24), (i + 1) * (math.tau / 24)
                self.dq.add_glow_line((sw.x + math.cos(a1) * r_cur, sw.y, sw.z + math.sin(a1) * r_cur), (sw.x + math.cos(a2) * r_cur, sw.y, sw.z + math.sin(a2) * r_cur), sw.color, 10.0, int(110 * (sw.life / sw.max_life)))
        for ib in self.impact_bursts:
            core_c = (255, 230, 234) if ib.rays == 45 else (255, 255, 255)
            self.dq.add_impact_beams((ib.x, ib.y, ib.z), ib.color, rays=ib.rays, screen_radius=ib.radius, intensity=max(0.05, ib.life / ib.max_life), seed=ib.seed, core_color=core_c)
        for ft in self.floating_texts:
            self.dq.add_text((ft.x, ft.y, ft.z), ft.text, self.font_md, ft.color)

        if self.domain_timer > 0.0:
            self.dq.add_speed_lines((self.px, 125.0 + self.py, self.pz), config.CRIMSON, count=24, seed=int(self.elapsed * 20))
        elif snapshot.purple_hold_progress > 0.08:
            self.dq.add_speed_lines((self.px, 130.0 + self.py, self.pz), config.VIOLET, count=20, seed=int(self.elapsed * 24))
        if self.invert_flash_timer > 0.0 and self.lightning_center is not None:
            self.dq.add_lightning_arcs(self.lightning_center, self.lightning_color, bolt_count=7, screen_radius=320.0, seed=int(self.elapsed * 1000), core_color=self.lightning_core)

        self.dq.flush(self.screen)
        self.particle_sys.render(self.screen, self.camera)
        if self.on_title_screen:
            self._draw_title_screen(snapshot)
        else:
            self._draw_hud(snapshot)
            if self.calibrating:
                self._draw_calibration_overlay()
            if self.match_over is not None:
                self._draw_match_over_overlay()
        pygame.display.flip()

    def _queue_player(self, snapshot: PoseSnapshot) -> None:
        if not self.keyboard_mode and snapshot.pose_detected:
            lms = snapshot.landmarks
            if self.seat_mode and "left_shoulder" in lms and "right_shoulder" in lms:
                ax = 0.5 * (lms["left_shoulder"][0] + lms["right_shoulder"][0])
                ay = 0.5 * (lms["left_shoulder"][1] + lms["right_shoulder"][1])
                base_y = 152.0
            else:
                ax = 0.5 * (lms["left_hip"][0] + lms["right_hip"][0]) if "left_hip" in lms else 0.5
                ay = 0.5 * (lms["left_hip"][1] + lms["right_hip"][1]) if "left_hip" in lms else 0.65
                base_y = 85.0
            joints = {
                k: self._local_to_world(
                    self.px, self.py, self.pz, self.p_yaw,
                    (nx - ax) * 260.0, base_y - (ny - ay) * 260.0, 14.0 if "wrist" in k else 0.0,
                )
                for k, (nx, ny) in lms.items()
            }
            if self.seat_mode:
                joints["left_hip"] = self._local_to_world(self.px, self.py, self.pz, self.p_yaw, -18.0, 88.0, 0.0)
                joints["right_hip"] = self._local_to_world(self.px, self.py, self.pz, self.p_yaw, 18.0, 88.0, 0.0)
            is_guarding = snapshot.is_guarding
        else:
            crouch = -42.0 if self.kb_crouching else 0.0
            sh_y = 156.0 + crouch
            ext = math.sin(math.pi * (1.0 - self.kb_move_timer / self.kb_move_duration)) if (self.kb_active_move and self.kb_move_duration > 0) else 0.0
            mv = self.kb_active_move
            l_el, l_wr = (-26.0, sh_y - 24.0, 10.0), (-14.0, sh_y - 4.0, 28.0)
            r_el, r_wr = (26.0, sh_y - 24.0, 10.0), (14.0, sh_y - 4.0, 28.0)
            lean_fwd = 0.0
            if mv == "L":
                lean_fwd = 10.0 * ext
                l_el = (-18.0, sh_y - 10.0, 28.0 * ext + 10.0)
                l_wr = (-8.0 + 8.0 * ext, sh_y + 2.0, 30.0 + 86.0 * ext)
            elif mv == "R":
                lean_fwd = 12.0 * ext
                r_el = (18.0, sh_y - 10.0, 30.0 * ext + 10.0)
                r_wr = (8.0 - 8.0 * ext, sh_y + 2.0, 30.0 + 92.0 * ext)
            elif mv == "H_L":
                lean_fwd = 14.0 * ext
                l_el = (-44.0 + 26.0 * ext, sh_y - 4.0, 12.0 + 46.0 * ext)
                l_wr = (-42.0 + 54.0 * ext, sh_y + 6.0, 18.0 + 76.0 * ext)
            elif mv == "H_R":
                lean_fwd = 14.0 * ext
                r_el = (44.0 - 26.0 * ext, sh_y - 4.0, 12.0 + 46.0 * ext)
                r_wr = (42.0 - 54.0 * ext, sh_y + 6.0, 18.0 + 76.0 * ext)
            elif mv == "U":
                lean_fwd = 12.0 * ext
                r_el = (22.0 - 8.0 * ext, sh_y - 28.0 + 22.0 * ext, 18.0 + 34.0 * ext)
                r_wr = (10.0 - 6.0 * ext, sh_y - 22.0 + 64.0 * ext, 26.0 + 56.0 * ext)
            elif mv == "BF":
                lean_fwd = 22.0 * ext
                r_el = (14.0, sh_y - 6.0, 44.0 * ext + 12.0)
                r_wr = (4.0, sh_y + 6.0, 36.0 + 114.0 * ext)
            if self.kb_guarding:
                l_wr, r_wr = (-10.0, sh_y + 24.0, 26.0), (10.0, sh_y + 24.0, 26.0)
            pts = {
                "nose": (0.0, sh_y + 28.0, 6.0 + lean_fwd),
                "left_shoulder": (-22.0, sh_y, lean_fwd * 0.7),
                "right_shoulder": (22.0, sh_y, lean_fwd * 0.7),
                "left_elbow": l_el,
                "right_elbow": r_el,
                "left_wrist": l_wr,
                "right_wrist": r_wr,
                "left_hip": (-16.0, 88.0 + crouch, 0.0),
                "right_hip": (16.0, 88.0 + crouch, 0.0),
            }
            joints = {k: self._local_to_world(self.px, self.py, self.pz, self.p_yaw, *v) for k, v in pts.items()}
            is_guarding = self.kb_guarding

        # Mudra Pose snap when charging Hollow Purple or Domain Expansion
        charging_purple = snapshot.purple_hold_progress > 0.04
        charging_domain = snapshot.domain_hold_progress > 0.04
        if (charging_purple or charging_domain) and "left_shoulder" in joints and "right_shoulder" in joints:
            l_sh, r_sh = joints["left_shoulder"], joints["right_shoulder"]
            chest_c = (0.5 * (l_sh[0] + r_sh[0]), 0.5 * (l_sh[1] + r_sh[1]) - 8.0, 0.5 * (l_sh[2] + r_sh[2]))
            fwd_x, fwd_z = math.sin(self.p_yaw), math.cos(self.p_yaw)
            rt_x, rt_z = math.cos(self.p_yaw), -math.sin(self.p_yaw)
            if charging_purple:
                joints["left_wrist"] = (chest_c[0] + fwd_x * 30.0 - rt_x * 6.0, chest_c[1] + 4.0, chest_c[2] + fwd_z * 30.0 - rt_z * 6.0)
                joints["right_wrist"] = (chest_c[0] + fwd_x * 30.0 + rt_x * 6.0, chest_c[1] + 4.0, chest_c[2] + fwd_z * 30.0 + rt_z * 6.0)
            else:
                joints["left_wrist"] = (chest_c[0] + fwd_x * 16.0 - rt_x * 14.0, chest_c[1] + 42.0, chest_c[2] + fwd_z * 16.0 - rt_z * 14.0)
                joints["right_wrist"] = (chest_c[0] + fwd_x * 16.0 + rt_x * 14.0, chest_c[1] + 42.0, chest_c[2] + fwd_z * 16.0 + rt_z * 14.0)

        # Ensure knees and feet exist from hip anchors so legs always render
        for side, sx in (("left", -18.0), ("right", 18.0)):
            hk = f"{side}_hip"
            kk = f"{side}_knee"
            fk = f"{side}_foot"
            hip_pt = joints.get(hk, self._local_to_world(self.px, self.py, self.pz, self.p_yaw, sx, 88.0, 0.0))
            if kk not in joints:
                joints[kk] = (hip_pt[0], max(42.0, hip_pt[1] * 0.52), hip_pt[2] + math.cos(self.p_yaw) * 6.0)
            if fk not in joints:
                joints[fk] = (hip_pt[0], max(4.0, self.py), hip_pt[2] - math.cos(self.p_yaw) * 4.0)

        col_in = config.GOLD_BRIGHT if self.awakened_mode else config.CYAN
        fill = (28, 22, 46) if self.awakened_mode else (18, 28, 42)
        if self.dash_invuln_timer > 0.0:
            col_in = config.WHITE

        # Concentric Cyan (#00E5FF) ground rings under player + Awakened orbiting ring & 3 orbs
        self.dq.add_floor_ring((self.px, 1.5, self.pz), 44.0, (0, 229, 255), segments=24, world_width=2.8)
        self.dq.add_floor_ring((self.px, 1.5, self.pz), 26.0, (0, 229, 255), segments=20, world_width=1.8)
        if self.awakened_mode:
            self.dq.add_floor_ring((self.px, 3.0, self.pz), 58.0, config.GOLD, segments=24, world_width=3.0)
            for oi in range(3):
                oa = self.elapsed * 3.4 + oi * (math.tau / 3.0)
                orb_pt = (self.px + math.cos(oa) * 46.0, self.py + 125.0 + math.sin(oa * 2.0) * 14.0, self.pz + math.sin(oa) * 46.0)
                self.dq.add_glow_sphere(orb_pt, 10.0, config.GOLD_BRIGHT, alpha=110)
                self.dq.add_sphere(orb_pt, 5.0, config.WHITE, config.GOLD, 1)

        # Cyber-Armor Limbs (Torso, Arms, and Legs)
        for a, b in (
            ("left_shoulder", "right_shoulder"),
            ("left_shoulder", "left_elbow"),
            ("left_elbow", "left_wrist"),
            ("right_shoulder", "right_elbow"),
            ("right_elbow", "right_wrist"),
            ("left_shoulder", "left_hip"),
            ("right_shoulder", "right_hip"),
            ("left_hip", "right_hip"),
            ("left_hip", "left_knee"),
            ("left_knee", "left_foot"),
            ("right_hip", "right_knee"),
            ("right_knee", "right_foot"),
        ):
            if a in joints and b in joints:
                r1, r2 = (11.0, 8.0) if ("hip" in a and "knee" in b) or ("knee" in a) else (9.0, 7.0)
                self.dq.add_tapered_capsule(joints[a], joints[b], r1, r2, fill, col_in, 2)

        for kk in ("left_knee", "right_knee", "left_foot", "right_foot"):
            if kk in joints:
                self.dq.add_sphere(joints[kk], 7.0 if "knee" in kk else 6.0, fill, col_in, 2)

        # Chest Armor Polygon, Glowing Reactor Core & Shoulder Pauldrons
        if all(k in joints for k in ("left_shoulder", "right_shoulder", "left_hip", "right_hip")):
            ls, rs, lh, rh = joints["left_shoulder"], joints["right_shoulder"], joints["left_hip"], joints["right_hip"]
            self.dq.add_polygon((ls, rs, rh, lh), (14, 22, 36), col_in, 2)
            core = (0.5 * (ls[0] + rs[0]), 0.65 * ls[1] + 0.35 * lh[1], 0.5 * (ls[2] + rs[2]))
            self.dq.add_glow_sphere(core, 14.0, col_in, alpha=130)
            self.dq.add_sphere(core, 6.5, config.WHITE, col_in, 2)
            self.dq.add_sphere(ls, 11.5, fill, col_in, 2)
            self.dq.add_sphere(rs, 11.5, fill, col_in, 2)

        # Layered Cyber-Helmet & Glowing Visor
        if "nose" in joints:
            hd = joints["nose"]
            self.dq.add_sphere(hd, 16.0, fill, col_in, 2)
            self.dq.add_line((hd[0] - 9.0, hd[1] + 2.0, hd[2] + 8.0), (hd[0] + 9.0, hd[1] + 2.0, hd[2] + 8.0), col_in, 4.5)

        # Layered Magenta-Violet (#C832FF) Cursed Aura Silhouette, Wrist Spheres & Forward Tendrils
        if self.awakened_mode or charging_purple or charging_domain:
            aura_col = (200, 50, 255)
            for a, b in (("left_shoulder", "left_elbow"), ("left_elbow", "left_wrist"), ("right_shoulder", "right_elbow"), ("right_elbow", "right_wrist"), ("left_shoulder", "left_hip"), ("right_shoulder", "right_hip")):
                if a in joints and b in joints:
                    self.dq.add_glow_line(joints[a], joints[b], aura_col, world_width=18.0, alpha=52)
            for wk in ("left_wrist", "right_wrist"):
                if wk in joints:
                    w_pt = joints[wk]
                    self.dq.add_glow_sphere(w_pt, 16.0, aura_col, alpha=125)
                    self.dq.add_sphere(w_pt, 7.0, (245, 225, 255), aura_col, 2)
                    if charging_purple or charging_domain:
                        self.dq.add_tendril_arc(w_pt, (self.bx, 145.0, self.bz), color=aura_col, seed=int(self.elapsed * 25) + (1 if wk == "left_wrist" else 7))
        if (charging_purple or charging_domain) and "left_wrist" in joints and "right_wrist" in joints:
            lw, rw = joints["left_wrist"], joints["right_wrist"]
            mc = (0.5 * (lw[0] + rw[0]), 0.5 * (lw[1] + rw[1]), 0.5 * (lw[2] + rw[2]))
            if charging_purple:
                prog = min(1.0, snapshot.purple_hold_progress)
                orbit_r = max(4.0, 46.0 * (1.0 - prog))
                ang = self.elapsed * 9.0
                blue_pt = (mc[0] + math.cos(ang) * orbit_r, mc[1] + math.sin(ang) * orbit_r * 0.6, mc[2] + math.sin(ang) * orbit_r * 0.4)
                red_pt = (mc[0] - math.cos(ang) * orbit_r, mc[1] - math.sin(ang) * orbit_r * 0.6, mc[2] - math.sin(ang) * orbit_r * 0.4)
                # Lapse Blue (#1482FF) & Crimson Red (#FF1E3C) spiralling into Pitch-Black Singularity (#0F0519) rimmed in Electric Violet (#A020F0)
                self.dq.add_glow_sphere(blue_pt, 18.0, (20, 130, 255), alpha=170)
                self.dq.add_sphere(blue_pt, 8.0, (230, 255, 255), (20, 130, 255), 2)
                self.dq.add_glow_sphere(red_pt, 18.0, (255, 30, 60), alpha=170)
                self.dq.add_sphere(red_pt, 8.0, (255, 220, 225), (255, 30, 60), 2)
                if prog > 0.55:
                    sing_r = 22.0 * prog
                    self.dq.add_glow_sphere(mc, sing_r * 1.45, (160, 32, 240), alpha=175)
                    self.dq.add_sphere(mc, sing_r * 0.75, (15, 5, 25), (160, 32, 240), 3)
                self.dq.add_floor_ring((self.px, 2.0, self.pz), 70.0 + 30.0 * prog, (160, 32, 240), segments=28, world_width=3.5)
            else:
                prog = min(1.0, snapshot.domain_hold_progress)
                self.dq.add_glow_sphere(mc, 22.0, config.CRIMSON, alpha=160)
                self.dq.add_floor_ring((self.px, 2.0, self.pz), 85.0 * prog + 35.0, config.CRIMSON, segments=28, world_width=4.0)

        is_striking = bool(self.kb_active_move or self.webcam_punch_anim)
        for wk in ("left_wrist", "right_wrist"):
            if wk in joints:
                self.dq.add_sphere(joints[wk], 10.0, col_in, config.WHITE, 2)
                if is_striking:
                    self.wrist_trails[wk].append(joints[wk])
                    pts_t = list(self.wrist_trails[wk])
                    self.particle_sys.spawn_cursed_flame(*joints[wk])
                    # Yuji/Yuta fluid upward-licking blue/cyan cursed flame ribbons (#0F50FF outer, #00F0FF mid, #E6FFFF core)
                    for idx in range(1, len(pts_t)):
                        frac = idx / max(1, len(pts_t) - 1)
                        p0 = (pts_t[idx - 1][0], pts_t[idx - 1][1] + (len(pts_t) - idx) * 3.5, pts_t[idx - 1][2])
                        p1 = (pts_t[idx][0], pts_t[idx][1] + (len(pts_t) - idx - 1) * 2.5, pts_t[idx][2])
                        self.dq.add_glow_line(p0, p1, (15, 80, 255), world_width=5.5 * frac + 1.5, alpha=int(48 * frac))
                        self.dq.add_glow_line(p0, p1, (0, 240, 255), world_width=3.2 * frac + 1.0, alpha=int(75 * frac))
                        self.dq.add_alpha_line(p0, p1, (230, 255, 255), world_width=1.4 * frac + 0.6, alpha=int(115 * frac))
                else:
                    self.wrist_trails[wk].clear()
        if is_guarding:
            shield_pt = self._local_to_world(self.px, self.py + 135.0, self.pz, self.p_yaw, 0.0, 0.0, 40.0)
            self.dq.add_sphere(shield_pt, 32.0, (0, 110, 150), config.WHITE, 2)
            self.dq.add_text((shield_pt[0], shield_pt[1] + 44.0, shield_pt[2]), "GUARD (100%)", self.font_xs, config.CYAN)

    def _queue_boss(self) -> None:
        if self.calibrating:
            # Training dummy in calibration phase
            self.dq.add_floor_ring((self.bx, 1.5, self.bz), 44.0, config.CYAN_DIM, segments=20, world_width=2.5)
            self.dq.add_tapered_capsule((self.bx, 0.0, self.bz), (self.bx, 185.0, self.bz), 24.0, 16.0, (24, 38, 56), config.CYAN, 2)
            self.dq.add_sphere((self.bx, 202.0, self.bz), 18.0, (24, 38, 56), config.CYAN, 2)
            self.dq.add_text((self.bx, 238.0, self.bz), "TRAINING DUMMY", self.font_xs, config.CYAN)
            return

        bob = math.sin(self.elapsed * 3.2) * 4.5

        def bpt(lx: float, ly: float, lz: float) -> Vec3:
            return self._local_to_world(self.bx, self.by, self.bz, self.b_yaw, lx, ly + bob, lz + self._boss_recoil)

        ivory = (255, 225, 225) if self.boss_state == "STAGGER" else (235, 232, 224)
        contour = (160, 45, 55) if self.boss_state == "STAGGER" else (65, 58, 72)

        # Concentric Crimson (#FF2A4B) ground rings under Mahoraga + Phase 2 Enrage Aura
        self.dq.add_floor_ring((self.bx, 1.5, self.bz), 64.0, (255, 42, 75), segments=28, world_width=3.0)
        self.dq.add_floor_ring((self.bx, 1.5, self.bz), 38.0, (255, 42, 75), segments=22, world_width=2.0)
        if self.boss_enraged:
            self.dq.add_floor_ring((self.bx, 2.0, self.bz), 82.0 + math.sin(self.elapsed * 6.0) * 6.0, config.GOLD_BRIGHT, segments=28, world_width=3.0)
            self.dq.add_glow_line(bpt(0.0, 100.0, 0.0), bpt(0.0, 225.0, 0.0), (255, 90, 40), world_width=36.0, alpha=65)
        if self.boss_state == "OVERHEAD_TELEGRAPH":
            self.dq.add_floor_ring((self.px, 2.5, self.pz), 115.0, config.CRIMSON, segments=32, world_width=5.5)
            self.dq.add_floor_ring((self.px, 2.5, self.pz), 68.0, config.GOLD_BRIGHT, segments=24, world_width=3.5)
            self.dq.add_text((self.px, 12.0, self.pz), "DANGER ZONE: DUCK!", self.font_sm, config.CRIMSON)
        elif self.boss_state == "WINDUP" and self.boss_attack_type == "WORLD_SLASH":
            self.dq.add_floor_ring((self.px, 2.5, self.pz), 130.0, config.CRIMSON, segments=32, world_width=5.0)
            self.dq.add_text((self.px, 12.0, self.pz), "WORLD SLASH: DODGE!", self.font_sm, config.CRIMSON)

        # Mahoraga Legs (Alabaster muscular legs)
        for sx in (-22.0, 22.0):
            hip = bpt(sx, 98.0, 0.0)
            knee = bpt(sx * 1.15, 50.0, 10.0)
            foot = (self.bx + sx * math.cos(self.b_yaw), max(4.0, self.by), self.bz - sx * math.sin(self.b_yaw))
            self.dq.add_tapered_capsule(hip, knee, 16.0, 12.0, ivory, contour, 2)
            self.dq.add_tapered_capsule(knee, foot, 12.0, 9.0, ivory, contour, 2)
            self.dq.add_sphere(knee, 11.0, ivory, contour, 2)
            self.dq.add_sphere(foot, 9.0, ivory, contour, 2)

        # Muscular V-Taper Torso + Pectoral/Ab Muscle Contours + Trailing Spinal Crest
        self.dq.add_polygon((bpt(-54.0, 198.0, 4.0), bpt(54.0, 198.0, 4.0), bpt(26.0, 98.0, 2.0), bpt(-26.0, 98.0, 2.0)), ivory, contour, 2)
        self.dq.add_line(bpt(-44.0, 178.0, 8.0), bpt(0.0, 168.0, 10.0), contour, 2.5)
        self.dq.add_line(bpt(44.0, 178.0, 8.0), bpt(0.0, 168.0, 10.0), contour, 2.5)
        self.dq.add_line(bpt(0.0, 186.0, 9.0), bpt(0.0, 108.0, 6.0), contour, 2.5)
        for ay in (152.0, 134.0, 116.0):
            self.dq.add_line(bpt(-18.0, ay, 8.0), bpt(18.0, ay, 8.0), contour, 2.0)
        # Trailing Spinal Crest
        for sy_c, sz_c in ((204.0, -14.0), (186.0, -20.0), (168.0, -24.0), (148.0, -22.0)):
            self.dq.add_polygon((bpt(-5.0, sy_c + 8.0, -6.0), bpt(5.0, sy_c + 8.0, -6.0), bpt(0.0, sy_c - 6.0, sz_c)), ivory, contour, 2)

        # Head + 4 Curved White Head-Wings (2 upper + 2 lower)
        self.dq.add_sphere(bpt(0.0, 222.0, 4.0), 21.0, ivory, contour, 2)
        # Upper wings
        self.dq.add_polygon((bpt(-14.0, 228.0, 8.0), bpt(-72.0, 264.0, -10.0), bpt(-38.0, 236.0, -4.0)), ivory, contour, 2)
        self.dq.add_polygon((bpt(14.0, 228.0, 8.0), bpt(72.0, 264.0, -10.0), bpt(38.0, 236.0, -4.0)), ivory, contour, 2)
        # Lower wings
        self.dq.add_polygon((bpt(-16.0, 216.0, 6.0), bpt(-62.0, 228.0, -14.0), bpt(-32.0, 210.0, -6.0)), ivory, contour, 2)
        self.dq.add_polygon((bpt(16.0, 216.0, 6.0), bpt(62.0, 228.0, -14.0), bpt(32.0, 210.0, -6.0)), ivory, contour, 2)

        # Muscular Shoulders & Smooth Articulated Arms
        l_sh, r_sh = bpt(-54.0, 190.0, 0.0), bpt(54.0, 190.0, 0.0)
        self.dq.add_sphere(l_sh, 16.0, ivory, contour, 2)
        self.dq.add_sphere(r_sh, 16.0, ivory, contour, 2)
        l_el, l_wr = bpt(*self._boss_l_el), bpt(*self._boss_l_wr)
        r_el, r_wr = bpt(*self._boss_r_el), bpt(*self._boss_r_wr)
        self.dq.add_tapered_capsule(l_sh, l_el, 13.0, 9.5, ivory, contour, 2)
        self.dq.add_tapered_capsule(l_el, l_wr, 9.5, 7.5, ivory, contour, 2)
        self.dq.add_tapered_capsule(r_sh, r_el, 13.0, 10.0, ivory, contour, 2)
        self.dq.add_tapered_capsule(r_el, r_wr, 10.0, 8.0, ivory, contour, 2)

        # Sword of Extermination (Right Forearm Blade Polygon + Alpha Energy Aura)
        dx, dy, dz = r_wr[0] - r_el[0], r_wr[1] - r_el[1], r_wr[2] - r_el[2]
        dl = math.sqrt(dx * dx + dy * dy + dz * dz) or 1.0
        ux, uy, uz = dx / dl, dy / dl, dz / dl
        tip = (r_wr[0] + ux * 98.0, r_wr[1] + uy * 98.0, r_wr[2] + uz * 98.0)
        mid_b = (r_wr[0] + ux * 42.0, r_wr[1] + uy * 42.0, r_wr[2] + uz * 42.0)
        perp_x, perp_z = -uz * 8.5, ux * 8.5
        self.dq.add_polygon(
            (
                (r_wr[0] + perp_x, r_wr[1], r_wr[2] + perp_z),
                (mid_b[0] + perp_x * 1.3, mid_b[1] + 5.0, mid_b[2] + perp_z * 1.3),
                tip,
                (mid_b[0] - perp_x * 1.3, mid_b[1] - 5.0, mid_b[2] - perp_z * 1.3),
                (r_wr[0] - perp_x, r_wr[1], r_wr[2] - perp_z),
            ),
            (250, 248, 232),
            config.GOLD_BRIGHT,
            2,
        )
        self.dq.add_glow_line(r_wr, tip, config.GOLD_BRIGHT, world_width=16.0, alpha=135)
        if self.boss_state in ("STRIKE", "PARRY_COUNTER") and (self.boss_attack_type in ("GOLD", "WORLD_SLASH") or self.boss_strike_arm == "RIGHT"):
            self.dq.add_crescent_slash(r_wr, self.b_yaw, radius=115.0, tilt_rad=0.4, color_core=(255, 255, 255), color_edge=(255, 215, 0))

        # Color-Coded Telegraph Glow & Overhead Callout
        if self.boss_state == "WINDUP":
            arm_pt = l_wr if self.boss_strike_arm == "LEFT" else r_wr
            if self.boss_attack_type == "GOLD":
                self.dq.add_glow_sphere(arm_pt, 32.0, config.GOLD_BRIGHT, alpha=175)
                self.dq.add_text((arm_pt[0], arm_pt[1] + 34.0, arm_pt[2]), "GOLD BLADE: DODGE/PARRY", self.font_xs, config.GOLD_BRIGHT)
            elif self.boss_attack_type == "BLUE":
                self.dq.add_glow_sphere(arm_pt, 32.0, config.CYAN, alpha=175)
                self.dq.add_text((arm_pt[0], arm_pt[1] + 34.0, arm_pt[2]), "BLUE SPARK: PARRY!", self.font_xs, config.CYAN)
            elif self.boss_attack_type == "WORLD_SLASH":
                self.dq.add_glow_sphere(arm_pt, 38.0, config.CRIMSON, alpha=190)
                self.dq.add_text((arm_pt[0], arm_pt[1] + 38.0, arm_pt[2]), "WORLD SLASH!", self.font_xs, config.CRIMSON)
        elif self.boss_state == "OVERHEAD_TELEGRAPH":
            self.dq.add_glow_sphere(bpt(0.0, 278.0, 20.0), 40.0, config.CRIMSON, alpha=180)
            self.dq.add_text(bpt(0.0, 315.0, 20.0), "OVERHEAD SLAM: DUCK!", self.font_sm, config.CRIMSON)

        # Parry Shield when N-Gram AI predicts next move
        if self.adapter.predicted_move and self.boss_state in ("IDLE", "PARRY_COUNTER"):
            shield_pt = bpt(-24.0, 160.0, 56.0)
            self.dq.add_alpha_sphere(shield_pt, 22.0, config.GOLD_BRIGHT, alpha=110, outline_alpha=210)
            self.dq.add_text((shield_pt[0], shield_pt[1] + 30.0, shield_pt[2]), f"PARRY: {self.adapter.predicted_move}", self.font_xs, config.GOLD_BRIGHT)

        # Translucent 8-Spoked Wheel + Subtle Golden Halo
        wc = bpt(0.0, 255.0, -34.0)
        br = math.radians(self.wheel_angle_deg + self.wheel_idle_deg)
        w_alpha = 205 if self.wheel_flash_timer > 0 else 135
        if self.wheel_flash_timer > 0:
            self.dq.add_glow_sphere(wc, 28.0, config.GOLD_BRIGHT, alpha=105)
        else:
            self.dq.add_glow_sphere(wc, 18.0, config.GOLD, alpha=32)
        rims = [
            self._local_to_world(
                wc[0], wc[1], wc[2], self.b_yaw,
                math.cos(br + i * math.tau / 8) * 48.0,
                math.sin(br + i * math.tau / 8) * 48.0,
                0.0,
            )
            for i in range(8)
        ]
        for i in range(8):
            self.dq.add_alpha_line(wc, rims[i], config.GOLD, 4.5, alpha=w_alpha)
            self.dq.add_alpha_line(rims[i], rims[(i + 1) % 8], config.GOLD, 5.0, alpha=w_alpha)
            self.dq.add_alpha_sphere(rims[i], 6.0, config.GOLD, alpha=w_alpha + 15)

    def _draw_hud(self, snapshot: PoseSnapshot) -> None:
        if self.damage_flash_timer > 0.0:
            da = int(125 * min(1.0, self.damage_flash_timer / 0.25))
            vig = pygame.Surface((config.WIDTH, config.HEIGHT), pygame.SRCALPHA)
            pygame.draw.rect(vig, (220, 20, 40, da), (0, 0, config.WIDTH, config.HEIGHT), 18)
            self.screen.blit(vig, (0, 0))

        # 2D Shrinking Windup Ring & Peripheral Screen-Edge Danger Arc
        if not self.calibrating and self.boss_state in ("WINDUP", "OVERHEAD_TELEGRAPH"):
            total = max(0.1, self.boss_windup_total)
            frac = max(0.0, min(1.0, self.boss_state_timer / total))
            is_overhead = self.boss_state == "OVERHEAD_TELEGRAPH"
            is_world = self.boss_attack_type == "WORLD_SLASH"
            is_gold = self.boss_attack_type == "GOLD"
            urgent = self.boss_state_timer <= 0.18
            ring_col = config.WHITE if urgent else (config.CRIMSON if (is_overhead or is_world) else (config.GOLD_BRIGHT if is_gold else config.CYAN))
            proj = self.camera.project((self.bx, 165.0, self.bz))
            if proj is not None:
                sx_p, sy_p = int(proj[0]), int(proj[1])
                r = int(22 + 70 * frac)
                pygame.draw.circle(self.screen, ring_col, (sx_p, sy_p), r, 4 if urgent else 3)
                pygame.draw.circle(self.screen, ring_col, (sx_p, sy_p), 22, 1)
            ew = 10 if urgent else 6
            if is_overhead:
                pygame.draw.line(self.screen, ring_col, (140, 10), (config.WIDTH - 140, 10), ew)
            elif self.boss_strike_arm == "LEFT":
                pygame.draw.line(self.screen, ring_col, (10, 120), (10, config.HEIGHT - 120), ew)
            else:
                pygame.draw.line(self.screen, ring_col, (config.WIDTH - 10, 120), (config.WIDTH - 10, config.HEIGHT - 120), ew)
            cue = (
                "OVERHEAD SLAM — DUCK NOW! [C]" if is_overhead else (
                    "WORLD SLASH — SLIP / DASH!" if is_world else (
                        "HYPER ARMOR! DODGE / PARRY!" if self.boss_hyper_armor else (
                            "GOLD BLADE — SLIP / PARRY! [F]" if is_gold else "INCOMING STRIKE — PARRY [F] / SLIP!"
                        )
                    )
                )
            )
            cs = self.font_sm.render(cue, True, ring_col)
            self.screen.blit(cs, (config.WIDTH // 2 - cs.get_width() // 2, 124))
        self._draw_bar(36, 24, 420, 24, self.player_hp, config.PLAYER_MAX_HP, config.CYAN, f"SHADOWBOXER | HITS: {self.total_hits}")
        en_col = config.GOLD_BRIGHT if self.player_energy >= config.MAX_ENERGY else config.VIOLET
        en_lbl = "OVERDRIVE READY! (PURPLE / DOMAIN)" if self.player_energy >= config.MAX_ENERGY else "CURSED ENERGY"
        self._draw_bar(36, 52, 340, 16, self.player_energy, config.MAX_ENERGY, en_col, en_lbl)
        stam_col = (50, 220, 150) if self.player_stamina >= 25.0 else config.ORANGE
        self._draw_bar(36, 72, 260, 12, self.player_stamina, config.STAMINA_MAX, stam_col, "STAMINA")

        # Center Mode & Camera Preset pill
        cam_name = self.CAM_PRESETS[self.cam_preset_idx][0] if hasattr(self, "cam_preset_idx") else "3RD PERSON"
        mode_lbl = f"{self.sandbox_mode} (WAVE {self.endless_wave})" if self.sandbox_mode == "ENDLESS SURVIVAL" else self.sandbox_mode
        mode_txt = self.font_xs.render(f"{mode_lbl} | {'KB' if self.keyboard_mode else 'WEBCAM'} | {cam_name}", True, config.CYAN)
        self.screen.blit(mode_txt, (config.WIDTH // 2 - mode_txt.get_width() // 2, 24))

        self._draw_bar(config.WIDTH - 456, 24, 420, 24, self.boss_hp, self.level_cfg["boss_hp"], config.CRIMSON, f"MAHORAGA — {self.level_cfg['name']}")

        # Wheel Spins & Adaptation Shield Badges under Boss HP bar
        wx = config.WIDTH - 456
        wy = 54
        w_txt = f"WHEEL {self.adapter.wheel_spins}/8"
        if self.adapter.total_adaptation:
            w_txt += "  [TOTAL ADAPTATION!]"
        self.screen.blit(self.font_xs.render(w_txt, True, config.CRIMSON if self.adapter.total_adaptation else config.GOLD_BRIGHT), (wx, wy))

        sx = wx + 175
        for key, short in (("L", "L"), ("R", "R"), ("H_L", "HL"), ("H_R", "HR"), ("U", "UP")):
            res = self.adapter.move_resistance.get(key, 0.0)
            pct = int(round(res * 100))
            badge_col = config.CRIMSON if res >= 0.75 else (config.GOLD if res >= 0.45 else config.CYAN_DIM)
            rect = pygame.Rect(sx, wy - 1, 48, 20)
            pygame.draw.rect(self.screen, (18, 22, 34), rect, border_radius=4)
            pygame.draw.rect(self.screen, badge_col, rect, 1, border_radius=4)
            b_s = self.font_xs.render(f"{short}:{pct}%", True, badge_col)
            self.screen.blit(b_s, (sx + 3, wy + 1))
            sx += 52

        # Stacked Top-Screen Banners (38px spacing)
        by = 82
        if self.sandbox_mode == "TARGET RANGE":
            d_name, d_seq = self.DRILLS[self.drill_idx]
            d_lbl = f"DRILL: {d_name}  [{self.drill_step}/{len(d_seq)}]  (DONE: {self.drills_completed})"
            ds = self.font_sm.render(d_lbl, True, config.CYAN)
            self.screen.blit(ds, (config.WIDTH // 2 - ds.get_width() // 2, by))
            by += 38
        if self.parry_counter_timer > 0.0:
            ps = self.font_sm.render("COUNTER WINDOW READY! (1.6x DMG)", True, config.GOLD_BRIGHT)
            self.screen.blit(ps, (config.WIDTH // 2 - ps.get_width() // 2, by))
            by += 38
        if self.adapt_banner_timer > 0 and self.adapt_banner_text:
            s = self.font_sm.render(self.adapt_banner_text, True, config.GOLD_BRIGHT)
            self.screen.blit(s, (config.WIDTH // 2 - s.get_width() // 2, by))
            by += 38
        if self.active_combo_timer > 0 and self.active_combo_banner:
            s = self.font_md.render(self.active_combo_banner, True, self.active_combo_color)
            self.screen.blit(s, (config.WIDTH // 2 - s.get_width() // 2, by))

        # Mini Webcam Feed (Bottom-Left) + Slip/Duck Form Indicator
        if snapshot.mini_frame_rgb is not None and snapshot.camera_available:
            surf = pygame.surfarray.make_surface(np.swapaxes(snapshot.mini_frame_rgb, 0, 1))
            mw, mh = surf.get_size()
            mx, my = 28, config.HEIGHT - mh - 42
            self.screen.blit(surf, (mx, my))
            slipping = abs(self.player_lean_x) >= 0.35
            ducking = snapshot.is_crouching or self.kb_crouching
            cam_b_col = (50, 235, 130) if (slipping or ducking) else config.CYAN
            pygame.draw.rect(self.screen, cam_b_col, (mx - 2, my - 2, mw + 4, mh + 4), 3 if (slipping or ducking) else 2)
            if slipping or ducking:
                tag = "DUCK!" if ducking else ("SLIP R ->" if self.player_lean_x > 0 else "<- SLIP L")
                self.screen.blit(self.font_xs.render(tag, True, (50, 235, 130)), (mx + 6, my + 6))

        # AI Brain Debug Overlay ([H] toggle)
        if self.show_ai_overlay:
            px, py = 282, config.HEIGHT - 210
            panel = pygame.Surface((400, 165), pygame.SRCALPHA)
            panel.fill((10, 14, 24, 205))
            self.screen.blit(panel, (px, py))
            pygame.draw.rect(self.screen, config.GOLD, (px, py, 400, 165), 1, border_radius=6)
            pred = self.adapter.predicted_move or "NONE"
            conf = int(self.adapter.prediction_confidence * 100)
            lines = [
                (f"MAHORAGA AI BRAIN  |  N-GRAM: {pred} ({conf}%)", config.GOLD_BRIGHT),
                (f"HAND BIAS: L={self.adapter.left_hits}  R={self.adapter.right_hits}  |  FROZEN: {self.adapter.wheel_frozen_timer:.1f}s", config.CYAN),
                (f"CLEAVE RES: {int(self.adapter.technique_resistance.get('CLEAVE', 0)*100)}%  BLACK FLASH RES: {int(self.adapter.technique_resistance.get('BLACK_FLASH', 0)*100)}%", config.WHITE),
            ]
            for idx, (txt, col) in enumerate(lines):
                self.screen.blit(self.font_xs.render(txt, True, col), (px + 12, py + 10 + idx * 22))
            for idx, entry in enumerate(self.adapter.adaptation_log[-4:]):
                self.screen.blit(self.font_xs.render(f"> {entry}", True, config.GRAY), (px + 12, py + 80 + idx * 19))

        # Visual Shortcut Pills (Clickable + Hotkey / Webcam Gesture Hints)
        cleave_ok = self.has_energy_powers and self.player_energy >= config.CLEAVE_COST
        dash_ok = self.has_energy_powers and self.player_energy >= config.DASH_COST
        bf_ok = self.has_black_flash and self.player_energy >= config.BLACK_FLASH_COST
        bf_lbl = (
            f"[B] BLACK FLASH ({self.total_hits}/{config.UNLOCK_BLACK_FLASH_HITS} HITS)"
            if not self.has_black_flash
            else ("[B] BLACK FLASH (2-Hand / Click)" if bf_ok else "[B] BLACK FLASH (Need 40 EN)")
        )
        pills = (
            (self._btn_seat_rect, f"[Z] SEAT MODE: {'ON' if self.seat_mode else 'OFF'}", (50, 235, 130) if self.seat_mode else config.CYAN_DIM),
            (self._btn_cleave_rect, "[G] CLEAVE  (Slash / Click)", config.GOLD_BRIGHT if cleave_ok else (110, 120, 138)),
            (self._btn_dash_rect, "[Shift] DASH (Lean / Click)", config.CYAN if dash_ok else (110, 120, 138)),
            (self._btn_bf_rect, bf_lbl, config.VIOLET if bf_ok else (config.GOLD if self.has_black_flash else (110, 120, 138))),
            (self._btn_guide_rect, "[?] MOVES & COMBOS", config.GOLD_BRIGHT if self.show_move_guide else config.CYAN_DIM),
        )
        for rect, txt, col in pills:
            pygame.draw.rect(self.screen, (14, 18, 30), rect, border_radius=5)
            pygame.draw.rect(self.screen, col, rect, 1, border_radius=5)
            ps = self.font_xs.render(txt, True, col)
            self.screen.blit(ps, (rect.x + 8, rect.y + 4))

        if self.show_move_guide:
            self._draw_move_guide_overlay()

        # Controls Footer
        footer = "[TAB]Cam/KB  [Z]Seat  [WASD]Move  [J/K/L/I/U]Punch  [F]Parry  [C]Duck  [B]BlackFlash  [G]Cleave  [?]Moves  [P]Recalib"
        ft_s = self.font_xs.render(footer, True, (145, 155, 175))
        self.screen.blit(ft_s, (config.WIDTH // 2 - ft_s.get_width() // 2, config.HEIGHT - 26))

    def _draw_move_guide_overlay(self) -> None:
        w, h = 520, 240
        x, y = config.WIDTH // 2 - w // 2, 112
        panel = pygame.Surface((w, h), pygame.SRCALPHA)
        panel.fill((8, 12, 22, 235))
        self.screen.blit(panel, (x, y))
        pygame.draw.rect(self.screen, config.GOLD_BRIGHT, (x, y, w, h), 2, border_radius=8)
        t = self.font_sm.render("TECHNIQUES, COMBOS & WEBCAM GESTURES", True, config.GOLD_BRIGHT)
        self.screen.blit(t, (x + w // 2 - t.get_width() // 2, y + 12))
        rows = (
            (config.VIOLET, "BLACK FLASH (10 Hits, 40 EN): 2-Hand Forward Thrust  |  [B]"),
            (config.VIOLET, "4-HIT BLACK FLASH COMBO: L Jab -> R Cross -> L Hook -> Upper"),
            (config.CYAN, "CURSED CLEAVE (30 EN): Horizontal Arm Slash  |  [G]"),
            (config.VIOLET, "HOLLOW PURPLE (22 Hits, 80 EN): Lift Only ONE Arm Up 0.8s  |  [Y]"),
            (config.CRIMSON, "DOMAIN EXPANSION (16 Hits, 75 EN): Hold Hands High 0.8s  |  [T]"),
            (config.GOLD, "COMBOS: L+R+HL (Void Burst) | L+R+U (Rising Dragon) | HL+HR+U"),
            ((50, 235, 130), "DEFENSE: Hands at Nose = Guard/Parry  |  Tilt L/R = Slip  |  Drop = Duck"),
        )
        for i, (col, txt) in enumerate(rows):
            self.screen.blit(self.font_xs.render(txt, True, col), (x + 18, y + 48 + i * 24))

    def _draw_title_screen(self, snapshot: PoseSnapshot) -> None:
        backdrop = pygame.Surface((config.WIDTH, config.HEIGHT), pygame.SRCALPHA)
        backdrop.fill((6, 9, 16, 184))
        self.screen.blit(backdrop, (0, 0))

        w, h = 780, 548
        x, y = config.WIDTH // 2 - w // 2, 52
        panel = pygame.Surface((w, h), pygame.SRCALPHA)
        panel.fill((10, 14, 24, 240))
        self.screen.blit(panel, (x, y))
        pygame.draw.rect(self.screen, config.GOLD_BRIGHT, (x, y, w, h), 2, border_radius=8)

        title = self.font_md.render("MAHORAGA: ADAPTIVE SHADOWBOXING ARENA", True, config.GOLD_BRIGHT)
        self.screen.blit(title, (config.WIDTH // 2 - title.get_width() // 2, y + 16))
        sub = self.font_xs.render("3D Motion-Capture & Keyboard Boss Combat  |  Read the Rules Before Calibration", True, config.CYAN)
        self.screen.blit(sub, (config.WIDTH // 2 - sub.get_width() // 2, y + 46))
        pygame.draw.line(self.screen, (38, 50, 77), (x + 28, y + 70), (x + w - 28, y + 70), 1)

        lx = x + 32
        cy = y + 84
        self.screen.blit(self.font_sm.render("1. RULES & HOW TO PLAY", True, config.GOLD_BRIGHT), (lx, cy))
        cy += 22
        rules = (
            "- Step 1 (Calibration): After clicking Start, stand in frame for 2s to lock your neutral pose.",
            "- Step 2 (Combat): Land punches & Cursed Techniques while dodging Mahoraga's telegraphed strikes.",
            "- Adaptation Wheel: Repeating the same attack fills Mahoraga's 8-spoke wheel -> switch moves!",
            "- Red Wireframe / Ring = Mahoraga is attacking -> Guard, Parry, Slip, or Duck before impact!",
        )
        for line in rules:
            self.screen.blit(self.font_xs.render(line, True, (220, 227, 242)), (lx + 8, cy))
            cy += 18

        cy += 8
        self.screen.blit(self.font_sm.render("2. MOVEMENT & DEFENSE (WEBCAM + KEYBOARD)", True, (50, 235, 130)), (lx, cy))
        cy += 22
        move_rows = (
            "- Move L/R/Fwd/Back: Lean or step in frame, tilt head L/R, or use [W/A/S/D] (Seat Mode: upper-body)",
            "- High-Step / Footwork: Lift knees to dash & close distance  |  [Shift] Dash  |  [C] Duck",
            "- Guard / Perfect Parry: Raise both hands near nose/face or hold [F] right as Mahoraga strikes",
        )
        for line in move_rows:
            self.screen.blit(self.font_xs.render(line, True, (220, 227, 242)), (lx + 8, cy))
            cy += 18

        cy += 8
        self.screen.blit(self.font_sm.render("3. ATTACKS & CURSED TECHNIQUES", True, config.VIOLET), (lx, cy))
        cy += 22
        tech_rows = (
            "- Punches: Jab/Cross/Hook/Uppercut (or [J] [K] [L] [I] [U])  |  Chain 3-4 hits for Combos!",
            "- Black Flash [B]: 2-Hand Forward Thrust (40 EN)  |  Cursed Cleave [G]: Horizontal Slash (30 EN)",
            "- Hollow Purple [Y]: Lift ONLY ONE Arm Up for 0.8s (80 EN)  |  Domain [T]: Both Hands High 0.8s",
        )
        for line in tech_rows:
            self.screen.blit(self.font_xs.render(line, True, (220, 227, 242)), (lx + 8, cy))
            cy += 18

        if snapshot.camera_initializing:
            cam_msg = "Camera Status: Initializing webcam..."
            cam_col = config.GOLD
        elif snapshot.camera_available:
            cam_msg = f"Camera Status: READY ({'Pose Detected' if snapshot.pose_detected else 'Waiting for pose'})"
            cam_col = (50, 235, 130)
        else:
            cam_msg = f"Camera Status: {snapshot.status_message or 'Unavailable (Keyboard Mode ready)'}"
            cam_col = config.GOLD
        cam_surf = self.font_xs.render(cam_msg, True, cam_col)
        self.screen.blit(cam_surf, (config.WIDTH // 2 - cam_surf.get_width() // 2, self._btn_intro_seat_rect.y - 22))

        intro_btns = (
            (self._btn_intro_seat_rect, f"[Z] SEAT MODE: {'ON' if self.seat_mode else 'OFF'}", (50, 235, 130) if self.seat_mode else config.CYAN),
            (self._btn_intro_mode_rect, f"[TAB] INPUT: {'KEYBOARD' if self.keyboard_mode else 'WEBCAM'}", config.GOLD if self.keyboard_mode else (50, 235, 130)),
        )
        for rect, label, col in intro_btns:
            pygame.draw.rect(self.screen, (14, 20, 36), rect, border_radius=5)
            pygame.draw.rect(self.screen, col, rect, 2, border_radius=5)
            lbl_s = self.font_xs.render(label, True, col)
            self.screen.blit(lbl_s, (rect.x + rect.w // 2 - lbl_s.get_width() // 2, rect.y + 7))

        sb = self._btn_start_rect
        pygame.draw.rect(self.screen, (22, 36, 28), sb, border_radius=6)
        pygame.draw.rect(self.screen, (50, 235, 130), sb, 2, border_radius=6)
        start_label = "START COMBAT (KEYBOARD)" if self.keyboard_mode else "START & CALIBRATE CAMERA"
        start_s = self.font_sm.render(start_label, True, (50, 235, 130))
        self.screen.blit(start_s, (sb.x + sb.w // 2 - start_s.get_width() // 2, sb.y + 15))

        hint_s = self.font_xs.render("Click START or press [ENTER] / [SPACE] to begin", True, (145, 155, 175))
        self.screen.blit(hint_s, (config.WIDTH // 2 - hint_s.get_width() // 2, sb.y + sb.h + 10))

    def _draw_calibration_overlay(self) -> None:
        if self.calib_phase == "MARK_BODY":
            w, h = 520, 220
            x, y = config.WIDTH // 2 - w // 2, config.HEIGHT // 2 - h // 2
            panel = pygame.Surface((w, h), pygame.SRCALPHA)
            panel.fill((8, 12, 22, 230))
            self.screen.blit(panel, (x, y))
            pygame.draw.rect(self.screen, config.GOLD_BRIGHT, (x, y, w, h), 2, border_radius=8)
            t = self.font_sm.render("STEP 1/2: MARK YOUR BODY & CAMERA", True, config.GOLD_BRIGHT)
            self.screen.blit(t, (x + w // 2 - t.get_width() // 2, y + 16))
            sub = self.font_xs.render("Stand or sit in your neutral guard stance & hold still", True, config.WHITE)
            self.screen.blit(sub, (x + w // 2 - sub.get_width() // 2, y + 48))
            prog = self.tracker.get_body_mark_progress()
            bw, bh, bx, by = 360, 18, x + (w - 360) // 2, y + 92
            pygame.draw.rect(self.screen, (22, 28, 46), (bx, by, bw, bh))
            pygame.draw.rect(self.screen, (50, 235, 130) if prog["stable"] else config.GOLD, (bx, by, int(bw * prog["progress"]), bh))
            pygame.draw.rect(self.screen, config.CYAN_DIM, (bx, by, bw, bh), 1)
            st_txt = "NO BODY DETECTED — STEP INTO FRAME" if not prog["pose_detected"] else (
                f"MARKING BODY PROPORTIONS... {int(prog['progress'] * 100)}%" if prog["stable"] else "HOLD STILL TO LOCK NEUTRAL POSE..."
            )
            st = self.font_xs.render(st_txt, True, (50, 235, 130) if prog["stable"] else config.GOLD_BRIGHT)
            self.screen.blit(st, (x + w // 2 - st.get_width() // 2, by + 30))
            hint = self.font_xs.render("[SPACE] Lock Body Now   |   [Z] Seat Mode   |   [TAB] Keyboard Mode", True, config.CYAN_DIM)
            self.screen.blit(hint, (x + w // 2 - hint.get_width() // 2, y + h - 30))
            return

        w, h = 440, 195
        x, y = config.WIDTH // 2 - w // 2, config.HEIGHT - 265
        panel = pygame.Surface((w, h), pygame.SRCALPHA)
        panel.fill((8, 12, 22, 215))
        self.screen.blit(panel, (x, y))
        pygame.draw.rect(self.screen, config.CYAN, (x, y, w, h), 2, border_radius=8)

        title = self.font_sm.render(f"CALIBRATION WARM-UP  ({max(0.0, self.calibration_timer):.1f}s)", True, config.CYAN)
        self.screen.blit(title, (x + w // 2 - title.get_width() // 2, y + 14))
        sub = self.font_xs.render("Throw each move once against the dummy (or [ENTER] to skip)", True, config.GRAY)
        self.screen.blit(sub, (x + w // 2 - sub.get_width() // 2, y + 46))

        cx = x + 36
        for mv in ("JAB", "HOOK", "UPPER", "GUARD"):
            done = self.calib_done.get(mv, False)
            col = config.GOLD_BRIGHT if done else (110, 120, 140)
            pygame.draw.rect(self.screen, col, (cx, y + 84, 84, 44), 2, border_radius=6)
            lbl = self.font_xs.render(mv, True, col)
            st = self.font_xs.render("OK" if done else "---", True, col)
            self.screen.blit(lbl, (cx + 42 - lbl.get_width() // 2, y + 90))
            self.screen.blit(st, (cx + 42 - st.get_width() // 2, y + 108))
            cx += 96

        skip = self.font_xs.render("Press [TAB] anytime for Keyboard Mode", True, config.CYAN_DIM)
        self.screen.blit(skip, (x + w // 2 - skip.get_width() // 2, y + 154))

    def _draw_match_over_overlay(self) -> None:
        dim = pygame.Surface((config.WIDTH, config.HEIGHT), pygame.SRCALPHA)
        dim.fill((6, 8, 16, 185))
        self.screen.blit(dim, (0, 0))

        w, h = 540, 390
        x, y = config.WIDTH // 2 - w // 2, config.HEIGHT // 2 - h // 2
        pygame.draw.rect(self.screen, (14, 18, 30), (x, y, w, h), border_radius=12)
        is_win = self.match_over == "VICTORY"
        border_col = config.GOLD_BRIGHT if is_win else config.CRIMSON
        pygame.draw.rect(self.screen, border_col, (x, y, w, h), 3, border_radius=12)

        head = self.font_lg.render("VICTORY!" if is_win else "DEFEATED", True, border_col)
        self.screen.blit(head, (x + w // 2 - head.get_width() // 2, y + 22))

        if is_win:
            score = (self.player_hp / config.PLAYER_MAX_HP) * 50 + self.black_flashes_landed * 15 + min(30, self.max_combo_count * 4) - self.fight_time * 0.2
            rank = "S" if score >= 65 else ("A" if score >= 45 else ("B" if score >= 25 else "C"))
        else:
            rank = "D"
        rank_s = self.font_md.render(f"COMBAT RANK: {rank}", True, config.CYAN)
        self.screen.blit(rank_s, (x + w // 2 - rank_s.get_width() // 2, y + 76))

        top_name, top_val = self.adapter.top_adapted_move()
        best_r = self.leaderboard.get("best_rank", "-")
        fast_ko = self.leaderboard.get("fastest_ko", 999.9)
        best_wave = self.leaderboard.get("best_endless_wave", 0)
        stats = [
            f"Fight Time: {self.fight_time:.1f}s   (Fastest KO: {fast_ko if fast_ko < 900 else '-'}s)",
            f"Total Hits Landed: {self.total_hits}   Max Combo: {self.max_combo_count}",
            f"Black Flashes: {self.black_flashes_landed}   Wheel Spins: {self.adapter.wheel_spins} / 8",
            f"#1 Adapted Move: {top_name} ({int(top_val * 100)}%)",
            f"Personal Best Rank: {best_r}   Best Endless Wave: {best_wave}",
        ]
        for idx, line in enumerate(stats):
            s = self.font_sm.render(line, True, config.WHITE)
            self.screen.blit(s, (x + 56, y + 124 + idx * 30))

        prompt = self.font_xs.render("Raise BOTH HANDS (1.5s) or press [R] for Rematch", True, config.GOLD_BRIGHT)
        self.screen.blit(prompt, (x + w // 2 - prompt.get_width() // 2, y + 322))
        prog = max(0.0, min(1.0, self.rematch_hold_timer / 1.5))
        pygame.draw.rect(self.screen, (30, 34, 48), (x + 90, y + 350, w - 180, 14), border_radius=4)
        if prog > 0.0:
            pygame.draw.rect(self.screen, config.GOLD_BRIGHT, (x + 90, y + 350, int((w - 180) * prog), 14), border_radius=4)
        pygame.draw.rect(self.screen, config.WHITE, (x + 90, y + 350, w - 180, 14), 1, border_radius=4)

    def _draw_bar(self, x: int, y: int, w: int, h: int, val: float, max_v: float, col: Tuple[int, int, int], lbl: str) -> None:
        ratio = max(0.0, min(1.0, val / max(1.0, max_v)))
        pygame.draw.rect(self.screen, (25, 28, 38), (x, y, w, h), border_radius=4)
        pygame.draw.rect(self.screen, col, (x, y, int(w * ratio), h), border_radius=4)
        pygame.draw.rect(self.screen, config.WHITE, (x, y, w, h), 2, border_radius=4)
        self.screen.blit(self.font_xs.render(f"{lbl}  {int(math.ceil(val))}/{int(max_v)}", True, config.WHITE), (x + 8, y + 2))


if __name__ == "__main__":
    MahoragaArena3DGame().run()
