export const WIDTH = 1280;
export const HEIGHT = 720;
export const FPS = 60;

export const BG_COLOR = "#080a12";
export const GRID_COLOR = "#162e44";
export const WHITE = "#f2f4fa";
export const GRAY = "#8c96aa";
export const CYAN = "#00e5ff";
export const CYAN_DIM = "#1e789b";
export const GOLD = "#ffbe30";
export const GOLD_BRIGHT = "#ffe664";
export const CRIMSON = "#ff2a4b";
export const CRIMSON_DARK = "#821428";
export const VIOLET = "#b450ff";
export const ORANGE = "#ff8c28";

export const FOV_3D = 620.0;
export const NEAR_PLANE_3D = 60.0;
export const WORLD_HALF_SIZE = 540.0;
export const GRID_STEP_3D = 90.0;
export const CAMERA_ORBIT_SPEED = 2.0;
export const CAMERA_ZOOM_MIN = 360.0;
export const CAMERA_ZOOM_MAX = 1100.0;
export const PLAYER_MOVE_SPEED_3D = 290.0;
export const GRAVITY_3D = 1200.0;
export const JUMP_VELOCITY_3D = 480.0;
export const STRIKE_REACH_3D = 235.0;

export const PLAYER_MAX_HP = 300.0;
export const MAX_ENERGY = 100.0;
export const ENERGY_PER_HIT = 10.0;
export const DASH_COST = 15.0;
export const DASH_SPEED = 680.0;
export const DASH_DURATION = 0.22;
export const BLACK_FLASH_COST = 40.0;
export const BLACK_FLASH_DAMAGE = 45.0;
export const CLEAVE_COST = 30.0;
export const CLEAVE_DAMAGE = 34.0;
export const DOMAIN_COST = 75.0;
export const DOMAIN_DURATION = 6.5;
export const DOMAIN_RADIUS = 240.0;
export const HOLLOW_PURPLE_COST = 80.0;
export const HOLLOW_PURPLE_DAMAGE = 120.0;
export const AWAKENED_SPEED_MULT = 1.45;
export const AWAKENED_DAMAGE_MULT = 1.35;
export const AWAKENED_ENERGY_REGEN = 18.0;

export const UNLOCK_ENERGY_HITS = 5;
export const UNLOCK_BLACK_FLASH_HITS = 10;
export const UNLOCK_DOMAIN_HITS = 16;
export const UNLOCK_PURPLE_HITS = 22;

export const CALIBRATION_DURATION = 10.0;
export const GESTURE_HOLD_TIME = 0.80;
export const HITSTOP_DURATION = 0.06;
export const SCREEN_SHAKE_DECAY = 52.0;

export const LEVELS = [
  { name: "LVL 1: PURE HANDS", boss_hp: 300.0, max_res: 0.70, res_gain: 0.14, stalk_speed: 145.0, attack_interval: 1.85, damage: 16.0, counter_damage: 18.0, slam_damage: 32.0 },
  { name: "LVL 2: WHEEL AWAKENS", boss_hp: 400.0, max_res: 0.85, res_gain: 0.16, stalk_speed: 165.0, attack_interval: 1.60, damage: 20.0, counter_damage: 22.0, slam_damage: 38.0 },
  { name: "LVL 3: SHIBUYA INCIDENT", boss_hp: 500.0, max_res: 0.95, res_gain: 0.18, stalk_speed: 185.0, attack_interval: 1.35, damage: 24.0, counter_damage: 26.0, slam_damage: 42.0 },
  { name: "LVL 4: MALEFICENT", boss_hp: 620.0, max_res: 1.00, res_gain: 0.20, stalk_speed: 205.0, attack_interval: 1.15, damage: 28.0, counter_damage: 30.0, slam_damage: 46.0 },
  { name: "LVL 5: DIVINE GENERAL", boss_hp: 750.0, max_res: 1.00, res_gain: 0.22, stalk_speed: 225.0, attack_interval: 0.95, damage: 32.0, counter_damage: 35.0, slam_damage: 52.0 },
];

export const LEVEL_THEMES = [
  ["#162e44", "#2382aa"],
  ["#3a2612", "#b97323"],
  ["#40121c", "#c32d46"],
  ["#30184e", "#9146e1"],
  ["#443a1a", "#ebc85f"],
];

export const JAB_VEL_THRESHOLD = 0.82;
export const HOOK_VEL_THRESHOLD = 0.95;
export const UPPER_VEL_THRESHOLD = 0.92;
export const ELBOW_EXTEND_MIN_ANGLE = 136.0;
export const ELBOW_HOOK_MAX_ANGLE = 128.0;
export const CROUCH_DROP_THRESHOLD = 0.085;
export const LEAN_DEADZONE = 0.055;
export const GUARD_NOSE_DIST = 0.22;
export const STRIKE_COOLDOWN = 0.24;

export const MOVE_DAMAGE = { L: 14.0, R: 16.0, H_L: 22.0, H_R: 22.0, U: 24.0 };
export const MOVE_NAMES = { L: "LEFT JAB", R: "RIGHT CROSS", H_L: "LEFT HOOK", H_R: "RIGHT HOOK", U: "UPPERCUT" };

export const COMBO_WINDOW = 2.6;
export const COMBOS = {
  "L,R,H_L": { name: "Void Burst", bonus_damage: 34.0, color: GOLD_BRIGHT },
  "L,R,U": { name: "Rising Dragon", bonus_damage: 38.0, color: CYAN },
  "H_L,H_R,U": { name: "Crimson Typhoon", bonus_damage: 44.0, color: CRIMSON },
};
export const FOUR_HIT_COMBOS = {
  "L,R,H_L,U": { name: "Black Flash", bonus_damage: 65.0, color: VIOLET },
  "L,R,H_R,U": { name: "Divergent Fist", bonus_damage: 58.0, color: CYAN },
};

export const NGRAM_CONFIDENCE_THRESHOLD = 0.48;
export const MAX_RESISTANCE = 1.00;
export const RESISTANCE_GAIN_PER_HIT = 0.18;
export const TECHNIQUE_RESISTANCE_STEP = 0.50;
export const ADAPTATION_MILESTONE_STEP = 0.25;
export const HAND_BIAS_THRESHOLD = 0.62;
export const ANTI_TURTLE_WINDOW = 5.5;
export const ANTI_TURTLE_GUARD_LIMIT = 2.0;
export const OVERHEAD_SLAM_TELEGRAPH = 0.95;

export const WHEEL_STEP_DEG = 45.0;
export const WHEEL_SPIN_HEAL = 15.0;
export const TOTAL_ADAPTATION_SPINS = 8;
export const TOTAL_ADAPTATION_DR = 0.90;
export const DOMAIN_WHEEL_FREEZE = 8.0;
export const BOSS_HEAVY_WINDUP = 0.65;
export const SWORD_REACH_MULT = 1.40;
export const SWORD_CHIP_RATIO = 0.50;

export const STAMINA_MAX = 100.0;
export const STAMINA_PUNCH_COST = 8.0;
export const STAMINA_DASH_COST = 18.0;
export const STAMINA_REGEN = 28.0;
