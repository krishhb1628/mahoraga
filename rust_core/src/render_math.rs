pub const MAX_PARTICLES: usize = 2400;
// Output stride per projected particle:
// [sx, sy, scale, cz, tail_sx, tail_sy, tail_ok, ratio, kind, radius, r, g, b, spin]
pub const PARTICLE_OUT_STRIDE: usize = 14;

#[derive(Clone, Copy)]
pub struct Particle {
    pub x: f32,
    pub y: f32,
    pub z: f32,
    pub vx: f32,
    pub vy: f32,
    pub vz: f32,
    pub r: f32,
    pub g: f32,
    pub b: f32,
    pub radius: f32,
    pub life: f32,
    pub max_life: f32,
    pub kind: u8, // 0=spark, 1=flame, 2=dust, 3=shard, 4=debris, 5=streak
    pub spin: f32,
}

#[derive(Clone, Copy)]
pub struct CameraBasis {
    pub cam_pos: [f32; 3],
    pub right: [f32; 3],
    pub up: [f32; 3],
    pub forward: [f32; 3],
    pub fov_scale: f32,
    pub half_w: f32,
    pub half_h: f32,
    pub shake_x: f32,
    pub shake_y: f32,
    pub near_plane: f32,
}

impl Default for CameraBasis {
    fn default() -> Self {
        Self {
            cam_pos: [0.0, 200.0, -600.0],
            right: [1.0, 0.0, 0.0],
            up: [0.0, 1.0, 0.0],
            forward: [0.0, 0.0, 1.0],
            fov_scale: 780.0,
            half_w: 640.0,
            half_h: 360.0,
            shake_x: 0.0,
            shake_y: 0.0,
            near_plane: 20.0,
        }
    }
}

impl CameraBasis {
    #[inline]
    pub fn project(&self, x: f32, y: f32, z: f32) -> Option<[f32; 4]> {
        let dx = x - self.cam_pos[0];
        let dy = y - self.cam_pos[1];
        let dz = z - self.cam_pos[2];
        let cz = dx * self.forward[0] + dy * self.forward[1] + dz * self.forward[2];
        if cz <= self.near_plane {
            return None;
        }
        let cx = dx * self.right[0] + dy * self.right[1] + dz * self.right[2];
        let cy = dx * self.up[0] + dy * self.up[1] + dz * self.up[2];
        let scale = self.fov_scale / cz;
        let sx = self.half_w + cx * scale + self.shake_x;
        let sy = self.half_h - cy * scale + self.shake_y;
        Some([sx, sy, scale, cz])
    }
}

pub struct ParticlePool {
    pub particles: Vec<Particle>,
}

impl Default for ParticlePool {
    fn default() -> Self {
        Self::new()
    }
}

impl ParticlePool {
    pub fn new() -> Self {
        Self {
            particles: Vec::with_capacity(512),
        }
    }

    pub fn emit(&mut self, p: Particle) {
        if self.particles.len() >= MAX_PARTICLES {
            self.particles.swap_remove(0);
        }
        self.particles.push(p);
    }

    pub fn update(&mut self, dt: f32) {
        let drag = (-2.6 * dt).exp();
        let mut i = 0;
        while i < self.particles.len() {
            let p = &mut self.particles[i];
            p.life -= dt;
            if p.life <= 0.0 {
                self.particles.swap_remove(i);
                continue;
            }
            p.vx *= drag;
            p.vz *= drag;
            match p.kind {
                1 => p.vy += 190.0 * dt, // flame
                2 => {
                    p.vy -= 48.0 * dt;
                    p.spin += 2.2 * dt;
                    p.vx += p.spin.sin() * 18.0 * dt;
                }
                3 => {
                    p.vy -= 640.0 * dt;
                    p.spin += 9.0 * dt;
                }
                4 => p.vy -= 920.0 * dt, // debris
                _ => p.vy -= 760.0 * dt, // spark / streak
            }
            p.x += p.vx * dt;
            p.y += p.vy * dt;
            p.z += p.vz * dt;
            if p.y < 2.0 {
                p.y = 2.0;
                p.vy *= if p.kind == 4 { -0.42 } else { -0.28 };
                p.vx *= 0.72;
                p.vz *= 0.72;
            }
            i += 1;
        }
    }

    pub fn project_all(&self, cam: &CameraBasis, out: &mut [f32]) -> usize {
        let max_items = out.len() / PARTICLE_OUT_STRIDE;
        let mut count = 0;
        for p in &self.particles {
            if count >= max_items {
                break;
            }
            let Some([sx, sy, raw_scale, cz]) = cam.project(p.x, p.y, p.z) else {
                continue;
            };
            if cz < 180.0 {
                continue;
            }
            let scale = raw_scale.min(1.05);
            let ratio = (p.life / p.max_life.max(1e-4)).max(0.05);
            let (tail_sx, tail_sy, tail_ok) = if p.kind == 5 {
                if let Some([tx, ty, _, _]) =
                    cam.project(p.x - p.vx * 0.028, p.y - p.vy * 0.028, p.z - p.vz * 0.028)
                {
                    (tx, ty, 1.0)
                } else {
                    (0.0, 0.0, 0.0)
                }
            } else {
                (0.0, 0.0, 0.0)
            };
            let base = count * PARTICLE_OUT_STRIDE;
            out[base] = sx;
            out[base + 1] = sy;
            out[base + 2] = scale;
            out[base + 3] = cz;
            out[base + 4] = tail_sx;
            out[base + 5] = tail_sy;
            out[base + 6] = tail_ok;
            out[base + 7] = ratio;
            out[base + 8] = p.kind as f32;
            out[base + 9] = p.radius;
            out[base + 10] = p.r;
            out[base + 11] = p.g;
            out[base + 12] = p.b;
            out[base + 13] = p.spin;
            count += 1;
        }
        count
    }
}
