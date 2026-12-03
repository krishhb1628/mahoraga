"""Pure-Pygame 3D perspective camera and depth-sorted vector renderer."""

from __future__ import annotations

import math
from typing import Callable, List, Optional, Sequence, Tuple

import pygame

import config

Vec3 = Tuple[float, float, float]
Color = Tuple[int, int, int]


class Camera3D:
    """Orbiting 3D perspective camera (Y-up world space)."""

    def __init__(self) -> None:
        self.target: Vec3 = (0.0, 95.0, 0.0)
        self.yaw: float = 0.42
        self.pitch: float = 0.30
        self.distance: float = 640.0
        self.shake_x: float = 0.0
        self.shake_y: float = 0.0

        self._cam_pos: Vec3 = (0.0, 200.0, -600.0)
        self._right: Vec3 = (1.0, 0.0, 0.0)
        self._up: Vec3 = (0.0, 1.0, 0.0)
        self._forward: Vec3 = (0.0, 0.0, 1.0)
        self.update_basis()

    def update_basis(self) -> None:
        """Recompute camera position and orthonormal basis from yaw/pitch/distance."""
        self.pitch = max(0.08, min(1.25, self.pitch))
        self.distance = max(config.CAMERA_ZOOM_MIN, min(config.CAMERA_ZOOM_MAX, self.distance))

        cp = math.cos(self.pitch)
        sp = math.sin(self.pitch)
        cy = math.cos(self.yaw)
        sy = math.sin(self.yaw)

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

        tx, ty, tz = self.target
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

        scale = config.FOV_3D / cz
        sx = int(config.WIDTH * 0.5 + cx * scale + self.shake_x)
        sy = int(config.HEIGHT * 0.5 - cy * scale + self.shake_y)
        return (sx, sy, scale, cz)


class DrawQueue3D:
    """Collects 3D primitives and draws them back-to-front (painter's algorithm)."""

    def __init__(self, camera: Camera3D) -> None:
        self.camera = camera
        self._items: List[Tuple[float, Callable[[pygame.Surface], None]]] = []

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

    def flush(self, surface: pygame.Surface) -> None:
        """Render all queued 3D primitives sorted far-to-near."""
        self._items.sort(key=lambda item: item[0], reverse=True)
        for _, draw_fn in self._items:
            draw_fn(surface)
        self._items.clear()
