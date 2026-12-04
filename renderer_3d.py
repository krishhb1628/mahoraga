"""Pure-Pygame 3D perspective camera and depth-sorted vector renderer."""

from __future__ import annotations

import math
import random
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Sequence, Tuple

import pygame

import config

Vec3 = Tuple[float, float, float]
Color = Tuple[int, int, int]


class CinematicCamera:
    """Dynamic anime 3D camera with smooth exponential lerp for yaw, pitch, zoom, and target_offset."""

    def __init__(self) -> None:
        self.target: Vec3 = (0.0, 95.0, 0.0)
        self.yaw: float = 0.0
        self.pitch: float = 0.30
        self.distance: float = 640.0
        self.fov_mult: float = 1.0
        self.target_offset: Vec3 = (0.0, 0.0, 0.0)
        self.shake_x: float = 0.0
        self.shake_y: float = 0.0

        # Cinematic target overrides & smooth exponential interpolation state
        self._yaw_offset: float = 0.0
        self._pitch_offset: float = 0.0
        self._desired_yaw_offset: float = 0.0
        self._desired_pitch_offset: float = 0.0
        self._desired_zoom: float = 1.0
        self._desired_target_offset: Vec3 = (0.0, 0.0, 0.0)
        self._cine_timer: float = 0.0

        self._cam_pos: Vec3 = (0.0, 200.0, -600.0)
        self._right: Vec3 = (1.0, 0.0, 0.0)
        self._up: Vec3 = (0.0, 1.0, 0.0)
        self._forward: Vec3 = (0.0, 0.0, 1.0)
        self.update_basis()

    def trigger_impact_swing(self, side: int = 1) -> None:
        """Swing yaw ±12 deg to a heavy side-impact angle and zoom to 1.22x."""
        self._desired_yaw_offset = math.radians(12.0) * (1 if side >= 0 else -1)
        self._desired_pitch_offset = -0.03
        self._desired_zoom = 1.22
        self._desired_target_offset = (0.0, 14.0, 0.0)
        self._cine_timer = 0.35

    def trigger_wheel_tilt(self) -> None:
        """Tilt camera gently upward toward Mahoraga's wheel at 1.15x zoom for 0.5s."""
        self._desired_yaw_offset = math.radians(-6.0)
        self._desired_pitch_offset = -0.10
        self._desired_zoom = 1.15
        self._desired_target_offset = (0.0, 65.0, 0.0)
        self._cine_timer = 0.50

    def set_handsign_charge(self, progress: float, active: bool) -> None:
        """Sweep yaw gently -16 deg to +16 deg at 1.24x zoom while charging an ultimate."""
        if active:
            sweep = math.radians(-16.0 + 32.0 * max(0.0, min(1.0, progress)))
            self._desired_yaw_offset = sweep
            self._desired_pitch_offset = -0.04
            self._desired_zoom = 1.24
            self._desired_target_offset = (0.0, 12.0, 0.0)
            self._cine_timer = 0.12

    def update_cinematics(self, dt: float) -> None:
        """Exponentially interpolate yaw, pitch, zoom, and target_offset."""
        if self._cine_timer > 0.0:
            self._cine_timer = max(0.0, self._cine_timer - dt)
            if self._cine_timer <= 0.0:
                self._desired_yaw_offset = 0.0
                self._desired_pitch_offset = 0.0
                self._desired_zoom = 1.0
                self._desired_target_offset = (0.0, 0.0, 0.0)

        k = 1.0 - math.exp(-10.0 * dt)
        self._yaw_offset += (self._desired_yaw_offset - self._yaw_offset) * k
        self._pitch_offset += (self._desired_pitch_offset - self._pitch_offset) * k
        self.fov_mult += (self._desired_zoom - self.fov_mult) * k
        self.target_offset = (
            self.target_offset[0] + (self._desired_target_offset[0] - self.target_offset[0]) * k,
            self.target_offset[1] + (self._desired_target_offset[1] - self.target_offset[1]) * k,
            self.target_offset[2] + (self._desired_target_offset[2] - self.target_offset[2]) * k,
        )

    def update_basis(self) -> None:
        """Recompute camera position and orthonormal basis from yaw/pitch/distance."""
        eff_pitch = max(0.05, min(1.25, self.pitch + self._pitch_offset))
        eff_yaw = self.yaw + self._yaw_offset
        self.distance = max(config.CAMERA_ZOOM_MIN, min(config.CAMERA_ZOOM_MAX, self.distance))

        cp = math.cos(eff_pitch)
        sp = math.sin(eff_pitch)
        cy = math.cos(eff_yaw)
        sy = math.sin(eff_yaw)

        # Camera sits behind target along (-forward)
        fx = sy * cp
        fy = -sp
        fz = cy * cp
        self._forward = (fx, fy, fz)

        # Right = normalize(cross(world_up, forward))
        rx, ry, rz = fz, 0.0, -fx
        r_len = math.hypot(rx, rz) or 1.0
        self._right = (rx / r_len, 0.0, rz / r_len)

        # Up = cross(forward, right)
        ux = self._forward[1] * self._right[2] - self._forward[2] * self._right[1]
        uy = self._forward[2] * self._right[0] - self._forward[0] * self._right[2]
        uz = self._forward[0] * self._right[1] - self._forward[1] * self._right[0]
        self._up = (ux, uy, uz)

        tx = self.target[0] + self.target_offset[0]
        ty = self.target[1] + self.target_offset[1]
        tz = self.target[2] + self.target_offset[2]
        self._cam_pos = (
            tx - fx * self.distance,
            ty - fy * self.distance,
            tz - fz * self.distance,
        )

    def project(self, pt: Vec3) -> Optional[Tuple[int, int, float, float]]:
        """
        Project a 3D world point to 2D screen space.

        Returns (screen_x, screen_y, pixel_scale, camera_z) or None if behind near plane.
        """
        dx = pt[0] - self._cam_pos[0]
        dy = pt[1] - self._cam_pos[1]
        dz = pt[2] - self._cam_pos[2]

        cz = dx * self._forward[0] + dy * self._forward[1] + dz * self._forward[2]
        if cz <= config.NEAR_PLANE_3D:
            return None

        cx = dx * self._right[0] + dy * self._right[1] + dz * self._right[2]
        cy = dx * self._up[0] + dy * self._up[1] + dz * self._up[2]

        scale = (config.FOV_3D * self.fov_mult) / cz
        sx = int(config.WIDTH * 0.5 + cx * scale + self.shake_x)
        sy = int(config.HEIGHT * 0.5 - cy * scale + self.shake_y)
        return (sx, sy, scale, cz)


class DrawQueue3D:
    """Collects 3D primitives and draws them back-to-front (painter's algorithm)."""

    def __init__(self, camera: Camera3D) -> None:
        self.camera = camera
        self._items: List[Tuple[float, Callable[[pygame.Surface], None]]] = []
        self._alpha_surf = pygame.Surface((config.WIDTH, config.HEIGHT), pygame.SRCALPHA)
        self._glow_surf = pygame.Surface((config.WIDTH, config.HEIGHT), pygame.SRCALPHA)

    def clear(self) -> None:
        self._items.clear()

    def add_line(
        self,
        p1: Vec3,
        p2: Vec3,
        color: Color,
        world_width: float = 4.0,
        min_px: int = 1,
    ) -> None:
        proj1 = self.camera.project(p1)
        proj2 = self.camera.project(p2)
        if proj1 is None or proj2 is None:
            return
        avg_z = 0.5 * (proj1[3] + proj2[3])
        avg_scale = 0.5 * (proj1[2] + proj2[2])
        px_w = max(min_px, int(round(world_width * avg_scale)))
        pt1 = (proj1[0], proj1[1])
        pt2 = (proj2[0], proj2[1])

        def _draw(surf: pygame.Surface) -> None:
            pygame.draw.line(surf, color, pt1, pt2, px_w)

        self._items.append((avg_z, _draw))

    def add_sphere(
        self,
        center: Vec3,
        world_radius: float,
        fill_color: Color,
        outline_color: Optional[Color] = None,
        outline_px: int = 2,
    ) -> None:
        proj = self.camera.project(center)
        if proj is None:
            return
        sx, sy, scale, cz = proj
        r = max(2, int(round(world_radius * scale)))

        def _draw(surf: pygame.Surface) -> None:
            pygame.draw.circle(surf, fill_color, (sx, sy), r)
            if outline_color is not None and r >= 3:
                pygame.draw.circle(surf, outline_color, (sx, sy), r, outline_px)

        self._items.append((cz, _draw))

    def add_polygon(
        self,
        pts: Sequence[Vec3],
        fill_color: Optional[Color],
        outline_color: Optional[Color] = None,
        outline_px: int = 2,
    ) -> None:
        projected: List[Tuple[int, int]] = []
        z_sum = 0.0
        for p in pts:
            pr = self.camera.project(p)
            if pr is None:
                return
            projected.append((pr[0], pr[1]))
            z_sum += pr[3]
        if len(projected) < 3:
            return
        avg_z = z_sum / len(projected)

        def _draw(surf: pygame.Surface) -> None:
            if fill_color is not None:
                pygame.draw.polygon(surf, fill_color, projected)
            if outline_color is not None:
                pygame.draw.polygon(surf, outline_color, projected, outline_px)

        self._items.append((avg_z, _draw))

    def add_box(
        self,
        center: Vec3,
        size_xyz: Vec3,
        fill_color: Color,
        outline_color: Color,
    ) -> None:
        """Add an axis-aligned 3D box (6 quads, depth-sorted individually)."""
        cx, cy, cz = center
        hx, hy, hz = size_xyz[0] * 0.5, size_xyz[1] * 0.5, size_xyz[2] * 0.5

        v = [
            (cx - hx, cy - hy, cz - hz),
            (cx + hx, cy - hy, cz - hz),
            (cx + hx, cy + hy, cz - hz),
            (cx - hx, cy + hy, cz - hz),
            (cx - hx, cy - hy, cz + hz),
            (cx + hx, cy - hy, cz + hz),
            (cx + hx, cy + hy, cz + hz),
            (cx - hx, cy + hy, cz + hz),
        ]
        faces = (
            (0, 1, 2, 3),
            (4, 5, 6, 7),
            (0, 1, 5, 4),
            (2, 3, 7, 6),
            (0, 3, 7, 4),
            (1, 2, 6, 5),
        )
        for i0, i1, i2, i3 in faces:
            self.add_polygon((v[i0], v[i1], v[i2], v[i3]), fill_color, outline_color, 1)

    def add_floor_ring(
        self,
        center: Vec3,
        radius: float,
        color: Color,
        segments: int = 24,
        world_width: float = 3.0,
    ) -> None:
        cx, cy, cz = center
        pts = [
            (
                cx + math.cos(i * math.tau / segments) * radius,
                cy,
                cz + math.sin(i * math.tau / segments) * radius,
            )
            for i in range(segments)
        ]
        for i in range(segments):
            self.add_line(pts[i], pts[(i + 1) % segments], color, world_width)

    def add_text(
        self,
        pos: Vec3,
        text: str,
        font: pygame.font.Font,
        color: Color,
    ) -> None:
        proj = self.camera.project(pos)
        if proj is None:
            return
        sx, sy, _, cz = proj
        rendered = font.render(text, True, color)

        def _draw(surf: pygame.Surface) -> None:
            surf.blit(rendered, (sx - rendered.get_width() // 2, sy - rendered.get_height() // 2))

        self._items.append((cz - 2.0, _draw))

    def add_glow_sphere(
        self,
        center: Vec3,
        world_radius: float,
        color: Color,
        alpha: int = 85,
    ) -> None:
        proj = self.camera.project(center)
        if proj is None:
            return
        sx, sy, scale, cz = proj
        r = max(4, int(round(world_radius * scale)))
        glow_surf = self._glow_surf

        def _draw(_surf: pygame.Surface) -> None:
            pygame.draw.circle(glow_surf, (*color, max(10, alpha // 3)), (sx, sy), r * 2)
            pygame.draw.circle(glow_surf, (*color, alpha), (sx, sy), r)
            pygame.draw.circle(glow_surf, (255, 255, 255, min(220, alpha + 40)), (sx, sy), max(2, r // 2))

        self._items.append((cz - 1.0, _draw))

    def add_glow_line(
        self,
        p1: Vec3,
        p2: Vec3,
        color: Color,
        world_width: float = 12.0,
        alpha: int = 90,
    ) -> None:
        proj1 = self.camera.project(p1)
        proj2 = self.camera.project(p2)
        if proj1 is None or proj2 is None:
            return
        avg_z = 0.5 * (proj1[3] + proj2[3])
        avg_scale = 0.5 * (proj1[2] + proj2[2])
        px_w = max(4, int(round(world_width * avg_scale)))
        pt1 = (proj1[0], proj1[1])
        pt2 = (proj2[0], proj2[1])
        glow_surf = self._glow_surf

        def _draw(surf: pygame.Surface) -> None:
            pygame.draw.line(glow_surf, (*color, alpha), pt1, pt2, px_w)
            pygame.draw.line(surf, (255, 255, 255), pt1, pt2, max(1, px_w // 4))

        self._items.append((avg_z - 1.0, _draw))

    def add_impact_beams(
        self,
        center: Vec3,
        color: Color,
        rays: int = 12,
        screen_radius: float = 480.0,
        intensity: float = 1.0,
        seed: int = 7,
        core_color: Color = (255, 255, 255),
    ) -> None:
        """Draw anime-style radial starburst beams from a 3D impact center."""
        proj = self.camera.project(center)
        if proj is None:
            return
        sx, sy, scale, cz = proj
        glow_surf = self._glow_surf
        rng = random.Random(seed)
        ray_specs = [
            (
                i * (math.tau / rays) + rng.uniform(-0.10, 0.10),
                screen_radius * rng.uniform(0.55, 1.15) * intensity,
                rng.randint(6, 16),
            )
            for i in range(rays)
        ]
        core_r = max(10, int(36 * scale * intensity))

        def _draw(surf: pygame.Surface) -> None:
            a_outer = int(115 * intensity)
            a_inner = int(195 * intensity)
            for ang, length, width in ray_specs:
                ex = int(sx + math.cos(ang) * length)
                ey = int(sy + math.sin(ang) * length)
                pygame.draw.line(glow_surf, (*color, a_outer), (sx, sy), (ex, ey), width)
                pygame.draw.line(glow_surf, (*core_color, a_inner), (sx, sy), (ex, ey), max(2, width // 4))
            pygame.draw.circle(glow_surf, (*color, int(125 * intensity)), (sx, sy), core_r * 2)
            pygame.draw.circle(surf, core_color, (sx, sy), core_r)

        self._items.append((cz - 4.0, _draw))

    def add_tapered_capsule(
        self,
        p1: Vec3,
        p2: Vec3,
        r1_world: float,
        r2_world: float,
        fill_color: Color,
        outline_color: Optional[Color] = None,
        outline_px: int = 2,
    ) -> None:
        """Draw a tapered 3D armor limb capsule polygon between two joints."""
        proj1 = self.camera.project(p1)
        proj2 = self.camera.project(p2)
        if proj1 is None or proj2 is None:
            return
        x1, y1, s1, z1 = proj1
        x2, y2, s2, z2 = proj2
        dx, dy = x2 - x1, y2 - y1
        dist = math.hypot(dx, dy)
        if dist < 1.0:
            return
        nx, ny = -dy / dist, dx / dist
        w1 = max(2.0, r1_world * s1)
        w2 = max(2.0, r2_world * s2)
        poly = [
            (int(x1 + nx * w1), int(y1 + ny * w1)),
            (int(x2 + nx * w2), int(y2 + ny * w2)),
            (int(x2 - nx * w2), int(y2 - ny * w2)),
            (int(x1 - nx * w1), int(y1 - ny * w1)),
        ]
        avg_z = 0.5 * (z1 + z2)

        def _draw(surf: pygame.Surface) -> None:
            pygame.draw.polygon(surf, fill_color, poly)
            if outline_color is not None:
                pygame.draw.polygon(surf, outline_color, poly, outline_px)

        self._items.append((avg_z, _draw))

    def add_lightning_arcs(
        self,
        center: Vec3,
        color: Color,
        bolt_count: int = 7,
        screen_radius: float = 300.0,
        seed: int = 1,
        core_color: Color = (10, 10, 15),
    ) -> None:
        """Draw two-pass jagged branching lightning with outer aura and sharp inner core."""
        proj = self.camera.project(center)
        if proj is None:
            return
        sx, sy, _, cz = proj
        glow_surf = self._glow_surf
        rng = random.Random(seed)
        bolts: List[List[Tuple[int, int]]] = []
        branches: List[List[Tuple[int, int]]] = []
        for b in range(bolt_count):
            ang = b * (math.tau / bolt_count) + rng.uniform(-0.32, 0.32)
            pts = [(sx, sy)]
            for seg in range(1, 6):
                r = (seg / 5.0) * screen_radius * rng.uniform(0.75, 1.18)
                jitter = rng.uniform(-0.38, 0.38)
                pt = (int(sx + math.cos(ang + jitter) * r), int(sy + math.sin(ang + jitter) * r))
                pts.append(pt)
                if seg in (2, 3) and rng.random() < 0.75:
                    b_ang = ang + jitter + rng.choice((-1, 1)) * rng.uniform(0.4, 0.9)
                    b_len = screen_radius * rng.uniform(0.18, 0.34)
                    mid_pt = (int(pt[0] + math.cos(b_ang) * b_len * 0.55), int(pt[1] + math.sin(b_ang) * b_len * 0.55))
                    end_pt = (int(mid_pt[0] + math.cos(b_ang + rng.uniform(-0.3, 0.3)) * b_len * 0.55), int(mid_pt[1] + math.sin(b_ang + rng.uniform(-0.3, 0.3)) * b_len * 0.55))
                    branches.append([pt, mid_pt, end_pt])
            bolts.append(pts)

        aura_col = color

        def _draw(surf: pygame.Surface) -> None:
            for pts in bolts:
                pygame.draw.lines(glow_surf, (*aura_col, 200), False, pts, 12)
                pygame.draw.lines(surf, aura_col, False, pts, 7)
            for bpts in branches:
                pygame.draw.lines(glow_surf, (*aura_col, 175), False, bpts, 7)
                pygame.draw.lines(surf, aura_col, False, bpts, 4)
            for pts in bolts:
                pygame.draw.lines(surf, core_color, False, pts, 3)
            for bpts in branches:
                pygame.draw.lines(surf, core_color, False, bpts, 2)

        self._items.append((cz - 5.0, _draw))

    def add_geodesic_dome(
        self,
        center: Vec3,
        radius: float,
        color: Color = (50, 230, 255),
        alpha: int = 75,
    ) -> None:
        """Draw a translucent faceted geodesic dome expanding around a 3D center."""
        rings = 4
        segs = 12
        verts: List[List[Optional[Tuple[int, int, float]]]] = []
        for r_idx in range(rings + 1):
            phi = (r_idx / rings) * (math.pi * 0.52)
            y = center[1] + math.sin(phi) * radius
            ring_r = math.cos(phi) * radius
            row: List[Optional[Tuple[int, int, float]]] = []
            for s_idx in range(segs):
                theta = s_idx * (math.tau / segs) + (0.25 if r_idx % 2 else 0.0)
                pt = (center[0] + math.cos(theta) * ring_r, y, center[2] + math.sin(theta) * ring_r)
                p = self.camera.project(pt)
                row.append((p[0], p[1], p[3]) if p is not None else None)
            verts.append(row)

        alpha_surf = self._alpha_surf
        glow_surf = self._glow_surf
        for r_idx in range(rings):
            for s_idx in range(segs):
                ns = (s_idx + 1) % segs
                p00 = verts[r_idx][s_idx]
                p01 = verts[r_idx][ns]
                p10 = verts[r_idx + 1][s_idx]
                p11 = verts[r_idx + 1][ns]
                if p00 and p01 and p10 and p11:
                    poly = [(p00[0], p00[1]), (p01[0], p01[1]), (p11[0], p11[1]), (p10[0], p10[1])]
                    z_avg = 0.25 * (p00[2] + p01[2] + p10[2] + p11[2])

                    def _draw(_surf: pygame.Surface, quad=poly) -> None:
                        pygame.draw.polygon(alpha_surf, (*color, alpha), quad)
                        pygame.draw.polygon(glow_surf, (*color, min(255, alpha + 55)), quad, 1)

                    self._items.append((z_avg, _draw))

    def add_tendril_arc(
        self,
        start_pt: Vec3,
        end_pt: Vec3,
        color: Color = (200, 50, 255),
        seed: int = 1,
    ) -> None:
        """Draw a jagged purple energy tendril arcing forward from start_pt toward end_pt."""
        rng = random.Random(seed)
        pts_2d: List[Tuple[int, int]] = []
        depths: List[float] = []
        steps = 6
        for i in range(steps + 1):
            t = i / steps
            jitter = math.sin(t * math.pi) * 26.0
            wx = start_pt[0] + (end_pt[0] - start_pt[0]) * t + rng.uniform(-jitter, jitter)
            wy = start_pt[1] + (end_pt[1] - start_pt[1]) * t + rng.uniform(-jitter, jitter)
            wz = start_pt[2] + (end_pt[2] - start_pt[2]) * t + rng.uniform(-jitter * 0.5, jitter * 0.5)
            p = self.camera.project((wx, wy, wz))
            if p is not None:
                pts_2d.append((p[0], p[1]))
                depths.append(p[3])
        if len(pts_2d) < 2:
            return
        glow_surf = self._glow_surf
        avg_z = sum(depths) / len(depths)

        def _draw(surf: pygame.Surface) -> None:
            pygame.draw.lines(glow_surf, (*color, 170), False, pts_2d, 5)
            pygame.draw.lines(surf, (245, 225, 255), False, pts_2d, 2)

        self._items.append((avg_z - 2.0, _draw))

    def add_crescent_slash(
        self,
        center: Vec3,
        yaw: float,
        radius: float = 115.0,
        tilt_rad: float = 0.35,
        color_core: Color = (255, 255, 255),
        color_edge: Color = (255, 215, 0),
    ) -> None:
        """Draw a sleek pure-white crescent slash with radiant gold edges."""
        outer_pts: List[Tuple[int, int]] = []
        inner_pts: List[Tuple[int, int]] = []
        depths: List[float] = []
        cy, sy = math.cos(yaw), math.sin(yaw)
        ct, st = math.cos(tilt_rad), math.sin(tilt_rad)
        steps = 12
        for i in range(steps + 1):
            a = -1.15 + (2.30 * i / steps)
            lx = math.sin(a) * radius
            lz = math.cos(a) * radius * 0.55
            ly = math.sin(a) * radius * st * 0.45
            wx = center[0] + lx * cy + lz * sy
            wy = center[1] + ly * ct
            wz = center[2] - lx * sy + lz * cy
            p_out = self.camera.project((wx, wy, wz))
            taper = math.sin(math.pi * i / steps)
            thick = 22.0 * taper + 2.0
            ix = center[0] + (lx * 0.85) * cy + (lz - thick) * sy
            iy = center[1] + ly * ct
            iz = center[2] - (lx * 0.85) * sy + (lz - thick) * cy
            p_in = self.camera.project((ix, iy, iz))
            if p_out is not None and p_in is not None:
                outer_pts.append((p_out[0], p_out[1]))
                inner_pts.append((p_in[0], p_in[1]))
                depths.append(p_out[3])

        if len(outer_pts) < 3:
            return
        poly = outer_pts + list(reversed(inner_pts))
        avg_z = sum(depths) / len(depths)
        glow_surf = self._glow_surf

        def _draw(surf: pygame.Surface) -> None:
            pygame.draw.polygon(glow_surf, (*color_edge, 145), poly)
            pygame.draw.polygon(surf, color_core, poly)
            pygame.draw.polygon(surf, color_edge, poly, 2)

        self._items.append((avg_z - 3.0, _draw))

    def add_alpha_sphere(
        self,
        center: Vec3,
        world_radius: float,
        color: Color,
        alpha: int = 120,
        outline_alpha: int = 0,
    ) -> None:
        """Draw a smooth translucent 3D sphere on the alpha layer."""
        proj = self.camera.project(center)
        if proj is None:
            return
        sx, sy, scale, cz = proj
        r = max(2, int(round(world_radius * scale)))
        alpha_surf = self._alpha_surf
        a = max(0, min(255, alpha))

        def _draw(_surf: pygame.Surface) -> None:
            if r >= 4:
                pygame.draw.circle(alpha_surf, (*color, max(8, a // 3)), (sx, sy), int(r * 1.45))
            pygame.draw.circle(alpha_surf, (*color, a), (sx, sy), r)
            if outline_alpha > 0 and r >= 3:
                pygame.draw.circle(alpha_surf, (255, 248, 210, min(255, outline_alpha)), (sx, sy), r, 1)

        self._items.append((cz, _draw))

    def add_alpha_line(
        self,
        p1: Vec3,
        p2: Vec3,
        color: Color,
        world_width: float = 4.0,
        alpha: int = 135,
        min_px: int = 1,
    ) -> None:
        """Draw a translucent 3D line on the alpha layer."""
        proj1 = self.camera.project(p1)
        proj2 = self.camera.project(p2)
        if proj1 is None or proj2 is None:
            return
        avg_z = 0.5 * (proj1[3] + proj2[3])
        avg_scale = 0.5 * (proj1[2] + proj2[2])
        px_w = max(min_px, int(round(world_width * avg_scale)))
        pt1 = (proj1[0], proj1[1])
        pt2 = (proj2[0], proj2[1])
        alpha_surf = self._alpha_surf
        a = max(0, min(255, alpha))

        def _draw(_surf: pygame.Surface) -> None:
            pygame.draw.line(alpha_surf, (*color, a), pt1, pt2, px_w)

        self._items.append((avg_z, _draw))

    def add_speed_lines(
        self,
        center: Vec3,
        color: Color,
        count: int = 24,
        seed: int = 1,
    ) -> None:
        """Draw radial anime speed lines converging on a 3D target."""
        proj = self.camera.project(center)
        if proj is None:
            return
        sx, sy, _, cz = proj
        glow_surf = self._glow_surf
        rng = random.Random(seed)
        specs = [
            (
                i * (math.tau / count) + rng.uniform(-0.1, 0.1),
                rng.uniform(130.0, 260.0),
                rng.uniform(520.0, 820.0),
                rng.randint(2, 5),
            )
            for i in range(count)
        ]

        def _draw(_surf: pygame.Surface) -> None:
            for ang, r_in, r_out, w in specs:
                x1 = int(sx + math.cos(ang) * r_in)
                y1 = int(sy + math.sin(ang) * r_in)
                x2 = int(sx + math.cos(ang) * r_out)
                y2 = int(sy + math.sin(ang) * r_out)
                pygame.draw.line(glow_surf, (*color, 130), (x1, y1), (x2, y2), w)

        self._items.append((cz - 4.0, _draw))

    def add_cross_slash_flare(
        self,
        center: Vec3,
        color: Color,
        size_px: float = 95.0,
        intensity: float = 1.0,
    ) -> None:
        """Draw a sharp golden-white 4-point star cross-slash flare."""
        proj = self.camera.project(center)
        if proj is None:
            return
        sx, sy, scale, cz = proj
        glow_surf = self._glow_surf
        arm = max(18, int(size_px * intensity * min(1.5, scale)))
        short = max(6, int(arm * 0.22))

        def _draw(surf: pygame.Surface) -> None:
            a = int(210 * intensity)
            # 4-point star diamond
            pts = [
                (sx, sy - arm),
                (sx + short, sy - short),
                (sx + arm, sy),
                (sx + short, sy + short),
                (sx, sy + arm),
                (sx - short, sy + short),
                (sx - arm, sy),
                (sx - short, sy - short),
            ]
            pygame.draw.polygon(glow_surf, (*color, a), pts)
            pygame.draw.line(surf, (255, 255, 255), (sx - arm, sy), (sx + arm, sy), 3)
            pygame.draw.line(surf, (255, 255, 255), (sx, sy - arm), (sx, sy + arm), 3)

        self._items.append((cz - 4.5, _draw))

    def flush(self, surface: pygame.Surface) -> None:
        """Render all queued 3D primitives sorted far-to-near with alpha & additive glow."""
        self._alpha_surf.fill((0, 0, 0, 0))
        self._glow_surf.fill((0, 0, 0, 0))
        self._items.sort(key=lambda item: item[0], reverse=True)
        for _, draw_fn in self._items:
            draw_fn(surface)
        surface.blit(self._alpha_surf, (0, 0))
        surface.blit(self._glow_surf, (0, 0), special_flags=pygame.BLEND_RGBA_ADD)
        self._items.clear()


Camera3D = CinematicCamera


@dataclass
class AnimeParticle:
    x: float
    y: float
    z: float
    vx: float
    vy: float
    vz: float
    color: Color
    radius: float
    life: float
    max_life: float
    kind: str = "spark"  # "spark", "streak", "debris", "shard", "flame", "dust"
    spin: float = 0.0


class ParticleSystem:
    """Capped (350) additive anime particle emitter with startup pre-rendered glow sprites."""

    MAX_PARTICLES = 350

    def __init__(self) -> None:
        self.particles: List[AnimeParticle] = []
        self._glow_cache: Dict[Tuple[Color, int], pygame.Surface] = {}
        # Pre-render radial glow sprites at startup for 60 FPS performance
        startup_colors = (
            (230, 40, 70),
            (255, 230, 234),
            (50, 230, 255),
            (255, 215, 0),
            (200, 50, 255),
            (15, 80, 255),
            (0, 240, 255),
            (230, 255, 255),
            (255, 242, 178),
            (255, 255, 255),
        )
        for col in startup_colors:
            for r in (2, 4, 6, 8):
                self._get_glow_sprite(col, r)

    def _get_glow_sprite(self, color: Color, radius: int) -> pygame.Surface:
        r_bucket = max(2, min(8, radius))
        key = (color, r_bucket)
        cached = self._glow_cache.get(key)
        if cached is not None:
            return cached

        size = r_bucket * 3
        surf = pygame.Surface((size, size), pygame.SRCALPHA)
        c = size // 2
        pygame.draw.circle(surf, (*color, 14), (c, c), (r_bucket * 3) // 2)
        pygame.draw.circle(surf, (*color, 42), (c, c), r_bucket)
        pygame.draw.circle(surf, (255, 255, 255, 58), (c, c), max(1, r_bucket // 2))
        self._glow_cache[key] = surf
        return surf

    def emit(self, particle: AnimeParticle) -> None:
        if len(self.particles) >= self.MAX_PARTICLES:
            self.particles.pop(0)
        self.particles.append(particle)

    def spawn_hit_impact(self, x: float, y: float, z: float, color: Color) -> None:
        """Spawn 22 fine translucent streak lines + 8 bouncing floor debris shards."""
        for _ in range(22):
            theta = random.uniform(0.0, math.tau)
            phi = random.uniform(-0.35, 1.05)
            spd = random.uniform(220.0, 520.0)
            life = random.uniform(0.16, 0.30)
            self.emit(
                AnimeParticle(
                    x=x,
                    y=y,
                    z=z,
                    vx=math.cos(theta) * math.cos(phi) * spd,
                    vy=math.sin(phi) * spd + 80.0,
                    vz=math.sin(theta) * math.cos(phi) * spd,
                    color=color,
                    radius=random.uniform(1.2, 2.2),
                    life=life,
                    max_life=life,
                    kind="streak",
                )
            )
        for _ in range(8):
            theta = random.uniform(0.0, math.tau)
            spd = random.uniform(90.0, 220.0)
            life = random.uniform(0.40, 0.65)
            self.emit(
                AnimeParticle(
                    x=x,
                    y=y,
                    z=z,
                    vx=math.cos(theta) * spd,
                    vy=random.uniform(130.0, 250.0),
                    vz=math.sin(theta) * spd,
                    color=(170, 185, 205),
                    radius=random.uniform(1.1, 1.9),
                    life=life,
                    max_life=life,
                    kind="debris",
                )
            )

    def spawn_black_flash(self, x: float, y: float, z: float) -> None:
        """Spawn 30 floating crimson (#E62846) & white-hot (#FFE6EA) embers + triangular shards."""
        for i in range(30):
            theta = random.uniform(0.0, math.tau)
            phi = random.uniform(-0.35, 1.15)
            spd = random.uniform(180.0, 520.0)
            life = random.uniform(0.28, 0.58)
            col = (230, 40, 70) if i % 4 != 0 else (255, 230, 234)
            self.emit(
                AnimeParticle(
                    x=x,
                    y=y,
                    z=z,
                    vx=math.cos(theta) * math.cos(phi) * spd,
                    vy=math.sin(phi) * spd + 110.0,
                    vz=math.sin(theta) * math.cos(phi) * spd,
                    color=col,
                    radius=random.uniform(1.4, 2.5),
                    life=life,
                    max_life=life,
                    kind="streak" if i % 2 == 0 else "spark",
                )
            )
        for _ in range(10):
            theta = random.uniform(0.0, math.tau)
            phi = random.uniform(-0.3, 0.9)
            spd = random.uniform(200.0, 460.0)
            life = random.uniform(0.28, 0.50)
            self.emit(
                AnimeParticle(
                    x=x,
                    y=y,
                    z=z,
                    vx=math.cos(theta) * math.cos(phi) * spd,
                    vy=math.sin(phi) * spd + 110.0,
                    vz=math.sin(theta) * math.cos(phi) * spd,
                    color=(230, 40, 70),
                    radius=random.uniform(3.0, 5.5),
                    life=life,
                    max_life=life,
                    kind="shard",
                    spin=random.uniform(0.0, math.tau),
                )
            )

    def spawn_domain_motes(self, x: float, y: float, z: float) -> None:
        """Spawn floating gold (#FFD700) and cyan (#32E6FF) ambient motes after dome expansion."""
        for i in range(32):
            theta = random.uniform(0.0, math.tau)
            r = random.uniform(45.0, 280.0)
            life = random.uniform(1.2, 2.0)
            col = (255, 215, 0) if i % 2 == 0 else (50, 230, 255)
            self.emit(
                AnimeParticle(
                    x=x + math.cos(theta) * r,
                    y=y + random.uniform(-40.0, 110.0),
                    z=z + math.sin(theta) * r,
                    vx=random.uniform(-22.0, 22.0),
                    vy=random.uniform(18.0, 55.0),
                    vz=random.uniform(-22.0, 22.0),
                    color=col,
                    radius=random.uniform(1.2, 2.2),
                    life=life,
                    max_life=life,
                    kind="dust",
                    spin=random.uniform(0.0, math.tau),
                )
            )

    def spawn_cursed_flame(self, x: float, y: float, z: float) -> None:
        """Spawn subtle upward-licking Yuji/Yuta blue-cyan cursed energy flame wisps."""
        col = random.choice(((15, 80, 255), (0, 240, 255), (230, 255, 255)))
        life = random.uniform(0.16, 0.28)
        self.emit(
            AnimeParticle(
                x=x + random.uniform(-8.0, 8.0),
                y=y + random.uniform(-4.0, 4.0),
                z=z + random.uniform(-8.0, 8.0),
                vx=random.uniform(-28.0, 28.0),
                vy=random.uniform(70.0, 145.0),
                vz=random.uniform(-28.0, 28.0),
                color=col,
                radius=random.uniform(1.2, 2.2),
                life=life,
                max_life=life,
                kind="flame",
            )
        )

    def spawn_wheel_dust(self, x: float, y: float, z: float) -> None:
        """Spawn slow-falling sacred-gold dust motes (#FFC828) on 45-deg wheel spin."""
        for i in range(20):
            theta = random.uniform(0.0, math.tau)
            r = random.uniform(18.0, 62.0)
            life = random.uniform(1.0, 1.6)
            col = (255, 200, 40) if i % 2 == 0 else (255, 238, 150)
            self.emit(
                AnimeParticle(
                    x=x + math.cos(theta) * r,
                    y=y + random.uniform(-14.0, 20.0),
                    z=z + math.sin(theta) * r,
                    vx=math.cos(theta) * random.uniform(12.0, 34.0),
                    vy=random.uniform(10.0, 34.0),
                    vz=math.sin(theta) * random.uniform(12.0, 34.0),
                    color=col,
                    radius=random.uniform(1.1, 2.0),
                    life=life,
                    max_life=life,
                    kind="dust",
                    spin=random.uniform(0.0, math.tau),
                )
            )

    def spawn_sword_sparks(self, x: float, y: float, z: float, color: Color = (255, 215, 0)) -> None:
        """Spawn 18 fine pure-white & radiant-gold positive-energy sparks (zero dark smoke)."""
        for i in range(18):
            theta = random.uniform(0.0, math.tau)
            phi = random.uniform(-0.2, 0.9)
            spd = random.uniform(220.0, 460.0)
            life = random.uniform(0.16, 0.32)
            col = (255, 255, 255) if i % 2 == 0 else (255, 215, 0)
            self.emit(
                AnimeParticle(
                    x=x,
                    y=y,
                    z=z,
                    vx=math.cos(theta) * math.cos(phi) * spd,
                    vy=math.sin(phi) * spd + 65.0,
                    vz=math.sin(theta) * math.cos(phi) * spd,
                    color=col,
                    radius=random.uniform(1.2, 2.2),
                    life=life,
                    max_life=life,
                    kind="streak",
                )
            )

    def update(self, dt: float) -> None:
        alive: List[AnimeParticle] = []
        drag = math.exp(-2.6 * dt)
        for p in self.particles:
            p.life -= dt
            if p.life <= 0.0:
                continue
            p.vx *= drag
            p.vz *= drag
            if p.kind == "flame":
                p.vy += 190.0 * dt  # Upward-licking cursed flame buoyancy
            elif p.kind == "dust":
                p.vy -= 48.0 * dt   # Slow-falling sacred-gold dust motes
                p.spin += 2.2 * dt
                p.vx += math.sin(p.spin) * 18.0 * dt
            elif p.kind == "shard":
                p.vy -= 640.0 * dt
                p.spin += 9.0 * dt
            else:
                p.vy -= (920.0 if p.kind == "debris" else 760.0) * dt
            p.x += p.vx * dt
            p.y += p.vy * dt
            p.z += p.vz * dt
            if p.y < 2.0:
                p.y = 2.0
                p.vy *= -0.42 if p.kind == "debris" else -0.28
                p.vx *= 0.72
                p.vz *= 0.72
            alive.append(p)
        self.particles = alive

    def render(self, surface: pygame.Surface, camera: CinematicCamera) -> None:
        """Render all active particles transparently & smoothly without obscuring characters."""
        for p in self.particles:
            ratio = max(0.05, p.life / p.max_life)
            proj = camera.project((p.x, p.y, p.z))
            if proj is None:
                continue
            sx, sy, raw_scale, cz = proj
            if cz < 180.0:
                continue
            scale = min(1.05, raw_scale)
            if p.kind == "debris":
                r = max(1, int(p.radius * scale * 0.75))
                pygame.draw.circle(surface, p.color, (sx, sy), r)
                continue
            if p.kind == "shard":
                r = max(2, int(p.radius * scale * ratio))
                pts = [
                    (int(sx + math.cos(p.spin + k * 2.094) * r), int(sy + math.sin(p.spin + k * 2.094) * r))
                    for k in range(3)
                ]
                pygame.draw.polygon(surface, (10, 10, 15), pts)
                pygame.draw.polygon(surface, p.color, pts, 1)
                continue
            if p.kind == "streak":
                tail = (p.x - p.vx * 0.028, p.y - p.vy * 0.028, p.z - p.vz * 0.028)
                p_tail = camera.project(tail)
                if p_tail is not None:
                    w = max(1, int(p.radius * 0.45 * scale * ratio))
                    pygame.draw.line(surface, p.color, (sx, sy), (p_tail[0], p_tail[1]), w)
            spr = self._get_glow_sprite(p.color, max(2, int(p.radius * scale * ratio * 0.55)))
            alpha_max = 52 if p.kind in ("flame", "dust") else 78
            spr.set_alpha(int(alpha_max * ratio))
            surface.blit(spr, (sx - spr.get_width() // 2, sy - spr.get_height() // 2), special_flags=pygame.BLEND_ADD)
