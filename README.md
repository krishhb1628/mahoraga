# MAHORAGA: 3D Adaptive Shadowboxing Sandbox

A real-time **3D webcam shadowboxing sandbox game** built with **Python**, **Pygame**, **OpenCV**, **MediaPipe Pose**, and **NumPy** — featuring a pure-Pygame 3D Cursed Shrine Dojo, 1:1 3D cyber-skeleton mirroring, smooth combo chaining, Special Moves, interactive 3D heavy bags, and an adaptive AI boss inspired by Mahoraga.

---

## Features

- **3D Cursed Shrine Dojo Environment (`renderer_3d.py`):**
  - Full `(X, Y, Z)` 3D world with depth-sorted painter's-algorithm rendering, glowing 3D ring ropes, corner pillars, 4 cardinal Torii-style cyber gates, floating monoliths, drifting 3D embers, and expanding floor shockwaves.
  - **4 Sandbox Modes (`M`):**
    1. **BOSS FIGHT:** Full Mahoraga Adaptive AI battle.
    2. **TRAINING SANDBOX:** Endless sparring with HP regeneration and live adaptation testing.
    3. **TARGET RANGE:** Free-roam 3D gym with spring-physics 3D Heavy Bags.
    4. **OVERDRIVE POWER:** Starts in **Awakened Power Form** with rapid Cursed Energy regen, boosted speed/damage, and free Domain/Purple powers!
- **Awakened Power Form (`X`) & Ultimate Powers:**
  - **`X` — Toggle Awakened Power Form:** Violet/Gold cyber-skeleton aura with 3 orbiting 3D power orbs, `1.4x` movement speed, `+35%` strike damage, `28/s` energy regen, and **zero-cost Domain Expansion & Hollow Purple**.
  - **`T` — Domain Expansion: Cursed Void (75 EN / Free in Awakened):** Erects a massive 3D cursed dome for `6.5s` that slows Mahoraga, deals continuous DoT, bypasses parries, and ignores all Mahoraga resistances.
  - **`Y` — Hollow Purple (80 EN / Free in Awakened):** Fires a massive piercing 3D erasure sphere (`85` damage + shockwave explosion).
- **100% High Guard Block:**
  - Holding **High Guard** (`F` in Keyboard Mode, or fists raised near your face / tight peek-a-boo guard in Webcam Mode) **blocks 100% of normal & parry-counter damage** (`0 DMG`) and builds **+18 Cursed Energy**.
  - Only Mahoraga's telegraphed **Anti-Turtle Overhead Slam** (triggered if you hold guard `>2.5s` in a 6s window) is unblockable and must be dodged by crouching (`C` or physically ducking).
- **Special Moves & Cursed Energy (`0–100`):**
  - **`B` — Black Flash (50 Energy):** Massive violet/crimson 3D floor shockwave, 80ms hit-stop, and `48` damage (pierces 50% resistance).
  - **`G` — Cursed Cleave (35 Energy):** Launches a 3D crescent energy projectile across the arena (`32` damage).
  - **`SHIFT` — Shadow Step Dash (20 Energy):** Burst 3D dash with cyan afterimages and brief invulnerability frames.
- **Smooth 2.4-Second Combo Chaining & Live Hints:**
  - `L -> R -> H_R`: **Black Flash Rush** (+24)
  - `L -> R -> U`: **Rising Dragon** (+28)
  - `R -> L -> H_L`: **Shadow Barrage** (+22)
  - `R -> L -> U`: **Sky Splitter** (+26)
  - `L -> L -> R`: **Rapid Blitz** (+18)
  - `R -> R -> L`: **Cross Counter** (+20)
  - `H_L -> H_R -> U`: **Cursed Breaker** (+32)

---

## Installation & Run

```powershell
cd "c:\Users\KRISH BHUPTANI\OneDrive\Desktop\game"
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python main.py
```

---

## Controls

| Action | Webcam Mode | Keyboard Mode (`TAB`) |
| --- | --- | --- |
| **3D Move (Camera-Relative)** | Torso lean left/right | `W` / `A` / `S` / `D` |
| **Jump / Crouch** | Physically duck (`nose.y` drop) | `SPACE` (Jump) / `C` (Crouch) |
| **High Guard (100% Block)** | Fists near nose / tight high guard | Hold `F` |
| **Left Jab / Right Cross** | Snap punch forward | `J` / `K` |
| **Left Hook / Right Hook** | Sweep bent arm across chest | `L` / `H` |
| **Uppercut** | Drive fist upward past chin | `U` |
| **Black Flash / Cleave / Dash** | Double-Punch Thrust / Punch at Range / Hard Lean | `B` / `G` / `SHIFT` |
| **Awaken / Domain / Hollow Purple** | 100% Energy Auto-Awaken / Both Hands High Overhead | `X` / `T` / `Y` |
| **3D Camera Orbit / Zoom** | Mouse Drag / Scroll / `Q` `E` / Arrows | Mouse Drag / Scroll / `Q` `E` / Arrows |
| **Camera Presets / Mode** | `V` (Cam) / `M` (Mode) | `V` (Cam) / `M` (Mode) |
| **Spawn / Clear 3D Bags** | `1` (Spawn) / `4` (Clear) | `1` (Spawn) / `4` (Clear) |
| **Reset AI / Toggle AI** | `2` (Reset Wheel) / `3` (Passive/Active) | `2` / `3` |
| **Calibrate / Rematch / Quit** | `R` / `ESC` | `R` / `ESC` |
