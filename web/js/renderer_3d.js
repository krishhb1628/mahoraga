import * as config from "./config.js";
import { rustCore } from "./wasm_bridge.js";

const PARTICLE_KIND_TO_ID = { spark: 0, flame: 1, dust: 2, shard: 3, debris: 4, streak: 5 };
const ID_TO_PARTICLE_KIND = ["spark", "flame", "dust", "shard", "debris", "streak"];

function mulberry32(seed) {
  let a = seed | 0;
  return function () {
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

export function rgba(col, alpha01) {
  if (Array.isArray(col)) {
    return `rgba(${col[0]}, ${col[1]}, ${col[2]}, ${alpha01.toFixed(3)})`;
  }
  if (typeof col === "string" && col.startsWith("#")) {
    const h = col.slice(1);
    const r = parseInt(h.slice(0, 2), 16);
    const g = parseInt(h.slice(2, 4), 16);
    const b = parseInt(h.slice(4, 6), 16);
    return `rgba(${r}, ${g}, ${b}, ${alpha01.toFixed(3)})`;
  }
  return col;
}

export class CinematicCamera {
  constructor() {
    this.target = [0, 95, 0];
    this.yaw = 0.0;
    this.pitch = 0.30;
    this.distance = 640.0;
    this.fovMult = 1.0;
    this.targetOffset = [0, 0, 0];
    this.shakeX = 0.0;
    this.shakeY = 0.0;

    this._yawOffset = 0.0;
    this._pitchOffset = 0.0;
    this._desiredYawOffset = 0.0;
    this._desiredPitchOffset = 0.0;
    this._desiredZoom = 1.0;
    this._desiredTargetOffset = [0, 0, 0];
    this._cineTimer = 0.0;

    this._camPos = [0, 200, -600];
    this._right = [1, 0, 0];
    this._up = [0, 1, 0];
    this._forward = [0, 0, 1];
    this.updateBasis();
  }

  triggerImpactSwing(side = 1) {
    this._desiredYawOffset = ((12.0 * Math.PI) / 180.0) * (side >= 0 ? 1 : -1);
    this._desiredPitchOffset = -0.03;
    this._desiredZoom = 1.22;
    this._desiredTargetOffset = [0, 14, 0];
    this._cineTimer = 0.35;
  }

  triggerWheelTilt() {
    this._desiredYawOffset = (-6.0 * Math.PI) / 180.0;
    this._desiredPitchOffset = -0.10;
    this._desiredZoom = 1.15;
    this._desiredTargetOffset = [0, 65, 0];
    this._cineTimer = 0.50;
  }

  setHandsignCharge(progress, active) {
    if (active) {
      const p = Math.max(0, Math.min(1, progress));
      this._desiredYawOffset = ((-16.0 + 32.0 * p) * Math.PI) / 180.0;
      this._desiredPitchOffset = -0.04;
      this._desiredZoom = 1.24;
      this._desiredTargetOffset = [0, 12, 0];
      this._cineTimer = 0.12;
    }
  }

  updateCinematics(dt) {
    if (this._cineTimer > 0.0) {
      this._cineTimer = Math.max(0.0, this._cineTimer - dt);
      if (this._cineTimer <= 0.0) {
        this._desiredYawOffset = 0.0;
        this._desiredPitchOffset = 0.0;
        this._desiredZoom = 1.0;
        this._desiredTargetOffset = [0, 0, 0];
      }
    }
    const k = 1.0 - Math.exp(-10.0 * dt);
    this._yawOffset += (this._desiredYawOffset - this._yawOffset) * k;
    this._pitchOffset += (this._desiredPitchOffset - this._pitchOffset) * k;
    this.fovMult += (this._desiredZoom - this.fovMult) * k;
    this.targetOffset[0] += (this._desiredTargetOffset[0] - this.targetOffset[0]) * k;
    this.targetOffset[1] += (this._desiredTargetOffset[1] - this.targetOffset[1]) * k;
    this.targetOffset[2] += (this._desiredTargetOffset[2] - this.targetOffset[2]) * k;
  }

  updateBasis() {
    const effPitch = Math.max(0.05, Math.min(1.25, this.pitch + this._pitchOffset));
    const effYaw = this.yaw + this._yawOffset;
    this.distance = Math.max(config.CAMERA_ZOOM_MIN, Math.min(config.CAMERA_ZOOM_MAX, this.distance));

    const cp = Math.cos(effPitch);
    const sp = Math.sin(effPitch);
    const cy = Math.cos(effYaw);
    const sy = Math.sin(effYaw);

    const fx = sy * cp;
    const fy = -sp;
    const fz = cy * cp;
    this._forward = [fx, fy, fz];

    const rx = fz;
    const rz = -fx;
    const rLen = Math.hypot(rx, rz) || 1.0;
    this._right = [rx / rLen, 0.0, rz / rLen];

    const ux = this._forward[1] * this._right[2] - this._forward[2] * this._right[1];
    const uy = this._forward[2] * this._right[0] - this._forward[0] * this._right[2];
    const uz = this._forward[0] * this._right[1] - this._forward[1] * this._right[0];
    this._up = [ux, uy, uz];

    const tx = this.target[0] + this.targetOffset[0];
    const ty = this.target[1] + this.targetOffset[1];
    const tz = this.target[2] + this.targetOffset[2];
    this._camPos = [tx - fx * this.distance, ty - fy * this.distance, tz - fz * this.distance];
  }

  project(pt) {
    const dx = pt[0] - this._camPos[0];
    const dy = pt[1] - this._camPos[1];
    const dz = pt[2] - this._camPos[2];
    const cz = dx * this._forward[0] + dy * this._forward[1] + dz * this._forward[2];
    if (cz <= config.NEAR_PLANE_3D) return null;
    const cx = dx * this._right[0] + dy * this._right[1] + dz * this._right[2];
    const cy = dx * this._up[0] + dy * this._up[1] + dz * this._up[2];
    const scale = (config.FOV_3D * this.fovMult) / cz;
    const sx = config.WIDTH * 0.5 + cx * scale + this.shakeX;
    const sy = config.HEIGHT * 0.5 - cy * scale + this.shakeY;
    return [sx, sy, scale, cz];
  }
}

export class DrawQueue3D {
  constructor(camera) {
    this.camera = camera;
    this._items = [];

    this._alphaCanvas = document.createElement("canvas");
    this._alphaCanvas.width = config.WIDTH;
    this._alphaCanvas.height = config.HEIGHT;
    this._alphaCtx = this._alphaCanvas.getContext("2d");

    this._glowCanvas = document.createElement("canvas");
    this._glowCanvas.width = config.WIDTH;
    this._glowCanvas.height = config.HEIGHT;
    this._glowCtx = this._glowCanvas.getContext("2d");
  }

  clear() {
    this._items.length = 0;
  }

  addLine(p1, p2, color, worldWidth = 4.0, minPx = 1) {
    const a = this.camera.project(p1);
    const b = this.camera.project(p2);
    if (!a || !b) return;
    const avgZ = 0.5 * (a[3] + b[3]);
    const pxW = Math.max(minPx, worldWidth * 0.5 * (a[2] + b[2]));
    const css = rgba(color, 1);
    this._items.push([avgZ, (ctx) => {
      ctx.strokeStyle = css;
      ctx.lineWidth = pxW;
      ctx.beginPath();
      ctx.moveTo(a[0], a[1]);
      ctx.lineTo(b[0], b[1]);
      ctx.stroke();
    }]);
  }

  addAlphaLine(p1, p2, color, worldWidth = 4.0, alpha = 135, minPx = 1) {
    const a = this.camera.project(p1);
    const b = this.camera.project(p2);
    if (!a || !b) return;
    const avgZ = 0.5 * (a[3] + b[3]);
    const pxW = Math.max(minPx, worldWidth * 0.5 * (a[2] + b[2]));
    const css = rgba(color, Math.max(0, Math.min(255, alpha)) / 255);
    const actx = this._alphaCtx;
    this._items.push([avgZ, () => {
      actx.strokeStyle = css;
      actx.lineWidth = pxW;
      actx.beginPath();
      actx.moveTo(a[0], a[1]);
      actx.lineTo(b[0], b[1]);
      actx.stroke();
    }]);
  }

  addGlowLine(p1, p2, color, worldWidth = 12.0, alpha = 90) {
    const a = this.camera.project(p1);
    const b = this.camera.project(p2);
    if (!a || !b) return;
    const avgZ = 0.5 * (a[3] + b[3]);
    const pxW = Math.max(3, worldWidth * 0.5 * (a[2] + b[2]));
    const css = rgba(color, Math.max(0, Math.min(255, alpha)) / 255);
    const gctx = this._glowCtx;
    this._items.push([avgZ - 1.0, (ctx) => {
      gctx.strokeStyle = css;
      gctx.lineWidth = pxW;
      gctx.beginPath();
      gctx.moveTo(a[0], a[1]);
      gctx.lineTo(b[0], b[1]);
      gctx.stroke();
      ctx.strokeStyle = "#ffffff";
      ctx.lineWidth = Math.max(1, pxW * 0.25);
      ctx.beginPath();
      ctx.moveTo(a[0], a[1]);
      ctx.lineTo(b[0], b[1]);
      ctx.stroke();
    }]);
  }

  addPolygon(pts, fillColor, outlineColor = null, outlinePx = 2) {
    const proj = [];
    let zSum = 0;
    for (const pt of pts) {
      const p = this.camera.project(pt);
      if (!p) return;
      proj.push([p[0], p[1]]);
      zSum += p[3];
    }
    if (proj.length < 3) return;
    const avgZ = zSum / proj.length;
    const fillCss = fillColor ? rgba(fillColor, 1) : null;
    const outCss = outlineColor ? rgba(outlineColor, 1) : null;
    this._items.push([avgZ, (ctx) => {
      ctx.beginPath();
      ctx.moveTo(proj[0][0], proj[0][1]);
      for (let i = 1; i < proj.length; i++) ctx.lineTo(proj[i][0], proj[i][1]);
      ctx.closePath();
      if (fillCss) { ctx.fillStyle = fillCss; ctx.fill(); }
      if (outCss) { ctx.strokeStyle = outCss; ctx.lineWidth = outlinePx; ctx.stroke(); }
    }]);
  }

  addSphere(center, worldRadius, fillColor, outlineColor = null, outlinePx = 2) {
    const p = this.camera.project(center);
    if (!p) return;
    const r = Math.max(2, worldRadius * p[2]);
    const fillCss = rgba(fillColor, 1);
    const outCss = outlineColor ? rgba(outlineColor, 1) : null;
    this._items.push([p[3], (ctx) => {
      ctx.beginPath();
      ctx.arc(p[0], p[1], r, 0, Math.PI * 2);
      ctx.fillStyle = fillCss;
      ctx.fill();
      if (outCss) { ctx.strokeStyle = outCss; ctx.lineWidth = outlinePx; ctx.stroke(); }
    }]);
  }

  addAlphaSphere(center, worldRadius, color, alpha = 120, outlineAlpha = 0) {
    const p = this.camera.project(center);
    if (!p) return;
    const r = Math.max(2, worldRadius * p[2]);
    const a = Math.max(0, Math.min(255, alpha)) / 255;
    const css = rgba(color, a);
    const softCss = rgba(color, Math.max(0.03, a / 3));
    const actx = this._alphaCtx;
    this._items.push([p[3], () => {
      if (r >= 4) {
        actx.fillStyle = softCss;
        actx.beginPath();
        actx.arc(p[0], p[1], r * 1.45, 0, Math.PI * 2);
        actx.fill();
      }
      actx.fillStyle = css;
      actx.beginPath();
      actx.arc(p[0], p[1], r, 0, Math.PI * 2);
      actx.fill();
      if (outlineAlpha > 0 && r >= 3) {
        actx.strokeStyle = `rgba(255, 248, 210, ${Math.min(1, outlineAlpha / 255)})`;
        actx.lineWidth = 1;
        actx.stroke();
      }
    }]);
  }

  addGlowSphere(center, worldRadius, color, alpha = 85) {
    const p = this.camera.project(center);
    if (!p) return;
    const r = Math.max(4, worldRadius * p[2]);
    const a = alpha / 255;
    const gctx = this._glowCtx;
    this._items.push([p[3] - 1.0, () => {
      gctx.fillStyle = rgba(color, Math.max(0.04, a / 3));
      gctx.beginPath();
      gctx.arc(p[0], p[1], r * 2, 0, Math.PI * 2);
      gctx.fill();

      gctx.fillStyle = rgba(color, a);
      gctx.beginPath();
      gctx.arc(p[0], p[1], r, 0, Math.PI * 2);
      gctx.fill();

      gctx.fillStyle = `rgba(255, 255, 255, ${Math.min(0.86, a + 0.15)})`;
      gctx.beginPath();
      gctx.arc(p[0], p[1], Math.max(2, r * 0.5), 0, Math.PI * 2);
      gctx.fill();
    }]);
  }

  addTaperedCapsule(p1, p2, r1World, r2World, fillColor, outlineColor = null, outlinePx = 2) {
    const a = this.camera.project(p1);
    const b = this.camera.project(p2);
    if (!a || !b) return;
    const dx = b[0] - a[0];
    const dy = b[1] - a[1];
    const dist = Math.hypot(dx, dy);
    if (dist < 1.0) return;
    const nx = -dy / dist;
    const ny = dx / dist;
    const w1 = Math.max(2.0, r1World * a[2]);
    const w2 = Math.max(2.0, r2World * b[2]);
    const poly = [
      [a[0] + nx * w1, a[1] + ny * w1],
      [b[0] + nx * w2, b[1] + ny * w2],
      [b[0] - nx * w2, b[1] - ny * w2],
      [a[0] - nx * w1, a[1] - ny * w1],
    ];
    const avgZ = 0.5 * (a[3] + b[3]);
    const fillCss = rgba(fillColor, 1);
    const outCss = outlineColor ? rgba(outlineColor, 1) : null;
    this._items.push([avgZ, (ctx) => {
      ctx.beginPath();
      ctx.moveTo(poly[0][0], poly[0][1]);
      for (let i = 1; i < 4; i++) ctx.lineTo(poly[i][0], poly[i][1]);
      ctx.closePath();
      ctx.fillStyle = fillCss;
      ctx.fill();
      if (outCss) { ctx.strokeStyle = outCss; ctx.lineWidth = outlinePx; ctx.stroke(); }
    }]);
  }

  addBox(center, sizeXYZ, fillColor, outlineColor) {
    const [cx, cy, cz] = center;
    const [hx, hy, hz] = [sizeXYZ[0] * 0.5, sizeXYZ[1] * 0.5, sizeXYZ[2] * 0.5];
    const corners = [
      [cx - hx, cy - hy, cz - hz], [cx + hx, cy - hy, cz - hz],
      [cx + hx, cy + hy, cz - hz], [cx - hx, cy + hy, cz - hz],
      [cx - hx, cy - hy, cz + hz], [cx + hx, cy - hy, cz + hz],
      [cx + hx, cy + hy, cz + hz], [cx - hx, cy + hy, cz + hz],
    ];
    const faces = [[0, 1, 2, 3], [4, 5, 6, 7], [0, 1, 5, 4], [2, 3, 7, 6], [0, 3, 7, 4], [1, 2, 6, 5]];
    for (const f of faces) {
      this.addPolygon(f.map((i) => corners[i]), fillColor, outlineColor, 1.5);
    }
  }

  addFloorRing(center, radius, color, segments = 24, worldWidth = 3.0) {
    for (let i = 0; i < segments; i++) {
      const a1 = (i * Math.PI * 2) / segments;
      const a2 = ((i + 1) * Math.PI * 2) / segments;
      this.addLine(
        [center[0] + Math.cos(a1) * radius, center[1], center[2] + Math.sin(a1) * radius],
        [center[0] + Math.cos(a2) * radius, center[1], center[2] + Math.sin(a2) * radius],
        color,
        worldWidth
      );
    }
  }

  addText(pos, text, font, color) {
    const p = this.camera.project(pos);
    if (!p) return;
    const css = rgba(color, 1);
    this._items.push([p[3] - 6.0, (ctx) => {
      ctx.font = font;
      ctx.textAlign = "center";
      ctx.fillStyle = "#000000";
      ctx.fillText(text, p[0] + 1, p[1] + 1);
      ctx.fillStyle = css;
      ctx.fillText(text, p[0], p[1]);
      ctx.textAlign = "left";
    }]);
  }

  addImpactBeams(center, color, rays = 12, screenRadius = 480.0, intensity = 1.0, seed = 7, coreColor = [255, 255, 255]) {
    const p = this.camera.project(center);
    if (!p) return;
    const [sx, sy, scale, cz] = p;
    const rng = mulberry32(seed);
    const specs = [];
    for (let i = 0; i < rays; i++) {
      specs.push([
        i * ((Math.PI * 2) / rays) + (rng() * 0.2 - 0.1),
        screenRadius * (0.55 + rng() * 0.6) * intensity,
        6 + Math.floor(rng() * 10),
      ]);
    }
    const coreR = Math.max(10, 36 * scale * intensity);
    const gctx = this._glowCtx;
    this._items.push([cz - 4.0, (ctx) => {
      const outerCss = rgba(color, 0.45 * intensity);
      const innerCss = rgba(coreColor, 0.76 * intensity);
      for (const [ang, length, width] of specs) {
        const ex = sx + Math.cos(ang) * length;
        const ey = sy + Math.sin(ang) * length;
        gctx.strokeStyle = outerCss;
        gctx.lineWidth = width;
        gctx.beginPath();
        gctx.moveTo(sx, sy);
        gctx.lineTo(ex, ey);
        gctx.stroke();

        gctx.strokeStyle = innerCss;
        gctx.lineWidth = Math.max(2, width * 0.25);
        gctx.beginPath();
        gctx.moveTo(sx, sy);
        gctx.lineTo(ex, ey);
        gctx.stroke();
      }
      gctx.fillStyle = rgba(color, 0.49 * intensity);
      gctx.beginPath();
      gctx.arc(sx, sy, coreR * 2, 0, Math.PI * 2);
      gctx.fill();

      ctx.fillStyle = rgba(coreColor, 1);
      ctx.beginPath();
      ctx.arc(sx, sy, coreR, 0, Math.PI * 2);
      ctx.fill();
    }]);
  }

  addLightningArcs(center, color, boltCount = 7, screenRadius = 300.0, seed = 1, coreColor = [10, 10, 15]) {
    const p = this.camera.project(center);
    if (!p) return;
    const [sx, sy, , cz] = p;
    const rng = mulberry32(seed);
    const bolts = [];
    const branches = [];
    for (let b = 0; b < boltCount; b++) {
      const ang = b * ((Math.PI * 2) / boltCount) + (rng() * 0.64 - 0.32);
      const pts = [[sx, sy]];
      for (let seg = 1; seg <= 5; seg++) {
        const r = (seg / 5) * screenRadius * (0.75 + rng() * 0.43);
        const jitter = rng() * 0.76 - 0.38;
        const pt = [sx + Math.cos(ang + jitter) * r, sy + Math.sin(ang + jitter) * r];
        pts.push(pt);
        if ((seg === 2 || seg === 3) && rng() < 0.75) {
          const bAng = ang + jitter + (rng() < 0.5 ? -1 : 1) * (0.4 + rng() * 0.5);
          const bLen = screenRadius * (0.18 + rng() * 0.16);
          const mid = [pt[0] + Math.cos(bAng) * bLen * 0.55, pt[1] + Math.sin(bAng) * bLen * 0.55];
          const end = [mid[0] + Math.cos(bAng + (rng() * 0.6 - 0.3)) * bLen * 0.55, mid[1] + Math.sin(bAng + (rng() * 0.6 - 0.3)) * bLen * 0.55];
          branches.push([pt, mid, end]);
        }
      }
      bolts.push(pts);
    }

    const gctx = this._glowCtx;
    const auraGlow = rgba(color, 0.78);
    const auraSolid = rgba(color, 1);
    const coreSolid = rgba(coreColor, 1);

    this._items.push([cz - 5.0, (ctx) => {
      const drawPoly = (c, list, w) => {
        c.lineWidth = w;
        for (const pts of list) {
          c.beginPath();
          c.moveTo(pts[0][0], pts[0][1]);
          for (let i = 1; i < pts.length; i++) c.lineTo(pts[i][0], pts[i][1]);
          c.stroke();
        }
      };
      gctx.strokeStyle = auraGlow;
      drawPoly(gctx, bolts, 12);
      drawPoly(gctx, branches, 7);
      ctx.strokeStyle = auraSolid;
      drawPoly(ctx, bolts, 7);
      drawPoly(ctx, branches, 4);
      ctx.strokeStyle = coreSolid;
      drawPoly(ctx, bolts, 3);
      drawPoly(ctx, branches, 2);
    }]);
  }

  addGeodesicDome(center, radius, color = [50, 230, 255], alpha = 75) {
    const rings = 4;
    const segs = 12;
    const verts = [];
    for (let rIdx = 0; rIdx <= rings; rIdx++) {
      const phi = (rIdx / rings) * (Math.PI * 0.52);
      const y = center[1] + Math.sin(phi) * radius;
      const ringR = Math.cos(phi) * radius;
      const row = [];
      for (let sIdx = 0; sIdx < segs; sIdx++) {
        const theta = sIdx * ((Math.PI * 2) / segs) + (rIdx % 2 ? 0.25 : 0.0);
        const p = this.camera.project([center[0] + Math.cos(theta) * ringR, y, center[2] + Math.sin(theta) * ringR]);
        row.push(p ? [p[0], p[1], p[3]] : null);
      }
      verts.push(row);
    }
    const actx = this._alphaCtx;
    const gctx = this._glowCtx;
    const fillCss = rgba(color, alpha / 255);
    const edgeCss = rgba(color, Math.min(1, (alpha + 55) / 255));
    for (let rIdx = 0; rIdx < rings; rIdx++) {
      for (let sIdx = 0; sIdx < segs; sIdx++) {
        const ns = (sIdx + 1) % segs;
        const p00 = verts[rIdx][sIdx], p01 = verts[rIdx][ns];
        const p10 = verts[rIdx + 1][sIdx], p11 = verts[rIdx + 1][ns];
        if (p00 && p01 && p10 && p11) {
          const zAvg = 0.25 * (p00[2] + p01[2] + p10[2] + p11[2]);
          const quad = [[p00[0], p00[1]], [p01[0], p01[1]], [p11[0], p11[1]], [p10[0], p10[1]]];
          this._items.push([zAvg, () => {
            actx.fillStyle = fillCss;
            actx.beginPath();
            actx.moveTo(quad[0][0], quad[0][1]);
            for (let k = 1; k < 4; k++) actx.lineTo(quad[k][0], quad[k][1]);
            actx.closePath();
            actx.fill();

            gctx.strokeStyle = edgeCss;
            gctx.lineWidth = 1;
            gctx.beginPath();
            gctx.moveTo(quad[0][0], quad[0][1]);
            for (let k = 1; k < 4; k++) gctx.lineTo(quad[k][0], quad[k][1]);
            gctx.closePath();
            gctx.stroke();
          }]);
        }
      }
    }
  }

  addTendrilArc(startPt, endPt, color = [200, 50, 255], seed = 1) {
    const rng = mulberry32(seed);
    const pts2d = [];
    let zSum = 0;
    const steps = 6;
    for (let i = 0; i <= steps; i++) {
      const t = i / steps;
      const jit = Math.sin(t * Math.PI) * 26.0;
      const wx = startPt[0] + (endPt[0] - startPt[0]) * t + (rng() * 2 - 1) * jit;
      const wy = startPt[1] + (endPt[1] - startPt[1]) * t + (rng() * 2 - 1) * jit;
      const wz = startPt[2] + (endPt[2] - startPt[2]) * t + (rng() * 2 - 1) * jit * 0.5;
      const p = this.camera.project([wx, wy, wz]);
      if (p) { pts2d.push([p[0], p[1]]); zSum += p[3]; }
    }
    if (pts2d.length < 2) return;
    const gctx = this._glowCtx;
    const gCss = rgba(color, 0.67);
    this._items.push([zSum / pts2d.length - 2.0, (ctx) => {
      gctx.strokeStyle = gCss;
      gctx.lineWidth = 5;
      gctx.beginPath();
      gctx.moveTo(pts2d[0][0], pts2d[0][1]);
      for (let i = 1; i < pts2d.length; i++) gctx.lineTo(pts2d[i][0], pts2d[i][1]);
      gctx.stroke();

      ctx.strokeStyle = "rgb(245, 225, 255)";
      ctx.lineWidth = 2;
      ctx.beginPath();
      ctx.moveTo(pts2d[0][0], pts2d[0][1]);
      for (let i = 1; i < pts2d.length; i++) ctx.lineTo(pts2d[i][0], pts2d[i][1]);
      ctx.stroke();
    }]);
  }

  addCrescentSlash(center, yaw, radius = 115.0, tiltRad = 0.35, colorCore = [255, 255, 255], colorEdge = [255, 215, 0]) {
    const outerPts = [];
    const innerPts = [];
    let zSum = 0;
    const cy = Math.cos(yaw), sy = Math.sin(yaw);
    const ct = Math.cos(tiltRad), st = Math.sin(tiltRad);
    const steps = 12;
    for (let i = 0; i <= steps; i++) {
      const a = -1.15 + (2.30 * i) / steps;
      const lx = Math.sin(a) * radius;
      const lz = Math.cos(a) * radius * 0.55;
      const ly = Math.sin(a) * radius * st * 0.45;
      const pOut = this.camera.project([center[0] + lx * cy + lz * sy, center[1] + ly * ct, center[2] - lx * sy + lz * cy]);
      const thick = 22.0 * Math.sin((Math.PI * i) / steps) + 2.0;
      const pIn = this.camera.project([center[0] + lx * 0.85 * cy + (lz - thick) * sy, center[1] + ly * ct, center[2] - lx * 0.85 * sy + (lz - thick) * cy]);
      if (pOut && pIn) {
        outerPts.push([pOut[0], pOut[1]]);
        innerPts.push([pIn[0], pIn[1]]);
        zSum += pOut[3];
      }
    }
    if (outerPts.length < 3) return;
    const poly = outerPts.concat(innerPts.reverse());
    const gctx = this._glowCtx;
    const edgeGlow = rgba(colorEdge, 0.57);
    const coreCss = rgba(colorCore, 1);
    const edgeCss = rgba(colorEdge, 1);
    this._items.push([zSum / outerPts.length - 3.0, (ctx) => {
      const path = (c) => {
        c.beginPath();
        c.moveTo(poly[0][0], poly[0][1]);
        for (let i = 1; i < poly.length; i++) c.lineTo(poly[i][0], poly[i][1]);
        c.closePath();
      };
      gctx.fillStyle = edgeGlow;
      path(gctx);
      gctx.fill();
      ctx.fillStyle = coreCss;
      path(ctx);
      ctx.fill();
      ctx.strokeStyle = edgeCss;
      ctx.lineWidth = 2;
      ctx.stroke();
    }]);
  }

  addCrossSlashFlare(center, color, sizePx = 68.0, intensity = 1.0) {
    const p = this.camera.project(center);
    if (!p) return;
    const [sx, sy, scale, cz] = p;
    const arm = Math.max(14, sizePx * intensity * Math.min(1.5, scale));
    const short = Math.max(5, arm * 0.22);
    const gctx = this._glowCtx;
    const css = rgba(color, 0.82 * intensity);
    this._items.push([cz - 4.5, (ctx) => {
      gctx.fillStyle = css;
      gctx.beginPath();
      gctx.moveTo(sx, sy - arm);
      gctx.lineTo(sx + short, sy - short);
      gctx.lineTo(sx + arm, sy);
      gctx.lineTo(sx + short, sy + short);
      gctx.lineTo(sx, sy + arm);
      gctx.lineTo(sx - short, sy + short);
      gctx.lineTo(sx - arm, sy);
      gctx.lineTo(sx - short, sy - short);
      gctx.closePath();
      gctx.fill();
      ctx.strokeStyle = "#ffffff";
      ctx.lineWidth = 2.5;
      ctx.beginPath();
      ctx.moveTo(sx - arm, sy); ctx.lineTo(sx + arm, sy);
      ctx.moveTo(sx, sy - arm); ctx.lineTo(sx, sy + arm);
      ctx.stroke();
    }]);
  }

  addSpeedLines(center, color, count = 24, seed = 1) {
    const p = this.camera.project(center);
    if (!p) return;
    const [sx, sy, , cz] = p;
    const rng = mulberry32(seed);
    const specs = [];
    for (let i = 0; i < count; i++) {
      specs.push([i * ((Math.PI * 2) / count) + (rng() * 0.2 - 0.1), 130 + rng() * 130, 520 + rng() * 300, 2 + Math.floor(rng() * 3)]);
    }
    const gctx = this._glowCtx;
    const css = rgba(color, 0.51);
    this._items.push([cz - 4.0, () => {
      gctx.strokeStyle = css;
      for (const [ang, rIn, rOut, w] of specs) {
        gctx.lineWidth = w;
        gctx.beginPath();
        gctx.moveTo(sx + Math.cos(ang) * rIn, sy + Math.sin(ang) * rIn);
        gctx.lineTo(sx + Math.cos(ang) * rOut, sy + Math.sin(ang) * rOut);
        gctx.stroke();
      }
    }]);
  }

  flush(ctx) {
    this._alphaCtx.clearRect(0, 0, config.WIDTH, config.HEIGHT);
    this._glowCtx.clearRect(0, 0, config.WIDTH, config.HEIGHT);
    this._items.sort((a, b) => b[0] - a[0]);
    for (let i = 0; i < this._items.length; i++) {
      this._items[i][1](ctx);
    }
    ctx.drawImage(this._alphaCanvas, 0, 0);
    ctx.save();
    ctx.globalCompositeOperation = "lighter";
    ctx.drawImage(this._glowCanvas, 0, 0);
    ctx.restore();
    this._items.length = 0;
  }
}

export class ParticleSystem {
  constructor() {
    this.MAX_PARTICLES = 350;
    this.particles = [];
    this._glowCache = new Map();
    const startupColors = [
      [230, 40, 70], [255, 230, 234], [50, 230, 255], [255, 215, 0],
      [200, 50, 255], [15, 80, 255], [0, 240, 255], [230, 255, 255],
      [255, 242, 178], [255, 255, 255],
    ];
    for (const col of startupColors) {
      for (const r of [2, 4, 6, 8]) this._getGlowSprite(col, r);
    }
  }

  _getGlowSprite(color, radius) {
    const rBucket = Math.max(2, Math.min(8, Math.round(radius)));
    const key = `${color}|${rBucket}`;
    const cached = this._glowCache.get(key);
    if (cached) return cached;
    const size = rBucket * 3;
    const c = document.createElement("canvas");
    c.width = size;
    c.height = size;
    const g = c.getContext("2d");
    const mid = size * 0.5;
    g.fillStyle = rgba(color, 0.055);
    g.beginPath(); g.arc(mid, mid, rBucket * 1.5, 0, Math.PI * 2); g.fill();
    g.fillStyle = rgba(color, 0.165);
    g.beginPath(); g.arc(mid, mid, rBucket, 0, Math.PI * 2); g.fill();
    g.fillStyle = "rgba(255,255,255,0.23)";
    g.beginPath(); g.arc(mid, mid, Math.max(1, rBucket * 0.5), 0, Math.PI * 2); g.fill();
    this._glowCache.set(key, c);
    return c;
  }

  emit(p) {
    if (rustCore.ready) {
      const col = Array.isArray(p.color) ? p.color : [255, 255, 255];
      const kindId = PARTICLE_KIND_TO_ID[p.kind] ?? 0;
      rustCore.exports.particles_emit(
        p.x, p.y, p.z,
        p.vx, p.vy, p.vz,
        col[0], col[1], col[2],
        p.radius, p.life, kindId, p.spin || 0.0
      );
      return;
    }
    if (this.particles.length >= this.MAX_PARTICLES) this.particles.shift();
    this.particles.push(p);
  }

  spawnHitImpact(x, y, z, color) {
    for (let i = 0; i < 22; i++) {
      const th = Math.random() * Math.PI * 2;
      const ph = -0.35 + Math.random() * 1.4;
      const spd = 220 + Math.random() * 300;
      const life = 0.16 + Math.random() * 0.14;
      this.emit({ x, y, z, vx: Math.cos(th) * Math.cos(ph) * spd, vy: Math.sin(ph) * spd + 80, vz: Math.sin(th) * Math.cos(ph) * spd, color, radius: 1.2 + Math.random(), life, maxLife: life, kind: "streak", spin: 0 });
    }
    for (let i = 0; i < 8; i++) {
      const th = Math.random() * Math.PI * 2;
      const spd = 90 + Math.random() * 130;
      const life = 0.4 + Math.random() * 0.25;
      this.emit({ x, y, z, vx: Math.cos(th) * spd, vy: 130 + Math.random() * 120, vz: Math.sin(th) * spd, color: [170, 185, 205], radius: 1.1 + Math.random() * 0.8, life, maxLife: life, kind: "debris", spin: 0 });
    }
  }

  spawnBlackFlash(x, y, z) {
    for (let i = 0; i < 30; i++) {
      const th = Math.random() * Math.PI * 2;
      const ph = -0.35 + Math.random() * 1.5;
      const spd = 180 + Math.random() * 340;
      const life = 0.28 + Math.random() * 0.30;
      const col = i % 4 !== 0 ? [230, 40, 70] : [255, 230, 234];
      this.emit({ x, y, z, vx: Math.cos(th) * Math.cos(ph) * spd, vy: Math.sin(ph) * spd + 110, vz: Math.sin(th) * Math.cos(ph) * spd, color: col, radius: 1.4 + Math.random() * 1.1, life, maxLife: life, kind: i % 2 === 0 ? "streak" : "spark", spin: 0 });
    }
    for (let i = 0; i < 10; i++) {
      const th = Math.random() * Math.PI * 2;
      const ph = -0.3 + Math.random() * 1.2;
      const spd = 200 + Math.random() * 260;
      const life = 0.28 + Math.random() * 0.22;
      this.emit({ x, y, z, vx: Math.cos(th) * Math.cos(ph) * spd, vy: Math.sin(ph) * spd + 110, vz: Math.sin(th) * Math.cos(ph) * spd, color: [230, 40, 70], radius: 3.0 + Math.random() * 2.5, life, maxLife: life, kind: "shard", spin: Math.random() * Math.PI * 2 });
    }
  }

  spawnDomainMotes(x, y, z) {
    for (let i = 0; i < 32; i++) {
      const th = Math.random() * Math.PI * 2;
      const r = 45 + Math.random() * 235;
      const life = 1.2 + Math.random() * 0.8;
      const col = i % 2 === 0 ? [255, 215, 0] : [50, 230, 255];
      this.emit({ x: x + Math.cos(th) * r, y: y - 40 + Math.random() * 150, z: z + Math.sin(th) * r, vx: (Math.random() * 2 - 1) * 22, vy: 18 + Math.random() * 37, vz: (Math.random() * 2 - 1) * 22, color: col, radius: 1.2 + Math.random(), life, maxLife: life, kind: "dust", spin: Math.random() * Math.PI * 2 });
    }
  }

  spawnCursedFlame(x, y, z) {
    const cols = [[15, 80, 255], [0, 240, 255], [230, 255, 255]];
    const col = cols[Math.floor(Math.random() * cols.length)];
    const life = 0.16 + Math.random() * 0.12;
    this.emit({ x: x + (Math.random() * 16 - 8), y: y + (Math.random() * 8 - 4), z: z + (Math.random() * 16 - 8), vx: (Math.random() * 2 - 1) * 28, vy: 70 + Math.random() * 75, vz: (Math.random() * 2 - 1) * 28, color: col, radius: 1.2 + Math.random(), life, maxLife: life, kind: "flame", spin: 0 });
  }

  spawnWheelDust(x, y, z) {
    for (let i = 0; i < 20; i++) {
      const th = Math.random() * Math.PI * 2;
      const r = 18 + Math.random() * 44;
      const life = 1.0 + Math.random() * 0.6;
      const col = i % 2 === 0 ? [255, 200, 40] : [255, 238, 150];
      this.emit({ x: x + Math.cos(th) * r, y: y - 14 + Math.random() * 34, z: z + Math.sin(th) * r, vx: Math.cos(th) * (12 + Math.random() * 22), vy: 10 + Math.random() * 24, vz: Math.sin(th) * (12 + Math.random() * 22), color: col, radius: 1.1 + Math.random() * 0.9, life, maxLife: life, kind: "dust", spin: Math.random() * Math.PI * 2 });
    }
  }

  spawnSwordSparks(x, y, z) {
    for (let i = 0; i < 18; i++) {
      const th = Math.random() * Math.PI * 2;
      const ph = -0.2 + Math.random() * 1.1;
      const spd = 220 + Math.random() * 240;
      const life = 0.16 + Math.random() * 0.16;
      const col = i % 2 === 0 ? [255, 255, 255] : [255, 215, 0];
      this.emit({ x, y, z, vx: Math.cos(th) * Math.cos(ph) * spd, vy: Math.sin(ph) * spd + 65, vz: Math.sin(th) * Math.cos(ph) * spd, color: col, radius: 1.2 + Math.random(), life, maxLife: life, kind: "streak", spin: 0 });
    }
  }

  update(dt) {
    if (rustCore.ready) {
      rustCore.exports.particles_update(dt);
      return;
    }
    const alive = [];
    const drag = Math.exp(-2.6 * dt);
    for (const p of this.particles) {
      p.life -= dt;
      if (p.life <= 0) continue;
      p.vx *= drag;
      p.vz *= drag;
      if (p.kind === "flame") p.vy += 190 * dt;
      else if (p.kind === "dust") { p.vy -= 48 * dt; p.spin += 2.2 * dt; p.vx += Math.sin(p.spin) * 18 * dt; }
      else if (p.kind === "shard") { p.vy -= 640 * dt; p.spin += 9.0 * dt; }
      else p.vy -= (p.kind === "debris" ? 920 : 760) * dt;
      p.x += p.vx * dt;
      p.y += p.vy * dt;
      p.z += p.vz * dt;
      if (p.y < 2.0) {
        p.y = 2.0;
        p.vy *= p.kind === "debris" ? -0.42 : -0.28;
        p.vx *= 0.72;
        p.vz *= 0.72;
      }
      alive.push(p);
    }
    this.particles = alive;
  }

  render(ctx, camera) {
    if (rustCore.ready) {
      const count = rustCore.exports.particles_project(
        camera._camPos[0], camera._camPos[1], camera._camPos[2],
        camera._right[0], camera._right[1], camera._right[2],
        camera._up[0], camera._up[1], camera._up[2],
        camera._forward[0], camera._forward[1], camera._forward[2],
        config.FOV_3D * camera.fovMult,
        config.WIDTH * 0.5,
        config.HEIGHT * 0.5,
        camera.shakeX,
        camera.shakeY,
        config.NEAR_PLANE_3D
      );
      if (count === 0) return;
      const buf = rustCore.f32Particles(count);
      ctx.save();
      for (let i = 0; i < count; i++) {
        const base = i * 14;
        const sx = buf[base], sy = buf[base + 1], scale = buf[base + 2];
        const tailSx = buf[base + 4], tailSy = buf[base + 5], tailOk = buf[base + 6] > 0.5;
        const ratio = buf[base + 7];
        const kind = ID_TO_PARTICLE_KIND[Math.round(buf[base + 8])] || "spark";
        const radius = buf[base + 9];
        const col = [Math.round(buf[base + 10]), Math.round(buf[base + 11]), Math.round(buf[base + 12])];
        const spin = buf[base + 13];
        if (kind === "debris") {
          ctx.globalCompositeOperation = "source-over";
          ctx.globalAlpha = 0.85 * ratio;
          ctx.fillStyle = rgba(col, 1);
          ctx.beginPath();
          ctx.arc(sx, sy, Math.max(1, radius * scale * 0.75), 0, Math.PI * 2);
          ctx.fill();
          continue;
        }
        if (kind === "shard") {
          ctx.globalCompositeOperation = "source-over";
          ctx.globalAlpha = 0.9 * ratio;
          const r = Math.max(2, radius * scale * ratio);
          ctx.beginPath();
          for (let k = 0; k < 3; k++) {
            const px = sx + Math.cos(spin + k * 2.094) * r;
            const py = sy + Math.sin(spin + k * 2.094) * r;
            if (k === 0) ctx.moveTo(px, py); else ctx.lineTo(px, py);
          }
          ctx.closePath();
          ctx.fillStyle = "#0a0a0f";
          ctx.fill();
          ctx.strokeStyle = rgba(col, 1);
          ctx.lineWidth = 1;
          ctx.stroke();
          continue;
        }
        if (kind === "streak" && tailOk) {
          ctx.globalCompositeOperation = "lighter";
          ctx.globalAlpha = 0.65 * ratio;
          ctx.strokeStyle = rgba(col, 1);
          ctx.lineWidth = Math.max(1, radius * 0.45 * scale * ratio);
          ctx.beginPath();
          ctx.moveTo(sx, sy);
          ctx.lineTo(tailSx, tailSy);
          ctx.stroke();
        }
        const spr = this._getGlowSprite(col, Math.max(2, radius * scale * ratio * 0.55));
        ctx.globalCompositeOperation = "lighter";
        ctx.globalAlpha = ((kind === "flame" || kind === "dust") ? 0.20 : 0.30) * ratio;
        ctx.drawImage(spr, sx - spr.width * 0.5, sy - spr.height * 0.5);
      }
      ctx.restore();
      return;
    }
    ctx.save();
    for (const p of this.particles) {
      const ratio = Math.max(0.05, p.life / p.maxLife);
      const proj = camera.project([p.x, p.y, p.z]);
      if (!proj) continue;
      const [sx, sy, rawScale, cz] = proj;
      if (cz < 180.0) continue;
      const scale = Math.min(1.05, rawScale);
      if (p.kind === "debris") {
        ctx.globalCompositeOperation = "source-over";
        ctx.globalAlpha = 0.85 * ratio;
        ctx.fillStyle = rgba(p.color, 1);
        ctx.beginPath();
        ctx.arc(sx, sy, Math.max(1, p.radius * scale * 0.75), 0, Math.PI * 2);
        ctx.fill();
        continue;
      }
      if (p.kind === "shard") {
        ctx.globalCompositeOperation = "source-over";
        ctx.globalAlpha = 0.9 * ratio;
        const r = Math.max(2, p.radius * scale * ratio);
        ctx.beginPath();
        for (let k = 0; k < 3; k++) {
          const px = sx + Math.cos(p.spin + k * 2.094) * r;
          const py = sy + Math.sin(p.spin + k * 2.094) * r;
          if (k === 0) ctx.moveTo(px, py); else ctx.lineTo(px, py);
        }
        ctx.closePath();
        ctx.fillStyle = "#0a0a0f";
        ctx.fill();
        ctx.strokeStyle = rgba(p.color, 1);
        ctx.lineWidth = 1;
        ctx.stroke();
        continue;
      }
      if (p.kind === "streak") {
        const tail = camera.project([p.x - p.vx * 0.028, p.y - p.vy * 0.028, p.z - p.vz * 0.028]);
        if (tail) {
          ctx.globalCompositeOperation = "lighter";
          ctx.globalAlpha = 0.65 * ratio;
          ctx.strokeStyle = rgba(p.color, 1);
          ctx.lineWidth = Math.max(1, p.radius * 0.45 * scale * ratio);
          ctx.beginPath();
          ctx.moveTo(sx, sy);
          ctx.lineTo(tail[0], tail[1]);
          ctx.stroke();
        }
      }
      const spr = this._getGlowSprite(p.color, Math.max(2, p.radius * scale * ratio * 0.55));
      ctx.globalCompositeOperation = "lighter";
      ctx.globalAlpha = ((p.kind === "flame" || p.kind === "dust") ? 0.20 : 0.30) * ratio;
      ctx.drawImage(spr, sx - spr.width * 0.5, sy - spr.height * 0.5);
    }
    ctx.restore();
  }
}
