"""MAHORAGA: 3D Adaptive Shadowboxing Sandbox — 60 FPS Pygame 3D loop."""

from __future__ import annotations

import math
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
from renderer_3d import Camera3D, DrawQueue3D, Vec3
from sound_synth import SoundSynth
from vision_tracker import PoseSnapshot, VisionTracker


@dataclass
class Particle3D:
    x: float
    y: float
    z: float
    vx: float
    vy: float
    vz: float
    color: Tuple[int, int, int]
    radius: float
    life: float
    max_life: float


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
class SandboxBag:
    """Interactive 3D heavy bag / cyber target with spring-physics sway."""

    x: float
    z: float
    sway_x: float = 0.0
    sway_z: float = 0.0
    vel_x: float = 0.0
    vel_z: float = 0.0
    hits: int = 0
    flash_timer: float = 0.0


class MahoragaArena3DGame:
    """Main 60 FPS 3D sandbox controller, renderer, and combat state machine."""

    MODES = ("BOSS FIGHT", "TRAINING SANDBOX", "TARGET RANGE", "OVERDRIVE POWER")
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

        # Fonts
        self.font_xs = pygame.font.SysFont("consolas", 13)
        self.font_sm = pygame.font.SysFont("consolas", 16, bold=True)
        self.font_md = pygame.font.SysFont("consolas", 22, bold=True)
        self.font_lg = pygame.font.SysFont("consolas", 34, bold=True)
        self.font_xl = pygame.font.SysFont("consolas", 52, bold=True)

        # 3D Renderer & Camera
        self.camera = Camera3D()
        self.dq = DrawQueue3D(self.camera)
        self.cam_preset_idx = 0
        self.auto_follow_cam = True
        self.dragging_mouse = False

        # Subsystems
        self.sound = SoundSynth()
        self.tracker = VisionTracker(config.CAMERA_INDEX)
        self.tracker.start()
        self.adapter = MahoragaAdapter()

        # Control & Sandbox state
        self.keyboard_mode = False
        self.auto_fallback_noticed = False
        self.mode_idx = 0
        self.boss_aggressive = True
        self.level_idx = 0
        self.total_hits = 0

        self.reset_match()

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
        """Reset all 3D positions, combat, combo, particle, and AI states."""
        if not keep_progression:
            self.level_idx = 0
            self.total_hits = 0
            self.adapter.reset(clear_memory=False)
        else:
            self.adapter.reset(clear_memory=False)

        cfg = self.level_cfg
        self.adapter.configure_level(cfg["max_res"], cfg["res_gain"])

        self.player_hp = config.PLAYER_MAX_HP
        self.player_energy = 50.0 if self.has_energy_powers else 0.0
        self.boss_hp = cfg["boss_hp"]

        # 3D world positions (Y is up, 0 = floor)
        self.px, self.py, self.pz = 0.0, 0.0, -170.0
        self.p_vy = 0.0
        self.p_yaw = 0.0

        self.bx, self.by, self.bz = 0.0, 0.0, 170.0
        self.b_yaw = math.pi

        # Dash & Invulnerability
        self.dash_timer = 0.0
        self.dash_vx = 0.0
        self.dash_vz = 0.0
        self.dash_invuln_timer = 0.0

        # Awakened Power Form & Domain Expansion
        self.awakened_mode = self.sandbox_mode == "OVERDRIVE POWER"
        self.domain_timer = 0.0
        self.domain_center: Tuple[float, float] = (0.0, 0.0)
        self.auto_dash_cooldown = 0.0

        # Spawned 3D sandbox targets
        self.bags: List[SandboxBag] = []
        if self.sandbox_mode == "TARGET RANGE":
            self._spawn_default_range_bags()

        # Keyboard & smooth strike animation state
        self.kb_crouching = False
        self.kb_guarding = False
        self.kb_active_move: Optional[str] = None
        self.kb_move_timer = 0.0
        self.kb_move_duration = 0.22
        self.webcam_punch_anim: Optional[str] = None
        self.webcam_punch_timer = 0.0

        # Combo rolling buffer: deque of (timestamp, token)
        self.combo_buffer: Deque[Tuple[float, str]] = deque()
        self.last_detected_move: str = "NONE"
        self.active_combo_banner: str = ""
        self.active_combo_color: Tuple[int, int, int] = config.GOLD
        self.active_combo_timer: float = 0.0

        # Boss state machine
        self.boss_state = "IDLE"
        self.boss_state_timer = 0.0
        self.boss_attack_cooldown = config.BOSS_ATTACK_INTERVAL
        self.boss_hit_resolved = False

        # Visual Wheel & Adaptation Banner
        self.wheel_angle_deg = 0.0
        self.wheel_target_deg = 0.0
        self.wheel_flash_timer = 0.0
        self.adapt_banner_text = ""
        self.adapt_banner_timer = 0.0
        self.arena_pulse_color: Tuple[int, int, int] = config.CYAN_DIM
        self.arena_pulse_timer = 0.0

        # Juice & 3D FX
        self.hitstop_timer = 0.0
        self.shake_intensity = 0.0
        self.particles: List[Particle3D] = []
        self.floating_texts: List[FloatingText3D] = []
        self.shockwaves: List[Shockwave3D] = []
        self.projectiles: List[SlashProjectile3D] = []
        self.afterimages: List[Afterimage3D] = []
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

    def _spawn_default_range_bags(self) -> None:
        self.bags = [
            SandboxBag(-180.0, 140.0),
            SandboxBag(0.0, 220.0),
            SandboxBag(180.0, 140.0),
        ]

    def run(self) -> None:
        """Run the 60 FPS 3D game loop until quit."""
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

            if (
                not snapshot.camera_initializing
                and not snapshot.camera_available
                and not self.keyboard_mode
            ):
                self.keyboard_mode = True
                if not self.auto_fallback_noticed:
                    self.auto_fallback_noticed = True
                    self.adapt_banner_text = snapshot.status_message.upper()
                    self.adapt_banner_timer = 3.5

            if self.hitstop_timer > 0.0:
                self.hitstop_timer = max(0.0, self.hitstop_timer - dt)
            elif self.match_over is None:
                self._update(dt, snapshot)
            else:
                self._update_visuals_only(dt)

            self._render(snapshot)

        self.tracker.stop()
        pygame.quit()
        sys.exit(0)

    def _handle_keydown(self, key: int) -> bool:
        if key == pygame.K_ESCAPE:
            return False
        if key == pygame.K_TAB:
            self.keyboard_mode = not self.keyboard_mode
            mode_name = "KEYBOARD MODE" if self.keyboard_mode else "WEBCAM MODE"
            self.adapt_banner_text = f"SWITCHED TO {mode_name}"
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

        # Sandbox & Camera hotkeys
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
            tag = " (AUTO-FOLLOW)" if self.auto_follow_cam else ""
            self.adapt_banner_text = f"CAMERA: {name}{tag}"
            self.adapt_banner_timer = 1.6
            return True
        if key == pygame.K_1:
            fx = math.sin(self.p_yaw)
            fz = math.cos(self.p_yaw)
            bx = max(-580.0, min(580.0, self.px + fx * 150.0))
            bz = max(-580.0, min(580.0, self.pz + fz * 150.0))
            self.bags.append(SandboxBag(bx, bz))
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
            state = "ACTIVE" if self.boss_aggressive else "PASSIVE DUMMY"
            self.adapt_banner_text = f"MAHORAGA AI: {state}"
            self.adapt_banner_timer = 1.8
            return True
        if key == pygame.K_4:
            self.bags.clear()
            self.adapt_banner_text = "CLEARED ALL 3D BAGS"
            self.adapt_banner_timer = 1.5
            return True

        if self.match_over is not None:
            return True

        # Special Moves & Awakened Powers (gated by hit-counter / level progression)
        if key == pygame.K_x:
            if not self.has_domain:
                self.adapt_banner_text = f"AWAKENED LOCKED ({self.total_hits}/{config.UNLOCK_DOMAIN_HITS} HITS)"
                self.adapt_banner_timer = 1.6
                return True
            self.awakened_mode = not self.awakened_mode
            state = "AWAKENED POWER FORM" if self.awakened_mode else "BASE FORM"
            self.adapt_banner_text = f"POWER MODE: {state}"
            self.adapt_banner_timer = 2.0
            if self.awakened_mode:
                self.sound.play("wheel_spin")
                self.shockwaves.append(Shockwave3D(self.px, 4.0, self.pz, 220.0, config.VIOLET, 0.45, 0.45))
                self._spawn_burst_3d(self.px, 120.0 + self.py, self.pz, config.VIOLET, 24)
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
            kb_map = {
                pygame.K_j: "L",
                pygame.K_k: "R",
                pygame.K_l: "H_L",
                pygame.K_h: "H_R",
                pygame.K_u: "U",
            }
            if key in kb_map:
                self._trigger_kb_strike(kb_map[key])
        return True

    def _trigger_kb_strike(self, token: str) -> None:
        self.kb_active_move = token
        self.kb_move_duration = 0.24 if token in ("H_L", "H_R", "U") else 0.19
        self.kb_move_timer = self.kb_move_duration
        self._process_player_strike(token)

    def _trigger_shadow_dash(self) -> None:
        if not self.has_energy_powers:
            self.floating_texts.append(
                FloatingText3D(self.px, 180.0 + self.py, self.pz, 30.0, f"UNLOCKS AT {config.UNLOCK_ENERGY_HITS} HITS", config.GRAY, 0.7, 0.7)
            )
            return
        if self.player_energy < config.DASH_COST or self.dash_timer > 0.0:
            return
        keys = pygame.key.get_pressed()
        cam_fx = math.sin(self.camera.yaw)
        cam_fz = math.cos(self.camera.yaw)
        cam_rx = cam_fz
        cam_rz = -cam_fx

        move_f = (1.0 if keys[pygame.K_w] else 0.0) - (1.0 if keys[pygame.K_s] else 0.0)
        move_r = (1.0 if keys[pygame.K_d] else 0.0) - (1.0 if keys[pygame.K_a] else 0.0)
        if abs(move_f) < 0.1 and abs(move_r) < 0.1:
            # Default dash forward toward target
            dx = math.sin(self.p_yaw)
            dz = math.cos(self.p_yaw)
        else:
            mag = math.hypot(move_f, move_r)
            move_f /= mag
            move_r /= mag
            dx = cam_fx * move_f + cam_rx * move_r
            dz = cam_fz * move_f + cam_rz * move_r

        self.player_energy = max(0.0, self.player_energy - config.DASH_COST)
        self.dash_vx = dx * config.DASH_SPEED
        self.dash_vz = dz * config.DASH_SPEED
        self.dash_timer = config.DASH_DURATION
        self.dash_invuln_timer = config.DASH_DURATION + 0.08
        self.sound.play("punch_light")
        self.floating_texts.append(
            FloatingText3D(self.px, 165.0 + self.py, self.pz, 30.0, "SHADOW STEP!", config.CYAN, 0.55, 0.55)
        )

    def _trigger_black_flash(self) -> None:
        if not self.has_black_flash:
            self.floating_texts.append(
                FloatingText3D(self.px, 180.0 + self.py, self.pz, 30.0, f"BLACK FLASH AT {config.UNLOCK_BLACK_FLASH_HITS} HITS", config.GRAY, 0.7, 0.7)
            )
            return
        if self.player_energy < config.BLACK_FLASH_COST:
            self.floating_texts.append(
                FloatingText3D(self.px, 180.0 + self.py, self.pz, 30.0, "NEED 50 ENERGY!", config.GRAY, 0.7, 0.7)
            )
            return
        self.player_energy -= config.BLACK_FLASH_COST
        self.kb_active_move = "R"
        self.kb_move_duration = 0.28
        self.kb_move_timer = 0.28

        self.sound.play("combo_finisher")
        self.hitstop_timer = 0.08
        self.shake_intensity = 20.0
        self.arena_pulse_color = config.VIOLET
        self.arena_pulse_timer = 0.65
        self.shockwaves.append(Shockwave3D(self.px, 4.0, self.pz, 340.0, config.VIOLET, 0.55, 0.55))

        if self.sandbox_mode == "TARGET RANGE":
            for bag in self.bags:
                if math.hypot(bag.x - self.px, bag.z - self.pz) <= 320.0:
                    bag.vel_x += (bag.x - self.px) * 2.5
                    bag.vel_z += (bag.z - self.pz) * 2.5
                    bag.hits += 3
                    bag.flash_timer = 0.25
                    self._spawn_burst_3d(bag.x, 130.0, bag.z, config.VIOLET, 24)
            return

        dist = math.hypot(self.bx - self.px, self.bz - self.pz)
        if dist <= 310.0:
            outcome = self.adapter.register_technique("BLACK_FLASH", config.BLACK_FLASH_DAMAGE)
            if outcome.immune:
                self.sound.play("parry")
                self._spawn_burst_3d(self.bx, 145.0, self.bz, config.GOLD_BRIGHT, 28)
                self.floating_texts.append(
                    FloatingText3D(self.bx, 200.0, self.bz, 55.0, "ADAPTED! BLACK FLASH 0 DMG", config.GOLD_BRIGHT, 1.1, 1.1)
                )
                if self.boss_aggressive:
                    self.boss_state = "PARRY_COUNTER"
                    self.boss_state_timer = 0.35
                    self.boss_hit_resolved = False
                return

            dmg = outcome.damage_dealt
            self.boss_hp = max(0.0, self.boss_hp - dmg)
            self.boss_state = "STAGGER"
            self.boss_state_timer = 0.55
            self.active_combo_banner = f"BLACK FLASH! (-{int(round(dmg))})"
            self.active_combo_color = config.VIOLET
            self.active_combo_timer = 1.6
            self._spawn_burst_3d(self.bx, 145.0, self.bz, config.VIOLET, 38)
            self._spawn_burst_3d(self.bx, 145.0, self.bz, config.CRIMSON, 18)
            self.floating_texts.append(
                FloatingText3D(self.bx, 200.0, self.bz, 55.0, f"BLACK FLASH -{int(round(dmg))}!", config.VIOLET, 1.1, 1.1)
            )
        else:
            self.floating_texts.append(
                FloatingText3D(self.px, 185.0 + self.py, self.pz, 35.0, "BLACK FLASH (OUT OF RANGE)", config.VIOLET, 0.8, 0.8)
            )

    def _trigger_cursed_cleave(self) -> None:
        if not self.has_energy_powers:
            self.floating_texts.append(
                FloatingText3D(self.px, 180.0 + self.py, self.pz, 30.0, f"CLEAVE AT {config.UNLOCK_ENERGY_HITS} HITS", config.GRAY, 0.7, 0.7)
            )
            return
        if self.player_energy < config.CLEAVE_COST:
            self.floating_texts.append(
                FloatingText3D(self.px, 180.0 + self.py, self.pz, 30.0, "NEED 35 ENERGY!", config.GRAY, 0.7, 0.7)
            )
            return
        self.player_energy -= config.CLEAVE_COST
        fx = math.sin(self.p_yaw)
        fz = math.cos(self.p_yaw)
        self.projectiles.append(
            SlashProjectile3D(
                x=self.px + fx * 40.0,
                y=120.0 + self.py,
                z=self.pz + fz * 40.0,
                vx=fx * 760.0,
                vz=fz * 760.0,
                yaw=self.p_yaw,
                color=config.CYAN,
                life=1.1,
            )
        )
        self.sound.play("punch_heavy")
        self.floating_texts.append(
            FloatingText3D(self.px, 175.0 + self.py, self.pz, 35.0, "CURSED CLEAVE!", config.CYAN, 0.7, 0.7)
        )

    def _trigger_domain_expansion(self) -> None:
        if not self.has_domain:
            self.floating_texts.append(
                FloatingText3D(self.px, 180.0 + self.py, self.pz, 30.0, f"DOMAIN AT {config.UNLOCK_DOMAIN_HITS} HITS", config.GRAY, 0.7, 0.7)
            )
            return
        cost = 0.0 if self.awakened_mode else config.DOMAIN_COST
        if self.player_energy < cost:
            self.floating_texts.append(
                FloatingText3D(self.px, 180.0 + self.py, self.pz, 30.0, "NEED 75 ENERGY!", config.GRAY, 0.7, 0.7)
            )
            return
        self.player_energy -= cost
        self.domain_timer = config.DOMAIN_DURATION
        self.domain_center = (self.px, self.pz)
        self.sound.play("wheel_spin")
        self.hitstop_timer = 0.06
        self.shake_intensity = 14.0
        self.arena_pulse_color = config.VIOLET
        self.arena_pulse_timer = 1.0
        self.shockwaves.append(Shockwave3D(self.px, 4.0, self.pz, config.DOMAIN_RADIUS, config.VIOLET, 0.65, 0.65))
        self.active_combo_banner = "DOMAIN EXPANSION: CURSED VOID"
        self.active_combo_color = config.VIOLET
        self.active_combo_timer = 2.0

    def _trigger_hollow_purple(self) -> None:
        if not self.has_purple:
            self.floating_texts.append(
                FloatingText3D(self.px, 180.0 + self.py, self.pz, 30.0, f"PURPLE AT {config.UNLOCK_PURPLE_HITS} HITS", config.GRAY, 0.7, 0.7)
            )
            return
        cost = 0.0 if self.awakened_mode else config.HOLLOW_PURPLE_COST
        if self.player_energy < cost:
            self.floating_texts.append(
                FloatingText3D(self.px, 180.0 + self.py, self.pz, 30.0, "NEED 80 ENERGY!", config.GRAY, 0.7, 0.7)
            )
            return
        self.player_energy -= cost
        fx = math.sin(self.p_yaw)
        fz = math.cos(self.p_yaw)
        self.projectiles.append(
            SlashProjectile3D(
                x=self.px + fx * 55.0,
                y=130.0 + self.py,
                z=self.pz + fz * 55.0,
                vx=fx * 540.0,
                vz=fz * 540.0,
                yaw=self.p_yaw,
                color=config.VIOLET,
                life=1.6,
                is_purple=True,
                damage=config.HOLLOW_PURPLE_DAMAGE,
                radius=62.0,
            )
        )
        self.sound.play("combo_finisher")
        self.hitstop_timer = 0.05
        self.shake_intensity = 14.0
        self.active_combo_banner = "HOLLOW TECHNIQUE: PURPLE"
        self.active_combo_color = config.VIOLET
        self.active_combo_timer = 1.6

    def _update(self, dt: float, snapshot: PoseSnapshot) -> None:
        self.elapsed += dt
        keys = pygame.key.get_pressed()

        # Passive energy trickle (locked until 15 hits / Level 2)
        if self.has_energy_powers:
            regen = config.AWAKENED_ENERGY_REGEN if self.awakened_mode else 3.5
            self.player_energy = min(config.MAX_ENERGY, self.player_energy + regen * dt)
        else:
            self.player_energy = 0.0

        # Active Domain Expansion tick & boss suppression
        if self.domain_timer > 0.0:
            self.domain_timer = max(0.0, self.domain_timer - dt)
            if self.sandbox_mode != "TARGET RANGE":
                dist_dom = math.hypot(self.bx - self.domain_center[0], self.bz - self.domain_center[1])
                if dist_dom <= config.DOMAIN_RADIUS:
                    self.boss_hp = max(0.0, self.boss_hp - 8.0 * dt)
                    # Slow boss attack cooldown inside Domain
                    self.boss_attack_cooldown += 0.55 * dt

        # Camera keyboard orbit
        if keys[pygame.K_q] or keys[pygame.K_LEFT]:
            self.camera.yaw -= config.CAMERA_ORBIT_SPEED * dt
        if keys[pygame.K_e] or keys[pygame.K_RIGHT]:
            self.camera.yaw += config.CAMERA_ORBIT_SPEED * dt
        if keys[pygame.K_UP]:
            self.camera.pitch += config.CAMERA_ORBIT_SPEED * 0.6 * dt
        if keys[pygame.K_DOWN]:
            self.camera.pitch -= config.CAMERA_ORBIT_SPEED * 0.6 * dt

        cam_fx = math.sin(self.camera.yaw)
        cam_fz = math.cos(self.camera.yaw)
        cam_rx = cam_fz
        cam_rz = -cam_fx

        # Dash movement override
        if self.dash_invuln_timer > 0.0:
            self.dash_invuln_timer = max(0.0, self.dash_invuln_timer - dt)

        if self.dash_timer > 0.0:
            self.dash_timer = max(0.0, self.dash_timer - dt)
            self.px += self.dash_vx * dt
            self.pz += self.dash_vz * dt
            self.afterimages.append(
                Afterimage3D(self.px, 110.0 + self.py, self.pz, 22.0, config.CYAN, 0.22, 0.22)
            )
        elif self.keyboard_mode:
            move_f = (1.0 if keys[pygame.K_w] else 0.0) - (1.0 if keys[pygame.K_s] else 0.0)
            move_r = (1.0 if keys[pygame.K_d] else 0.0) - (1.0 if keys[pygame.K_a] else 0.0)
            mag = math.hypot(move_f, move_r)
            if mag > 1e-4:
                move_f /= mag
                move_r /= mag
                speed = config.PLAYER_MOVE_SPEED_3D * (config.AWAKENED_SPEED_MULT if self.awakened_mode else 1.0)
                vx = (cam_fx * move_f + cam_rx * move_r) * speed
                vz = (cam_fz * move_f + cam_rz * move_r) * speed
                self.px += vx * dt
                self.pz += vz * dt

        if self.keyboard_mode:
            self.kb_crouching = bool(keys[pygame.K_c])
            self.kb_guarding = bool(keys[pygame.K_f]) and not self.kb_crouching
            if self.kb_move_timer > 0.0:
                self.kb_move_timer = max(0.0, self.kb_move_timer - dt)
                if self.kb_move_timer <= 0.0:
                    self.kb_active_move = None
            is_guarding = self.kb_guarding
            is_crouching = self.kb_crouching
            self.tracker.pop_moves()
        else:
            if self.auto_dash_cooldown > 0.0:
                self.auto_dash_cooldown = max(0.0, self.auto_dash_cooldown - dt)

            if self.dash_timer <= 0.0:
                strafe = snapshot.lean_x * config.PLAYER_MOVE_SPEED_3D * 0.85
                rx = math.cos(self.p_yaw)
                rz = -math.sin(self.p_yaw)
                self.px += rx * strafe * dt
                self.pz += rz * strafe * dt

                # Autonomous Shadow Step Dash on hard lean (once unlocked)
                if (
                    self.has_energy_powers
                    and abs(snapshot.lean_x) > 0.72
                    and self.auto_dash_cooldown <= 0.0
                    and self.player_energy >= config.DASH_COST
                ):
                    sign = 1.0 if snapshot.lean_x > 0 else -1.0
                    self.player_energy -= config.DASH_COST
                    self.dash_vx = rx * sign * config.DASH_SPEED
                    self.dash_vz = rz * sign * config.DASH_SPEED
                    self.dash_timer = config.DASH_DURATION
                    self.dash_invuln_timer = config.DASH_DURATION + 0.08
                    self.auto_dash_cooldown = 1.25
                    self.sound.play("punch_light")
                    self.floating_texts.append(
                        FloatingText3D(self.px, 165.0 + self.py, self.pz, 30.0, "SHADOW STEP!", config.CYAN, 0.55, 0.55)
                    )

            # Autonomous Awakened Power Form when Cursed Energy reaches 100% (once unlocked)
            if self.has_domain and not self.awakened_mode and self.player_energy >= config.MAX_ENERGY - 0.5:
                self.awakened_mode = True
                self.adapt_banner_text = "AUTO-AWAKENED: POWER FORM UNLEASHED!"
                self.adapt_banner_timer = 2.4
                self.sound.play("wheel_spin")
                self.shockwaves.append(Shockwave3D(self.px, 4.0, self.pz, 220.0, config.VIOLET, 0.45, 0.45))
                self._spawn_burst_3d(self.px, 120.0 + self.py, self.pz, config.VIOLET, 24)

            is_guarding = snapshot.is_guarding
            is_crouching = snapshot.is_crouching
            if self.webcam_punch_timer > 0.0:
                self.webcam_punch_timer = max(0.0, self.webcam_punch_timer - dt)
                if self.webcam_punch_timer <= 0.0:
                    self.webcam_punch_anim = None

            for token in self.tracker.pop_moves():
                if token == "HANDS_UP":
                    if self.domain_timer <= 0.0 and (self.awakened_mode or self.player_energy >= config.DOMAIN_COST):
                        self._trigger_domain_expansion()
                    else:
                        self._trigger_hollow_purple()
                    continue
                if token == "DOUBLE_THRUST":
                    if self.player_energy >= config.BLACK_FLASH_COST:
                        self._trigger_black_flash()
                    elif self.player_energy >= config.CLEAVE_COST:
                        self._trigger_cursed_cleave()
                    continue

                # Autonomous boxing step-in footwork if slightly out of range
                if self.sandbox_mode != "TARGET RANGE":
                    dist_b = math.hypot(self.bx - self.px, self.bz - self.pz)
                    if dist_b > config.STRIKE_REACH_3D * 0.90:
                        step = min(65.0, dist_b - 135.0)
                        if step > 0.0:
                            self.px += math.sin(self.p_yaw) * step
                            self.pz += math.cos(self.p_yaw) * step

                self.webcam_punch_anim = token
                self.webcam_punch_timer = 0.22
                self._process_player_strike(token)

        # Vertical jump physics
        if self.py > 0.0 or self.p_vy > 0.0:
            self.py += self.p_vy * dt
            self.p_vy -= config.GRAVITY_3D * dt
            if self.py <= 0.0:
                self.py = 0.0
                self.p_vy = 0.0

        lim = config.WORLD_HALF_SIZE - 55.0
        self.px = max(-lim, min(lim, self.px))
        self.pz = max(-lim, min(lim, self.pz))

        self._update_facing_angles()
        self._update_projectiles(dt)

        # Update 3D heavy bags spring physics
        for bag in self.bags:
            if bag.flash_timer > 0.0:
                bag.flash_timer = max(0.0, bag.flash_timer - dt)
            bag.vel_x += (-28.0 * bag.sway_x - 6.5 * bag.vel_x) * dt
            bag.vel_z += (-28.0 * bag.sway_z - 6.5 * bag.vel_z) * dt
            bag.sway_x += bag.vel_x * dt
            bag.sway_z += bag.vel_z * dt

        # Prune combo buffer
        now = time.perf_counter()
        while self.combo_buffer and (now - self.combo_buffer[0][0]) > config.COMBO_WINDOW:
            self.combo_buffer.popleft()

        # Update Mahoraga AI & Anti-Turtle
        if self.sandbox_mode != "TARGET RANGE":
            should_slam = self.adapter.update(dt, is_guarding)
            if (
                should_slam
                and self.boss_aggressive
                and self.boss_state in ("IDLE", "WINDUP")
            ):
                self.boss_state = "OVERHEAD_TELEGRAPH"
                self.boss_state_timer = config.OVERHEAD_SLAM_TELEGRAPH
                self.boss_hit_resolved = False
                self.sound.play("slam_warning")

            for spin in self.adapter.pop_wheel_spins():
                self.wheel_target_deg += config.WHEEL_STEP_DEG
                self.wheel_flash_timer = 0.55
                self.adapt_banner_text = spin.banner_text
                self.adapt_banner_timer = 2.6
                self.arena_pulse_color = config.GOLD
                self.arena_pulse_timer = 0.50
                self.sound.play("wheel_spin")
                self._spawn_burst_3d(self.bx, 250.0, self.bz, config.GOLD, 20)

            self._update_boss(dt, is_guarding, is_crouching)
        else:
            self.adapter.pop_wheel_spins()

        if self.sandbox_mode == "TRAINING SANDBOX":
            self.player_hp = min(config.PLAYER_MAX_HP, self.player_hp + 12.0 * dt)
            if self.boss_hp <= 1.0:
                self.boss_hp = self.level_cfg["boss_hp"]
                self.adapt_banner_text = "TRAINING DUMMY RESTORED"
                self.adapt_banner_timer = 1.4

        # Smooth camera follow (auto-orbits behind player facing the enemy)
        manual_orbit = (
            self.dragging_mouse
            or keys[pygame.K_q]
            or keys[pygame.K_e]
            or keys[pygame.K_LEFT]
            or keys[pygame.K_RIGHT]
        )
        if self.auto_follow_cam and not manual_orbit:
            desired_yaw = self.p_yaw + 0.22
            yaw_diff = ((desired_yaw - self.camera.yaw + math.pi) % math.tau) - math.pi
            self.camera.yaw += yaw_diff * min(1.0, dt * 6.5)

        if self.sandbox_mode == "TARGET RANGE":
            tx, ty, tz = self.px, 95.0 + self.py * 0.4, self.pz
        else:
            tx = 0.42 * self.px + 0.58 * self.bx
            ty = 105.0 + self.py * 0.25
            tz = 0.42 * self.pz + 0.58 * self.bz
        self.camera.target = (
            self.camera.target[0] + (tx - self.camera.target[0]) * min(1.0, dt * 8.0),
            self.camera.target[1] + (ty - self.camera.target[1]) * min(1.0, dt * 8.0),
            self.camera.target[2] + (tz - self.camera.target[2]) * min(1.0, dt * 8.0),
        )

        self._update_visuals_only(dt)

        if self.sandbox_mode in ("BOSS FIGHT", "OVERDRIVE POWER"):
            if self.boss_hp <= 0.0:
                if self.level_idx < len(config.LEVELS) - 1:
                    self._advance_level()
                else:
                    self.boss_hp = 0.0
                    self.match_over = "VICTORY"
            elif self.player_hp <= 0.0:
                self.player_hp = 0.0
                self.match_over = "DEFEAT"

    def _advance_level(self) -> None:
        self.level_idx += 1
        cfg = self.level_cfg
        self.adapter.configure_level(cfg["max_res"], cfg["res_gain"])
        self.boss_hp = cfg["boss_hp"]
        self.player_hp = min(config.PLAYER_MAX_HP, self.player_hp + (config.PLAYER_MAX_HP - self.player_hp) * 0.5)
        self.bx, self.bz = 0.0, 170.0
        self.px, self.pz = 0.0, -170.0
        self.boss_state = "IDLE"
        self.boss_attack_cooldown = cfg["attack_interval"]
        self.sound.play("wheel_spin")
        self.shockwaves.append(Shockwave3D(self.bx, 4.0, self.bz, 320.0, config.GOLD, 0.55, 0.55))
        self.adapt_banner_text = f"LEVEL CLEAR! NEXT: {cfg['name']}"
        self.adapt_banner_timer = 3.2

    def _update_projectiles(self, dt: float) -> None:
        alive: List[SlashProjectile3D] = []
        for proj in self.projectiles:
            proj.life -= dt
            if proj.life <= 0.0:
                continue
            proj.x += proj.vx * dt
            proj.z += proj.vz * dt

            for bag in self.bags:
                if math.hypot(bag.x - proj.x, bag.z - proj.z) < proj.radius + 24.0:
                    bag.vel_x += proj.vx * (0.65 if proj.is_purple else 0.35)
                    bag.vel_z += proj.vz * (0.65 if proj.is_purple else 0.35)
                    bag.hits += 5 if proj.is_purple else 2
                    bag.flash_timer = 0.25
                    self._spawn_burst_3d(proj.x, proj.y, proj.z, proj.color, 20 if proj.is_purple else 14)

            if (
                not proj.hit_boss
                and self.sandbox_mode != "TARGET RANGE"
                and math.hypot(self.bx - proj.x, self.bz - proj.z) < proj.radius + 32.0
            ):
                proj.hit_boss = True
                tech_key = "HOLLOW_PURPLE" if proj.is_purple else "CLEAVE"
                outcome = self.adapter.register_technique(tech_key, proj.damage)
                if outcome.immune:
                    self.sound.play("parry")
                    self._spawn_burst_3d(self.bx, 130.0, self.bz, config.GOLD_BRIGHT, 26)
                    self.floating_texts.append(
                        FloatingText3D(self.bx, 185.0, self.bz, 45.0, f"IMMUNE TO {tech_key.replace('_', ' ')}!", config.GOLD_BRIGHT, 1.0, 1.0)
                    )
                else:
                    dmg = outcome.damage_dealt
                    self.boss_hp = max(0.0, self.boss_hp - dmg)
                    self.sound.play("combo_finisher" if proj.is_purple else "punch_heavy")
                    self.shake_intensity = max(self.shake_intensity, 20.0 if proj.is_purple else 10.0)
                    self._spawn_burst_3d(self.bx, 130.0, self.bz, proj.color, 40 if proj.is_purple else 22)
                    if proj.is_purple:
                        self.shockwaves.append(Shockwave3D(self.bx, 4.0, self.bz, 320.0, config.VIOLET, 0.55, 0.55))
                        self.boss_state = "STAGGER"
                        self.boss_state_timer = 0.55
                    lbl = f"PURPLE -{int(round(dmg))}!" if proj.is_purple else f"CLEAVE -{int(round(dmg))}"
                    self.floating_texts.append(
                        FloatingText3D(self.bx, 185.0, self.bz, 45.0, lbl, proj.color, 0.95, 0.95)
                    )
                if not proj.is_purple:
                    continue

            if abs(proj.x) < config.WORLD_HALF_SIZE + 80.0 and abs(proj.z) < config.WORLD_HALF_SIZE + 80.0:
                alive.append(proj)
        self.projectiles = alive

    def _update_facing_angles(self) -> None:
        if self.sandbox_mode == "TARGET RANGE" and self.bags:
            nearest = min(
                self.bags,
                key=lambda b: math.hypot(b.x - self.px, b.z - self.pz),
            )
            dx = nearest.x - self.px
            dz = nearest.z - self.pz
            if math.hypot(dx, dz) > 10.0:
                self.p_yaw = math.atan2(dx, dz)
        elif self.sandbox_mode != "TARGET RANGE":
            dx = self.bx - self.px
            dz = self.bz - self.pz
            if math.hypot(dx, dz) > 10.0:
                self.p_yaw = math.atan2(dx, dz)
                self.b_yaw = math.atan2(-dx, -dz)

    def _process_player_strike(self, token: str) -> None:
        now = time.perf_counter()
        self.last_detected_move = token
        self.combo_buffer.append((now, token))

        # Spawn fist afterimage
        fx, fz = math.sin(self.p_yaw), math.cos(self.p_yaw)
        self.afterimages.append(
            Afterimage3D(self.px + fx * 65.0, 145.0 + self.py, self.pz + fz * 65.0, 12.0, config.GOLD_BRIGHT, 0.18, 0.18)
        )

        hit_bag = self._try_hit_3d_bag(token)
        if hit_bag:
            self.player_energy = min(config.MAX_ENERGY, self.player_energy + config.ENERGY_PER_HIT * 0.6)

        if self.sandbox_mode == "TARGET RANGE":
            if not hit_bag:
                self.sound.play("punch_light")
            return

        dist_to_boss = math.hypot(self.bx - self.px, self.bz - self.pz)
        if dist_to_boss > config.STRIKE_REACH_3D:
            if not hit_bag:
                # In Webcam Mode, fire a Cursed Cleave if out of melee reach with energy
                if not self.keyboard_mode and self.player_energy >= config.CLEAVE_COST:
                    self._trigger_cursed_cleave()
                else:
                    self.sound.play("punch_light")
                    self.floating_texts.append(
                        FloatingText3D(self.px, 165.0 + self.py, self.pz, 35.0, "WHIFF!", config.GRAY, 0.55, 0.55)
                    )
            return

        base_dmg = config.MOVE_DAMAGE.get(token, 10.0)
        if self.awakened_mode:
            base_dmg *= config.AWAKENED_DAMAGE_MULT
        outcome = self.adapter.register_strike(token, base_dmg)

        impact_x = 0.5 * (self.px + self.bx)
        impact_y = (165.0 if token == "U" else 135.0) + self.py
        impact_z = 0.5 * (self.pz + self.bz)

        if (outcome.parried or outcome.immune) and self.domain_timer <= 0.0:
            self.sound.play("parry")
            self.hitstop_timer = config.HITSTOP_DURATION
            self.shake_intensity = 10.0
            self._spawn_burst_3d(impact_x, impact_y, impact_z, config.GOLD_BRIGHT, 22)
            txt = "ADAPTED! 0 DMG" if outcome.immune else "PARRIED!"
            self.floating_texts.append(
                FloatingText3D(impact_x, impact_y + 25.0, impact_z, 45.0, txt, config.GOLD_BRIGHT, 1.0, 1.0)
            )
            if self.boss_aggressive:
                self.boss_state = "PARRY_COUNTER"
                self.boss_state_timer = 0.35
                self.boss_hit_resolved = False
            return

        dealt = base_dmg if self.domain_timer > 0.0 else outcome.damage_dealt
        self._register_hit_milestone()
        if self.has_energy_powers:
            self.player_energy = min(config.MAX_ENERGY, self.player_energy + config.ENERGY_PER_HIT)
        self.boss_hp = max(0.0, self.boss_hp - dealt)
        is_heavy = token in ("H_L", "H_R", "U")
        self.sound.play("punch_heavy" if is_heavy else "punch_light")
        self.shake_intensity = max(self.shake_intensity, 6.0 if is_heavy else 3.5)

        spark_color = config.CYAN if outcome.resistance_applied < 0.35 else config.ORANGE
        self._spawn_burst_3d(impact_x, impact_y, impact_z, spark_color, 15 if is_heavy else 9)

        dmg_txt = f"-{int(round(outcome.damage_dealt))}"
        if outcome.resistance_applied >= 0.25:
            dmg_txt += f" (RES {int(round(outcome.resistance_applied * 100))}%)"
        self.floating_texts.append(
            FloatingText3D(impact_x, impact_y + 20.0, impact_z, 40.0, dmg_txt, spark_color, 0.85, 0.85)
        )

        # Check 3-hit named combos
        if len(self.combo_buffer) >= 3:
            last_three = tuple(tok for _, tok in list(self.combo_buffer)[-3:])
            combo_info = config.COMBOS.get(last_three)
            if combo_info is not None:
                bonus = combo_info["bonus_damage"] * (1.0 - outcome.resistance_applied * 0.5)
                self.boss_hp = max(0.0, self.boss_hp - bonus)
                self.player_energy = min(config.MAX_ENERGY, self.player_energy + 20.0)
                self.sound.play("combo_finisher")
                self.hitstop_timer = config.HITSTOP_DURATION
                self.shake_intensity = 16.0
                self.arena_pulse_color = combo_info["color"]
                self.arena_pulse_timer = 0.55
                self.shockwaves.append(Shockwave3D(self.bx, 4.0, self.bz, 240.0, combo_info["color"], 0.45, 0.45))
                self.active_combo_banner = f"{combo_info['name'].upper()}! (+{int(round(bonus))})"
                self.active_combo_color = combo_info["color"]
                self.active_combo_timer = 1.6
                self._spawn_burst_3d(impact_x, impact_y, impact_z, combo_info["color"], 32)
                self.boss_state = "STAGGER"
                self.boss_state_timer = 0.45
                self.combo_buffer.clear()
                # In Webcam Mode, auto-chain Black Flash if energy is ready
                if not self.keyboard_mode and self.player_energy >= config.BLACK_FLASH_COST:
                    self._trigger_black_flash()

    def _register_hit_milestone(self) -> None:
        self.total_hits += 1
        if self.total_hits == config.UNLOCK_ENERGY_HITS:
            self.player_energy = max(self.player_energy, 50.0)
            self.sound.play("wheel_spin")
            self.adapt_banner_text = "15 HITS! UNLOCKED CURSED ENERGY, CLEAVE [G] & DASH [SHIFT]!"
            self.adapt_banner_timer = 3.2
        elif self.total_hits == config.UNLOCK_BLACK_FLASH_HITS:
            self.sound.play("wheel_spin")
            self.adapt_banner_text = "35 HITS! UNLOCKED BLACK FLASH [B]!"
            self.adapt_banner_timer = 3.2
        elif self.total_hits == config.UNLOCK_DOMAIN_HITS:
            self.sound.play("wheel_spin")
            self.adapt_banner_text = "60 HITS! UNLOCKED AWAKENED [X] & DOMAIN EXPANSION [T]!"
            self.adapt_banner_timer = 3.2
        elif self.total_hits == config.UNLOCK_PURPLE_HITS:
            self.sound.play("wheel_spin")
            self.adapt_banner_text = "90 HITS! UNLOCKED HOLLOW PURPLE [Y]!"
            self.adapt_banner_timer = 3.2

    def _try_hit_3d_bag(self, token: str) -> bool:
        for bag in self.bags:
            dx = bag.x - self.px
            dz = bag.z - self.pz
            dist = math.hypot(dx, dz)
            if dist <= config.STRIKE_REACH_3D * 0.85:
                nx = dx / max(1.0, dist)
                nz = dz / max(1.0, dist)
                impulse = 260.0 if token in ("H_L", "H_R", "U") else 160.0
                bag.vel_x += nx * impulse
                bag.vel_z += nz * impulse
                bag.hits += 1
                bag.flash_timer = 0.16
                self.sound.play("punch_heavy" if impulse > 200 else "punch_light")
                self._spawn_burst_3d(bag.x, 125.0, bag.z, config.CYAN, 12)
                self.floating_texts.append(
                    FloatingText3D(bag.x, 185.0, bag.z, 35.0, f"HIT #{bag.hits} ({token})", config.CYAN, 0.75, 0.75)
                )
                return True
        return False

    def _update_boss(self, dt: float, is_guarding: bool, is_crouching: bool) -> None:
        if not self.boss_aggressive:
            self.boss_state = "IDLE"
            return

        dx = self.px - self.bx
        dz = self.pz - self.bz
        dist = math.hypot(dx, dz)
        cfg = self.level_cfg
        if self.boss_state == "IDLE" and dist > 195.0:
            step = cfg["stalk_speed"] * dt
            self.bx += (dx / dist) * step
            self.bz += (dz / dist) * step

        if self.boss_state == "IDLE":
            self.boss_attack_cooldown -= dt
            if self.boss_attack_cooldown <= 0.0 and dist <= 235.0:
                self.boss_state = "WINDUP"
                self.boss_state_timer = cfg["windup"]
                self.boss_hit_resolved = False

        elif self.boss_state == "WINDUP":
            self.boss_state_timer -= dt
            if self.boss_state_timer <= 0.0:
                self.boss_state = "STRIKE"
                self.boss_state_timer = 0.28
                if dist <= 255.0:
                    self._resolve_boss_attack(
                        cfg["damage"],
                        unblockable=False,
                        is_guarding=is_guarding,
                        is_crouching=is_crouching,
                    )

        elif self.boss_state == "STRIKE":
            self.boss_state_timer -= dt
            if self.boss_state_timer <= 0.0:
                self.boss_state = "IDLE"
                self.boss_attack_cooldown = cfg["attack_interval"]

        elif self.boss_state == "PARRY_COUNTER":
            self.boss_state_timer -= dt
            if not self.boss_hit_resolved and self.boss_state_timer <= 0.18:
                self.boss_hit_resolved = True
                if dist <= 265.0:
                    self._resolve_boss_attack(
                        cfg["counter_damage"],
                        unblockable=False,
                        is_guarding=is_guarding,
                        is_crouching=is_crouching,
                    )
            if self.boss_state_timer <= 0.0:
                self.boss_state = "IDLE"
                self.boss_attack_cooldown = cfg["attack_interval"] * 0.9

        elif self.boss_state == "OVERHEAD_TELEGRAPH":
            self.boss_state_timer -= dt
            if self.boss_state_timer <= 0.0:
                self.boss_state = "OVERHEAD_SLAM"
                self.boss_state_timer = 0.35
                self.sound.play("slam_hit")
                self.shake_intensity = 15.0
                self.shockwaves.append(Shockwave3D(self.px, 4.0, self.pz, 220.0, config.CRIMSON, 0.45, 0.45))
                if dist <= 320.0:
                    self._resolve_boss_attack(
                        cfg["slam_damage"],
                        unblockable=True,
                        is_guarding=is_guarding,
                        is_crouching=is_crouching,
                    )

        elif self.boss_state == "OVERHEAD_SLAM":
            self.boss_state_timer -= dt
            if self.boss_state_timer <= 0.0:
                self.boss_state = "IDLE"
                self.boss_attack_cooldown = cfg["attack_interval"]

        elif self.boss_state == "STAGGER":
            self.boss_state_timer -= dt
            if self.boss_state_timer <= 0.0:
                self.boss_state = "IDLE"

    def _resolve_boss_attack(
        self,
        raw_damage: float,
        unblockable: bool,
        is_guarding: bool,
        is_crouching: bool,
    ) -> None:
        if self.dash_invuln_timer > 0.0:
            self.floating_texts.append(
                FloatingText3D(self.px, 185.0 + self.py, self.pz, 45.0, "DASH EVADED!", config.CYAN, 0.85, 0.85)
            )
            return

        if unblockable:
            if is_crouching:
                self.player_energy = min(config.MAX_ENERGY, self.player_energy + config.ENERGY_PER_DODGE)
                self.floating_texts.append(
                    FloatingText3D(self.px, 190.0 + self.py, self.pz, 45.0, "CROUCH DODGED! (+25 EN)", config.GREEN, 1.0, 1.0)
                )
                return
            self.player_hp = max(0.0, self.player_hp - raw_damage)
            self._spawn_burst_3d(self.px, 120.0 + self.py, self.pz, config.CRIMSON, 26)
            self.floating_texts.append(
                FloatingText3D(self.px, 180.0 + self.py, self.pz, 45.0, f"SLAM -{int(raw_damage)}!", config.CRIMSON, 1.1, 1.1)
            )
            return

        if is_guarding:
            reduced = raw_damage * (1.0 - config.GUARD_DAMAGE_REDUCTION)
            self.player_hp = max(0.0, self.player_hp - reduced)
            self.player_energy = min(config.MAX_ENERGY, self.player_energy + config.ENERGY_PER_BLOCK)
            self.sound.play("guard_block")
            self._spawn_burst_3d(self.px, 140.0 + self.py, self.pz, config.CYAN, 14)
            msg = "BLOCKED! (0 DMG)" if reduced <= 0.01 else f"GUARDED -{int(round(reduced))}"
            self.floating_texts.append(
                FloatingText3D(self.px, 180.0 + self.py, self.pz, 40.0, msg, config.CYAN, 0.9, 0.9)
            )
        else:
            self.player_hp = max(0.0, self.player_hp - raw_damage)
            self.sound.play("punch_heavy")
            self.shake_intensity = max(self.shake_intensity, 9.0)
            self._spawn_burst_3d(self.px, 130.0 + self.py, self.pz, config.CRIMSON, 18)
            self.floating_texts.append(
                FloatingText3D(self.px, 175.0 + self.py, self.pz, 40.0, f"-{int(raw_damage)}", config.CRIMSON, 0.9, 0.9)
            )

    def _update_visuals_only(self, dt: float) -> None:
        diff = self.wheel_target_deg - self.wheel_angle_deg
        if abs(diff) > 0.1:
            self.wheel_angle_deg += diff * min(1.0, dt * 10.0)
        else:
            self.wheel_angle_deg = self.wheel_target_deg

        if self.wheel_flash_timer > 0.0:
            self.wheel_flash_timer = max(0.0, self.wheel_flash_timer - dt)
        if self.arena_pulse_timer > 0.0:
            self.arena_pulse_timer = max(0.0, self.arena_pulse_timer - dt)
        if self.adapt_banner_timer > 0.0:
            self.adapt_banner_timer = max(0.0, self.adapt_banner_timer - dt)
        if self.active_combo_timer > 0.0:
            self.active_combo_timer = max(0.0, self.active_combo_timer - dt)
        if self.shake_intensity > 0.0:
            self.shake_intensity = max(0.0, self.shake_intensity - config.SCREEN_SHAKE_DECAY * dt)

        # Ambient embers
        for e in self.embers:
            e.y += e.vy * dt
            e.x += math.sin(self.elapsed * 1.4 + e.drift_phase) * 14.0 * dt
            if e.y > 380.0:
                e.y = 8.0
                e.x = random.uniform(-760.0, 760.0)
                e.z = random.uniform(-760.0, 760.0)

        # Shockwaves
        alive_sw: List[Shockwave3D] = []
        for sw in self.shockwaves:
            sw.life -= dt
            if sw.life > 0.0:
                alive_sw.append(sw)
        self.shockwaves = alive_sw

        # Afterimages
        alive_ai: List[Afterimage3D] = []
        for ai in self.afterimages:
            ai.life -= dt
            if ai.life > 0.0:
                alive_ai.append(ai)
        self.afterimages = alive_ai

        # Particles
        alive_p: List[Particle3D] = []
        for p in self.particles:
            p.life -= dt
            if p.life > 0.0:
                p.x += p.vx * dt
                p.y += p.vy * dt
                p.z += p.vz * dt
                p.vy -= 520.0 * dt
                if p.y < 2.0:
                    p.y = 2.0
                    p.vy *= -0.45
                alive_p.append(p)
        self.particles = alive_p

        alive_t: List[FloatingText3D] = []
        for ft in self.floating_texts:
            ft.life -= dt
            if ft.life > 0.0:
                ft.y += ft.vy * dt
                alive_t.append(ft)
        self.floating_texts = alive_t

    def _spawn_burst_3d(
        self, x: float, y: float, z: float, color: Tuple[int, int, int], count: int
    ) -> None:
        for _ in range(count):
            theta = random.uniform(0.0, math.tau)
            phi = random.uniform(-0.4, 1.1)
            spd = random.uniform(140.0, 420.0)
            life = random.uniform(0.25, 0.55)
            self.particles.append(
                Particle3D(
                    x=x,
                    y=y,
                    z=z,
                    vx=math.cos(theta) * math.cos(phi) * spd,
                    vy=math.sin(phi) * spd + 80.0,
                    vz=math.sin(theta) * math.cos(phi) * spd,
                    color=color,
                    radius=random.uniform(3.5, 7.0),
                    life=life,
                    max_life=life,
                )
            )

    # ------------------------------------------------------------------
    # 3D Scene Rendering
    # ------------------------------------------------------------------
    def _render(self, snapshot: PoseSnapshot) -> None:
        if self.shake_intensity > 0.2:
            self.camera.shake_x = random.uniform(-self.shake_intensity, self.shake_intensity)
            self.camera.shake_y = random.uniform(-self.shake_intensity, self.shake_intensity)
        else:
            self.camera.shake_x = 0.0
            self.camera.shake_y = 0.0

        self.camera.update_basis()
        self.dq.clear()

        self.screen.fill(config.BG_COLOR)
        self._queue_3d_arena()
        self._queue_3d_bags()
        if self.sandbox_mode != "TARGET RANGE":
            self._queue_3d_boss()
        self._queue_3d_player(snapshot)
        self._queue_3d_fx()

        self.dq.flush(self.screen)
        self._draw_hud(snapshot)

        if self.match_over is not None:
            self._draw_match_over_overlay()

        pygame.display.flip()

    def _queue_3d_arena(self) -> None:
        lim = config.WORLD_HALF_SIZE
        step = config.GRID_STEP_3D
        border_col = self.arena_pulse_color if self.arena_pulse_timer > 0.0 else config.CYAN_DIM

        # 1. Main 3D Floor Cyber-Grid
        v = -lim
        while v <= lim + 1.0:
            is_edge = abs(abs(v) - lim) < 1.0
            col = border_col if is_edge else config.GRID_COLOR
            w = 4.0 if is_edge else 1.5
            self.dq.add_line((v, 0.0, -lim), (v, 0.0, lim), col, w)
            self.dq.add_line((-lim, 0.0, v), (lim, 0.0, v), col, w)
            v += step

        # 2. Center Dojo Circle
        self.dq.add_floor_ring((0.0, 1.0, 0.0), 210.0, border_col, 32, 2.5)
        self.dq.add_floor_ring((0.0, 1.0, 0.0), 110.0, config.GRID_COLOR, 24, 1.5)

        # 3. Glowing 3D Ring Ropes connecting the 4 corner pillars
        corners = [(-lim, -lim), (lim, -lim), (lim, lim), (-lim, lim)]
        for rope_y, rope_col in ((62.0, config.CYAN_DIM), (118.0, config.CRIMSON_DARK), (174.0, border_col)):
            for i in range(4):
                x1, z1 = corners[i]
                x2, z2 = corners[(i + 1) % 4]
                self.dq.add_line((x1, rope_y, z1), (x2, rope_y, z2), rope_col, 2.5)

        # 4. 4 Corner Pillars with Vertical Light Beams
        for sx, sz in corners:
            self.dq.add_box((sx, 140.0, sz), (28.0, 280.0, 28.0), (22, 28, 42), border_col)
            self.dq.add_line((sx, 280.0, sz), (sx, 540.0, sz), config.CYAN, 2.5)

        # 5. 4 Cardinal Torii-Style Cyber Shrine Gates outside perimeter
        gate_dist = lim + 115.0
        for gx, gz, along_x in ((0.0, gate_dist, True), (0.0, -gate_dist, True), (gate_dist, 0.0, False), (-gate_dist, 0.0, False)):
            span = 110.0
            if along_x:
                p_l, p_r = (gx - span, 0.0, gz), (gx + span, 0.0, gz)
                t_l, t_r = (gx - span, 270.0, gz), (gx + span, 270.0, gz)
                b_l, b_r = (gx - span * 1.22, 280.0, gz), (gx + span * 1.22, 280.0, gz)
            else:
                p_l, p_r = (gx, 0.0, gz - span), (gx, 0.0, gz + span)
                t_l, t_r = (gx, 270.0, gz - span), (gx, 270.0, gz + span)
                b_l, b_r = (gx, 280.0, gz - span * 1.22), (gx, 280.0, gz + span * 1.22)
            self.dq.add_line(p_l, t_l, config.CRIMSON_DARK, 10.0)
            self.dq.add_line(p_r, t_r, config.CRIMSON_DARK, 10.0)
            self.dq.add_line(b_l, b_r, config.CRIMSON, 12.0)
            self.dq.add_line((t_l[0], 225.0, t_l[2]), (t_r[0], 225.0, t_r[2]), config.GOLD, 6.0)

        # 6. Floating Outer Monoliths
        for idx, (mx, mz) in enumerate(((-920.0, -420.0), (920.0, -420.0), (-920.0, 420.0), (920.0, 420.0))):
            bob_y = 210.0 + math.sin(self.elapsed * 1.5 + idx) * 24.0
            self.dq.add_box((mx, bob_y, mz), (42.0, 150.0, 42.0), (18, 22, 34), config.VIOLET)

        # 7. Ambient Drifting Embers
        for e in self.embers:
            self.dq.add_sphere((e.x, e.y, e.z), 3.2, e.color)

    def _queue_3d_bags(self) -> None:
        for bag in self.bags:
            base = (bag.x, 0.0, bag.z)
            top = (bag.x + bag.sway_x * 0.45, 185.0, bag.z + bag.sway_z * 0.45)
            col = config.GOLD_BRIGHT if bag.flash_timer > 0.0 else config.ORANGE
            self.dq.add_floor_ring(base, 36.0, config.GRAY, 16, 2.0)
            self.dq.add_line((bag.x, 220.0, bag.z), top, config.GRAY, 3.0)
            self.dq.add_line(top, (bag.x + bag.sway_x * 0.25, 65.0, bag.z + bag.sway_z * 0.25), col, 34.0, min_px=6)
            self.dq.add_sphere(top, 18.0, col, config.WHITE, 2)

    def _local_to_world(
        self, ox: float, oy: float, oz: float, yaw: float, lx: float, ly: float, lz: float
    ) -> Vec3:
        cy = math.cos(yaw)
        sy = math.sin(yaw)
        wx = ox + lx * cy + lz * sy
        wy = oy + ly
        wz = oz - lx * sy + lz * cy
        return (wx, wy, wz)

    def _queue_3d_player(self, snapshot: PoseSnapshot) -> None:
        if not self.keyboard_mode and snapshot.pose_detected:
            joints = self._build_3d_webcam_skeleton(snapshot)
            is_guarding = snapshot.is_guarding
        else:
            joints = self._build_3d_keyboard_skeleton()
            is_guarding = self.kb_guarding

        bones = (
            ("left_shoulder", "right_shoulder"),
            ("left_shoulder", "left_elbow"),
            ("left_elbow", "left_wrist"),
            ("right_shoulder", "right_elbow"),
            ("right_elbow", "right_wrist"),
            ("left_shoulder", "left_hip"),
            ("right_shoulder", "right_hip"),
            ("left_hip", "right_hip"),
        )
        bone_outer = config.VIOLET if self.awakened_mode else config.CYAN_DIM
        bone_inner = config.GOLD_BRIGHT if self.awakened_mode else config.CYAN
        armor_fill = (28, 22, 46) if self.awakened_mode else (18, 28, 42)

        # 3D Armored Cyber-Torso & Glowing Chest Reactor Core
        if "left_shoulder" in joints and "right_shoulder" in joints and "left_hip" in joints and "right_hip" in joints:
            lsh, rsh = joints["left_shoulder"], joints["right_shoulder"]
            lhp, rhp = joints["left_hip"], joints["right_hip"]
            chest_c = (
                0.25 * (lsh[0] + rsh[0] + lhp[0] + rhp[0]),
                0.25 * (lsh[1] + rsh[1] + lhp[1] + rhp[1]) + 8.0,
                0.25 * (lsh[2] + rsh[2] + lhp[2] + rhp[2]),
            )
            self.dq.add_polygon((lsh, rsh, rhp, lhp), armor_fill, bone_inner, 2)
            self.dq.add_sphere(chest_c, 9.0, bone_inner, config.WHITE, 1)
            # Shoulder Pauldrons
            self.dq.add_sphere(lsh, 10.5, armor_fill, bone_inner, 2)
            self.dq.add_sphere(rsh, 10.5, armor_fill, bone_inner, 2)

        for a, b in bones:
            if a in joints and b in joints:
                is_forearm = "wrist" in a or "wrist" in b
                w_out = 10.0 if is_forearm else 7.0
                self.dq.add_line(joints[a], joints[b], bone_outer, w_out, min_px=2)
                self.dq.add_line(joints[a], joints[b], bone_inner, 3.5, min_px=1)

        for hip_k, lx_foot in (("left_hip", -18.0), ("right_hip", 18.0)):
            if hip_k in joints:
                hip = joints[hip_k]
                foot = self._local_to_world(self.px, 0.0, self.pz, self.p_yaw, lx_foot, 0.0, 0.0)
                knee = (
                    0.5 * (hip[0] + foot[0]),
                    0.5 * (hip[1] + foot[1]) + 8.0,
                    0.5 * (hip[2] + foot[2]) + 10.0,
                )
                self.dq.add_line(hip, knee, armor_fill, 9.0)
                self.dq.add_line(hip, knee, bone_outer, 4.0)
                self.dq.add_line(knee, foot, armor_fill, 8.0)
                self.dq.add_line(knee, foot, bone_inner, 3.0)
                self.dq.add_sphere(knee, 7.0, armor_fill, bone_inner, 2)

        if "nose" in joints:
            nx, ny, nz = joints["nose"]
            # Layered Cyber-Helmet & Glowing Visor
            self.dq.add_sphere((nx, ny + 3.0, nz), 17.5, armor_fill, bone_inner, 2)
            v_l = self._local_to_world(nx, ny + 2.0, nz, self.p_yaw, -11.0, 0.0, 13.0)
            v_r = self._local_to_world(nx, ny + 2.0, nz, self.p_yaw, 11.0, 0.0, 13.0)
            self.dq.add_line(v_l, v_r, config.WHITE if self.awakened_mode else config.CYAN, 4.5)

        for name, pt in joints.items():
            if name in ("nose", "left_shoulder", "right_shoulder"):
                continue
            if "wrist" in name:
                # Glowing Boxing Gauntlets
                self.dq.add_sphere(pt, 10.5, bone_outer, config.GOLD_BRIGHT if self.awakened_mode else config.WHITE, 2)
            else:
                self.dq.add_sphere(pt, 5.5, config.WHITE)

        self.dq.add_floor_ring((self.px, 1.0, self.pz), 42.0, config.CYAN if is_guarding else (config.VIOLET if self.awakened_mode else config.CYAN_DIM), 18, 2.5)

        if self.awakened_mode:
            # Orbiting 3D Awakened Power Ring & Aura
            ring_y = self.py + 125.0 + math.sin(self.elapsed * 4.0) * 12.0
            self.dq.add_floor_ring((self.px, ring_y, self.pz), 58.0, config.VIOLET, 16, 2.5)
            orb_ang = self.elapsed * 4.5
            for k in range(3):
                oa = orb_ang + k * (math.tau / 3.0)
                self.dq.add_sphere(
                    (self.px + math.cos(oa) * 58.0, ring_y, self.pz + math.sin(oa) * 58.0),
                    6.5,
                    config.GOLD_BRIGHT,
                )

        if is_guarding:
            shield_c = self._local_to_world(self.px, self.py + 135.0, self.pz, self.p_yaw, 0.0, 0.0, 40.0)
            self.dq.add_sphere(shield_c, 32.0, (0, 110, 150), config.WHITE, 2)
            self.dq.add_text((self.px, self.py + 215.0, self.pz), "GUARD (100%)", self.font_xs, config.CYAN)

    def _build_3d_webcam_skeleton(self, snapshot: PoseSnapshot) -> Dict[str, Vec3]:
        lms = snapshot.landmarks
        if "left_hip" in lms and "right_hip" in lms:
            ax = 0.5 * (lms["left_hip"][0] + lms["right_hip"][0])
            ay = 0.5 * (lms["left_hip"][1] + lms["right_hip"][1])
        else:
            ax = 0.5 * (lms["left_shoulder"][0] + lms["right_shoulder"][0])
            ay = 0.5 * (lms["left_shoulder"][1] + lms["right_shoulder"][1]) + 0.25

        scale = 260.0
        punch = self.webcam_punch_anim
        ext = math.sin(math.pi * (self.webcam_punch_timer / 0.22)) if self.webcam_punch_timer > 0.0 else 0.0
        mapped: Dict[str, Vec3] = {}
        for name, (nx, ny) in lms.items():
            lx = (nx - ax) * scale
            ly = 85.0 - (ny - ay) * scale
            lz = 14.0 if "wrist" in name else 0.0
            if punch == "L" and "left_wrist" in name:
                lz += 76.0 * ext
            elif punch == "R" and "right_wrist" in name:
                lz += 76.0 * ext
            elif punch in ("H_L", "H_R") and "wrist" in name:
                lz += 58.0 * ext
            elif punch == "U" and "wrist" in name:
                lz += 44.0 * ext
                ly += 35.0 * ext
            mapped[name] = self._local_to_world(self.px, self.py, self.pz, self.p_yaw, lx, ly, lz)
        return mapped

    def _build_3d_keyboard_skeleton(self) -> Dict[str, Vec3]:
        crouch_dy = -42.0 if self.kb_crouching else 0.0
        bob = math.sin(self.elapsed * 5.0) * 3.5
        hip_y = 88.0 + crouch_dy
        sh_y = hip_y + 68.0 + bob
        nose_y = sh_y + 28.0

        # Smooth strike curve (0 -> 1 -> 0)
        ext = 0.0
        if self.kb_active_move is not None and self.kb_move_duration > 0.0:
            prog = 1.0 - (self.kb_move_timer / self.kb_move_duration)
            ext = math.sin(math.pi * max(0.0, min(1.0, prog)))

        l_el = (-26.0, sh_y - 24.0, 10.0)
        r_el = (26.0, sh_y - 24.0, 10.0)
        l_wr = (-14.0, sh_y - 4.0, 28.0)
        r_wr = (14.0, sh_y - 4.0, 28.0)

        if self.kb_guarding:
            l_wr = (-10.0, nose_y - 4.0, 26.0)
            r_wr = (10.0, nose_y - 4.0, 26.0)
        elif self.kb_active_move == "L":
            l_el = (-26.0 + 14.0 * ext, sh_y - 24.0 * (1.0 - ext), 10.0 + 36.0 * ext)
            l_wr = (-14.0 + 10.0 * ext, sh_y - 4.0 + 8.0 * ext, 28.0 + 72.0 * ext)
        elif self.kb_active_move == "R":
            r_el = (26.0 - 14.0 * ext, sh_y - 24.0 * (1.0 - ext), 10.0 + 36.0 * ext)
            r_wr = (14.0 - 10.0 * ext, sh_y - 4.0 + 8.0 * ext, 28.0 + 72.0 * ext)
        elif self.kb_active_move == "H_L":
            l_el = (-26.0 - 12.0 * ext, sh_y - 24.0 * (1.0 - ext), 10.0 + 32.0 * ext)
            l_wr = (-14.0 + 34.0 * ext, sh_y + 6.0 * ext, 28.0 + 52.0 * ext)
        elif self.kb_active_move == "H_R":
            r_el = (26.0 + 12.0 * ext, sh_y - 24.0 * (1.0 - ext), 10.0 + 32.0 * ext)
            r_wr = (14.0 - 34.0 * ext, sh_y + 6.0 * ext, 28.0 + 52.0 * ext)
        elif self.kb_active_move == "U":
            r_el = (26.0 - 10.0 * ext, sh_y - 10.0, 10.0 + 24.0 * ext)
            r_wr = (14.0 - 8.0 * ext, sh_y + 66.0 * ext, 28.0 + 34.0 * ext)

        local_pts = {
            "nose": (0.0, nose_y, 6.0),
            "left_shoulder": (-22.0, sh_y, 0.0),
            "right_shoulder": (22.0, sh_y, 0.0),
            "left_elbow": l_el,
            "right_elbow": r_el,
            "left_wrist": l_wr,
            "right_wrist": r_wr,
            "left_hip": (-16.0, hip_y, 0.0),
            "right_hip": (16.0, hip_y, 0.0),
        }
        return {
            k: self._local_to_world(self.px, self.py, self.pz, self.p_yaw, lx, ly, lz)
            for k, (lx, ly, lz) in local_pts.items()
        }

    def _queue_3d_boss(self) -> None:
        bob = math.sin(self.elapsed * 3.2) * 4.5
        recoil = -22.0 if self.boss_state == "STAGGER" else (32.0 if self.boss_state in ("STRIKE", "PARRY_COUNTER") else 0.0)

        def bpt(lx: float, ly: float, lz: float) -> Vec3:
            return self._local_to_world(self.bx, self.by, self.bz, self.b_yaw, lx, ly + bob, lz + recoil)

        self.dq.add_floor_ring((self.bx, 1.0, self.bz), 62.0, config.CRIMSON_DARK, 22, 3.0)

        if self.boss_state == "OVERHEAD_TELEGRAPH":
            prog = 1.0 - (self.boss_state_timer / config.OVERHEAD_SLAM_TELEGRAPH)
            self.dq.add_floor_ring((self.px, 3.0, self.pz), 85.0, config.CRIMSON, 24, 4.0)
            self.dq.add_floor_ring((self.px, 3.0, self.pz), 85.0 * prog, config.GOLD_BRIGHT, 24, 3.0)
            self.dq.add_text((self.px, 220.0, self.pz), "UNBLOCKABLE! CROUCH!", self.font_sm, config.GOLD_BRIGHT)

        # Armored Legs & Waist Tassets
        self.dq.add_line(bpt(-22.0, 95.0, 0.0), bpt(-30.0, 0.0, 0.0), config.CRIMSON_DARK, 14.0)
        self.dq.add_line(bpt(22.0, 95.0, 0.0), bpt(30.0, 0.0, 0.0), config.CRIMSON_DARK, 14.0)
        self.dq.add_line(bpt(-22.0, 95.0, 0.0), bpt(-30.0, 0.0, 0.0), config.CRIMSON, 4.0)
        self.dq.add_line(bpt(22.0, 95.0, 0.0), bpt(30.0, 0.0, 0.0), config.CRIMSON, 4.0)
        self.dq.add_box(bpt(0.0, 148.0, 0.0), (78.0, 102.0, 42.0), (32, 16, 26), config.CRIMSON)
        self.dq.add_box(bpt(0.0, 165.0, 22.0), (54.0, 42.0, 12.0), config.CRIMSON_DARK, config.GOLD)

        # Spiked Shoulder Pauldrons
        self.dq.add_sphere(bpt(-44.0, 188.0, 0.0), 17.0, config.CRIMSON_DARK, config.CRIMSON, 2)
        self.dq.add_sphere(bpt(44.0, 188.0, 0.0), 17.0, config.CRIMSON_DARK, config.CRIMSON, 2)

        # Horned & 4-Winged Head Silhouette with Glowing Golden Eyes
        self.dq.add_sphere(bpt(0.0, 218.0, 4.0), 23.0, (24, 16, 28), config.CRIMSON, 2)
        self.dq.add_line(bpt(-10.0, 222.0, 18.0), bpt(-4.0, 222.0, 22.0), config.GOLD_BRIGHT, 4.0)
        self.dq.add_line(bpt(10.0, 222.0, 18.0), bpt(4.0, 222.0, 22.0), config.GOLD_BRIGHT, 4.0)
        self.dq.add_line(bpt(-14.0, 222.0, 8.0), bpt(-64.0, 250.0, -10.0), config.WHITE, 7.0)
        self.dq.add_line(bpt(14.0, 222.0, 8.0), bpt(64.0, 250.0, -10.0), config.WHITE, 7.0)
        self.dq.add_line(bpt(-14.0, 212.0, 6.0), bpt(-50.0, 218.0, -14.0), config.CRIMSON, 5.0)
        self.dq.add_line(bpt(14.0, 212.0, 6.0), bpt(50.0, 218.0, -14.0), config.CRIMSON, 5.0)

        r_arm_target = bpt(52.0, 130.0, 45.0)
        if self.boss_state == "WINDUP":
            r_arm_target = bpt(58.0, 195.0, -10.0)
        elif self.boss_state in ("STRIKE", "PARRY_COUNTER"):
            r_arm_target = bpt(12.0, 140.0, 120.0)
        elif self.boss_state == "OVERHEAD_TELEGRAPH":
            r_arm_target = bpt(22.0, 275.0, 30.0)
        elif self.boss_state == "OVERHEAD_SLAM":
            r_arm_target = bpt(10.0, 35.0, 130.0)

        self.dq.add_line(bpt(-40.0, 180.0, 0.0), bpt(-52.0, 125.0, 35.0), config.CRIMSON, 11.0)
        self.dq.add_line(bpt(40.0, 180.0, 0.0), r_arm_target, config.CRIMSON, 12.0)
        self.dq.add_sphere(r_arm_target, 11.0, config.GOLD)

        self._queue_3d_wheel(bpt(0.0, 255.0, -34.0))

        if self.adapter.predicted_move is not None:
            self.dq.add_sphere(bpt(0.0, 150.0, 68.0), 34.0, (90, 65, 15), config.GOLD_BRIGHT, 3)
            label = config.MOVE_NAMES.get(self.adapter.predicted_move, self.adapter.predicted_move)
            self.dq.add_text(bpt(0.0, 200.0, 68.0), f"PARRY: {label}", self.font_xs, config.GOLD_BRIGHT)

    def _queue_3d_wheel(self, center: Vec3) -> None:
        radius = 48.0
        col = config.GOLD_BRIGHT if self.wheel_flash_timer > 0.0 else config.GOLD
        base_rad = math.radians(self.wheel_angle_deg)
        rim_pts: List[Vec3] = []
        for i in range(config.WHEEL_SPOKES):
            ang = base_rad + i * (math.tau / config.WHEEL_SPOKES)
            lx = math.cos(ang) * radius
            ly = math.sin(ang) * radius
            rim_pt = self._local_to_world(center[0], center[1], center[2], self.b_yaw, lx, ly, 0.0)
            tip_pt = self._local_to_world(center[0], center[1], center[2], self.b_yaw, lx * 1.24, ly * 1.24, 0.0)
            rim_pts.append(rim_pt)
            self.dq.add_line(center, tip_pt, col, 4.0)
            self.dq.add_sphere(tip_pt, 5.5, col)

        for i in range(config.WHEEL_SPOKES):
            self.dq.add_line(rim_pts[i], rim_pts[(i + 1) % config.WHEEL_SPOKES], col, 4.5)
        self.dq.add_sphere(center, 11.0, config.BG_COLOR, col, 2)

    def _queue_3d_fx(self) -> None:
        if self.domain_timer > 0.0:
            dcx, dcz = self.domain_center
            r = config.DOMAIN_RADIUS
            self.dq.add_floor_ring((dcx, 3.0, dcz), r, config.VIOLET, 36, 4.0)
            self.dq.add_floor_ring((dcx, 120.0, dcz), r * 0.92, config.CRIMSON_DARK, 32, 2.5)
            self.dq.add_floor_ring((dcx, 240.0, dcz), r * 0.68, config.VIOLET, 24, 2.5)
            for i in range(8):
                ang = i * (math.tau / 8.0) + self.elapsed * 0.35
                p_bot = (dcx + math.cos(ang) * r, 0.0, dcz + math.sin(ang) * r)
                p_top = (dcx + math.cos(ang) * r * 0.68, 240.0, dcz + math.sin(ang) * r * 0.68)
                self.dq.add_line(p_bot, p_top, config.VIOLET, 2.5)

        for sw in self.shockwaves:
            prog = 1.0 - (sw.life / sw.max_life)
            self.dq.add_floor_ring((sw.x, sw.y, sw.z), max(10.0, sw.max_radius * prog), sw.color, 28, 4.5)

        for proj in self.projectiles:
            if proj.is_purple:
                self.dq.add_sphere((proj.x, proj.y, proj.z), proj.radius, config.VIOLET, config.WHITE, 3)
                self.dq.add_sphere((proj.x, proj.y, proj.z), proj.radius * 0.55, config.CRIMSON)
                self.dq.add_floor_ring((proj.x, 4.0, proj.z), proj.radius, config.VIOLET, 18, 2.5)
            else:
                p_l = self._local_to_world(proj.x, proj.y, proj.z, proj.yaw, -42.0, -8.0, -14.0)
                p_c = self._local_to_world(proj.x, proj.y, proj.z, proj.yaw, 0.0, 0.0, 22.0)
                p_r = self._local_to_world(proj.x, proj.y, proj.z, proj.yaw, 42.0, 8.0, -14.0)
                self.dq.add_line(p_l, p_c, proj.color, 9.0)
                self.dq.add_line(p_c, p_r, proj.color, 9.0)
                self.dq.add_sphere(p_c, 9.0, config.WHITE)

        for ai in self.afterimages:
            ratio = max(0.15, ai.life / ai.max_life)
            self.dq.add_sphere((ai.x, ai.y, ai.z), ai.radius * ratio, ai.color)

        for p in self.particles:
            ratio = max(0.15, p.life / p.max_life)
            self.dq.add_sphere((p.x, p.y, p.z), p.radius * ratio, p.color)

        for ft in self.floating_texts:
            self.dq.add_text((ft.x, ft.y, ft.z), ft.text, self.font_md, ft.color)

    def _get_combo_hints(self) -> str:
        tokens = tuple(tok for _, tok in self.combo_buffer)
        if not tokens:
            return "NEXT: L->R->H_R | L->R->U | R->L->H_L"
        matches: List[str] = []
        for seq, info in config.COMBOS.items():
            if len(tokens) == 1 and seq[0] == tokens[0]:
                matches.append(f"{seq[1]}->{seq[2]} ({info['name']})")
            elif len(tokens) == 2 and seq[:2] == tokens:
                matches.append(f"{seq[2]} ({info['name']})")
        return "NEXT: " + (" | ".join(matches[:2]) if matches else "FREEFLOW")

    # ------------------------------------------------------------------
    # 2D Overlay HUD & Telemetry
    # ------------------------------------------------------------------
    def _draw_hud(self, snapshot: PoseSnapshot) -> None:
        self._draw_health_bar(36, 24, 420, 24, self.player_hp, config.PLAYER_MAX_HP, config.CYAN, f"SHADOWBOXER | HITS: {self.total_hits}")
        energy_label = (
            "CURSED ENERGY [B:50 | G:35 | SHIFT:20]"
            if self.has_energy_powers
            else f"PURE HANDS ({self.total_hits}/{config.UNLOCK_ENERGY_HITS} HITS TO UNLOCK POWERS)"
        )
        self._draw_health_bar(36, 52, 340, 14, self.player_energy, config.MAX_ENERGY, config.VIOLET if self.has_energy_powers else config.GRAY, energy_label)

        if self.sandbox_mode != "TARGET RANGE":
            boss_max = self.level_cfg["boss_hp"]
            self._draw_health_bar(
                config.WIDTH - 456, 24, 420, 24, self.boss_hp, boss_max, config.CRIMSON, f"MAHORAGA — {self.level_cfg['name']}"
            )

        mode_str = "KB [TAB]" if self.keyboard_mode else "CAM [TAB]"
        cam_name = self.CAM_PRESETS[self.cam_preset_idx][0]
        ai_str = "ACTIVE" if self.boss_aggressive else "PASSIVE"
        pwr_tag = " | AWAKENED [X]" if self.awakened_mode else " | BASE [X]"
        top_info = f"{self.sandbox_mode} [M]{pwr_tag} | {mode_str} | CAM:{cam_name} [V] | AI:{ai_str} [3]"
        m_surf = self.font_xs.render(top_info, True, config.GREEN if not self.keyboard_mode else config.ORANGE)
        self.screen.blit(m_surf, (config.WIDTH // 2 - m_surf.get_width() // 2, 6))

        if self.adapt_banner_timer > 0.0 and self.adapt_banner_text:
            b_surf = self.font_md.render(self.adapt_banner_text, True, config.GOLD_BRIGHT)
            bx = config.WIDTH // 2 - b_surf.get_width() // 2
            pygame.draw.rect(self.screen, (35, 25, 10), (bx - 16, 72, b_surf.get_width() + 32, 36), border_radius=6)
            pygame.draw.rect(self.screen, config.GOLD, (bx - 16, 72, b_surf.get_width() + 32, 36), 2, border_radius=6)
            self.screen.blit(b_surf, (bx, 79))

        if self.active_combo_timer > 0.0 and self.active_combo_banner:
            c_surf = self.font_lg.render(self.active_combo_banner, True, self.active_combo_color)
            self.screen.blit(c_surf, (config.WIDTH // 2 - c_surf.get_width() // 2, 118))

        # Telemetry Panel (bottom-left)
        panel_w, panel_h = 560, 178
        panel_x, panel_y = 18, config.HEIGHT - panel_h - 14
        panel_surf = pygame.Surface((panel_w, panel_h), pygame.SRCALPHA)
        panel_surf.fill(config.DARK_PANEL)
        self.screen.blit(panel_surf, (panel_x, panel_y))
        pygame.draw.rect(self.screen, config.CYAN_DIM, (panel_x, panel_y, panel_w, panel_h), 1, border_radius=6)

        feed_x, feed_y = panel_x + 10, panel_y + 9
        if snapshot.mini_frame_rgb is not None and snapshot.camera_available:
            surf = pygame.surfarray.make_surface(np.swapaxes(snapshot.mini_frame_rgb, 0, 1))
            self.screen.blit(surf, (feed_x, feed_y))
        else:
            pygame.draw.rect(self.screen, (20, 24, 34), (feed_x, feed_y, 240, 160))
            msg = "KEYBOARD SANDBOX" if self.keyboard_mode else "NO WEBCAM"
            self.screen.blit(self.font_xs.render(msg, True, config.ORANGE), (feed_x + 52, feed_y + 72))
        pygame.draw.rect(self.screen, config.GRAY, (feed_x, feed_y, 240, 160), 1)

        tx, ty = feed_x + 254, panel_y + 10
        combo_str = " -> ".join(tok for _, tok in self.combo_buffer) or "—"
        bias_side, bias_ratio = self.adapter.get_hand_bias()
        pred_label = self.adapter.predicted_move or "NONE"
        pred_pct = int(round(self.adapter.prediction_confidence * 100))
        guard_sec = self.adapter.get_guard_window_seconds()

        lines = [
            (f"LAST MOVE : {self.last_detected_move}", config.WHITE),
            (f"COMBO BUF : {combo_str}", config.CYAN),
            (self._get_combo_hints(), config.GREEN),
            (f"HAND BIAS : {bias_side} ({int(round(bias_ratio * 100))}%)", config.GOLD),
            (f"N-GRAM AI : {pred_label} ({pred_pct}%)", config.GOLD_BRIGHT),
            (f"GUARD WIN : {guard_sec:.1f}s / {config.ANTI_TURTLE_GUARD_LIMIT:.1f}s", config.ORANGE),
        ]
        for text, col in lines:
            self.screen.blit(self.font_xs.render(text, True, col), (tx, ty))
            ty += 20

        res_parts = [f"{t}:{int(round(v * 100))}%" for t, v in self.adapter.move_resistance.items()]
        self.screen.blit(self.font_xs.render("RESIST: " + " ".join(res_parts), True, config.CRIMSON), (tx, ty + 4))

        ctrl1 = "[WASD]Move [SPACE]Jump [C]Crouch [F]100%Block | [J/K/L/H/U]Strikes"
        ctrl2 = "[X]Awaken [B]BlackFlash [G]Cleave [T]Domain [Y]Purple [SHIFT]Dash"
        s1 = self.font_xs.render(ctrl1, True, config.GRAY)
        s2 = self.font_xs.render(ctrl2, True, config.GRAY)
        self.screen.blit(s1, (config.WIDTH - s1.get_width() - 18, config.HEIGHT - 42))
        self.screen.blit(s2, (config.WIDTH - s2.get_width() - 18, config.HEIGHT - 22))

    def _draw_health_bar(
        self,
        x: int,
        y: int,
        w: int,
        h: int,
        hp: float,
        max_hp: float,
        color: Tuple[int, int, int],
        label: str,
    ) -> None:
        ratio = max(0.0, min(1.0, hp / max_hp))
        pygame.draw.rect(self.screen, (25, 28, 38), (x, y, w, h), border_radius=4)
        pygame.draw.rect(self.screen, color, (x, y, int(w * ratio), h), border_radius=4)
        pygame.draw.rect(self.screen, config.WHITE, (x, y, w, h), 2, border_radius=4)
        lbl = self.font_xs.render(f"{label}  {int(math.ceil(hp))}/{int(max_hp)}", True, config.WHITE)
        self.screen.blit(lbl, (x + 8, max(y + 1, y + (h - 14) // 2)))

    def _draw_match_over_overlay(self) -> None:
        overlay = pygame.Surface((config.WIDTH, config.HEIGHT), pygame.SRCALPHA)
        overlay.fill((8, 10, 16, 185))
        self.screen.blit(overlay, (0, 0))

        is_win = self.match_over == "VICTORY"
        title = "MAHORAGA DEFEATED" if is_win else "YOU WERE ADAPTED"
        col = config.GOLD_BRIGHT if is_win else config.CRIMSON
        t_surf = self.font_xl.render(title, True, col)
        sub_surf = self.font_md.render("Press [R] to Rematch or [ESC] to Quit", True, config.WHITE)
        self.screen.blit(t_surf, (config.WIDTH // 2 - t_surf.get_width() // 2, config.HEIGHT // 2 - 50))
        self.screen.blit(sub_surf, (config.WIDTH // 2 - sub_surf.get_width() // 2, config.HEIGHT // 2 + 25))


if __name__ == "__main__":
    MahoragaArena3DGame().run()
