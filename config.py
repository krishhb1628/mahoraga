"""Configuration constants for MAHORAGA: Adaptive Shadowboxing Arena."""

# Window & Loop
WIDTH = 1280
HEIGHT = 720
FPS = 60
TITLE = "MAHORAGA: 3D Adaptive Shadowboxing Sandbox"

# Colors (RGB / RGBA)
BG_COLOR = (10, 12, 18)
FLOOR_COLOR = (22, 26, 38)
GRID_COLOR = (34, 42, 62)

CYAN = (0, 240, 255)
CYAN_DIM = (0, 130, 160)
CRIMSON = (235, 45, 75)
CRIMSON_DARK = (120, 18, 36)
GOLD = (255, 205, 55)
GOLD_BRIGHT = (255, 240, 150)
WHITE = (240, 244, 250)
GRAY = (130, 140, 160)
DARK_PANEL = (14, 18, 28, 205)
GREEN = (60, 230, 135)
ORANGE = (255, 140, 45)
VIOLET = (175, 95, 255)

# Arena & Physics
GROUND_Y = 585
ARENA_LEFT = 120
ARENA_RIGHT = 1160
PLAYER_BASE_X = 410.0
BOSS_BASE_X = 870.0
LEAN_MAX_OFFSET = 190.0
LEAN_SPEED = 420.0
HITSTOP_DURATION = 0.06  # 60ms freeze frames on Black Flash / combo finishers
SCREEN_SHAKE_DECAY = 32.0
CALIBRATION_DURATION = 10.0  # 10s interactive dojo calibration intro
GESTURE_HOLD_TIME = 0.80     # 0.8s hold for Hollow Purple / Domain Expansion

# 3D Sandbox World & Camera
WORLD_HALF_SIZE = 720.0
GRID_STEP_3D = 120.0
PLAYER_MOVE_SPEED_3D = 320.0
PLAYER_JUMP_VELOCITY = 420.0
GRAVITY_3D = 1150.0
STRIKE_REACH_3D = 235.0
FOV_3D = 720.0
NEAR_PLANE_3D = 35.0
CAMERA_ORBIT_SPEED = 1.8
CAMERA_ZOOM_MIN = 280.0
CAMERA_ZOOM_MAX = 980.0

# Health
PLAYER_MAX_HP = 300.0
BOSS_MAX_HP = 300.0

# Hit-Counter Power Unlocks (Pure Hands -> Cursed Powers)
UNLOCK_ENERGY_HITS = 15       # Unlocks Cursed Energy, Shadow Dash & Cleave
UNLOCK_BLACK_FLASH_HITS = 35  # Unlocks Black Flash
UNLOCK_DOMAIN_HITS = 60       # Unlocks Awakened Form & Domain Expansion
UNLOCK_PURPLE_HITS = 90       # Unlocks Hollow Purple

# 5-Level Progression (~10+ min run)
LEVELS = [
    {
        "name": "LVL 1: PURE HANDS",
        "boss_hp": 300.0,
        "attack_interval": 2.65,
        "windup": 0.62,
        "damage": 12.0,
        "counter_damage": 15.0,
        "slam_damage": 24.0,
        "stalk_speed": 105.0,
        "max_res": 0.35,
        "res_gain": 0.08,
    },
    {
        "name": "LVL 2: CURSED AWAKENING",
        "boss_hp": 450.0,
        "attack_interval": 2.35,
        "windup": 0.56,
        "damage": 15.0,
        "counter_damage": 18.0,
        "slam_damage": 28.0,
        "stalk_speed": 120.0,
        "max_res": 0.50,
        "res_gain": 0.10,
    },
    {
        "name": "LVL 3: BLACK FLASH TRIAL",
        "boss_hp": 620.0,
        "attack_interval": 2.10,
        "windup": 0.50,
        "damage": 18.0,
        "counter_damage": 22.0,
        "slam_damage": 34.0,
        "stalk_speed": 135.0,
        "max_res": 0.65,
        "res_gain": 0.12,
    },
    {
        "name": "LVL 4: DOMAIN CLASH",
        "boss_hp": 820.0,
        "attack_interval": 1.85,
        "windup": 0.45,
        "damage": 21.0,
        "counter_damage": 25.0,
        "slam_damage": 38.0,
        "stalk_speed": 150.0,
        "max_res": 0.85,
        "res_gain": 0.15,
    },
    {
        "name": "LVL 5: DIVINE GENERAL",
        "boss_hp": 1100.0,
        "attack_interval": 1.65,
        "windup": 0.40,
        "damage": 24.0,
        "counter_damage": 28.0,
        "slam_damage": 44.0,
        "stalk_speed": 165.0,
        "max_res": 1.00,
        "res_gain": 0.18,
    },
]

# Vision & Kinematic Thresholds
CAMERA_INDEX = 0
CAMERA_WIDTH = 640
CAMERA_HEIGHT = 480
EMA_ALPHA = 0.55
MIN_VISIBILITY = 0.35

# Punch & Guard Detection Thresholds
JAB_ANGLE_RETRACTED = 105.0    # degrees (natural boxing guard is ~70-100 deg)
JAB_ANGLE_EXTENDED = 128.0     # degrees (accounts for 2D camera foreshortening)
JAB_MIN_VELOCITY = 0.32        # normalized 2D units / sec

HOOK_ANGLE_MIN = 55.0          # degrees
HOOK_ANGLE_MAX = 132.0         # degrees
HOOK_MIN_VX = 0.38             # normalized horizontal speed / sec

UPPERCUT_MIN_VY = -0.65        # upward (-dy) normalized speed / sec
GUARD_NOSE_DIST = 0.16         # normalized 2D distance from wrist to nose
CROUCH_DROP_THRESHOLD = 0.065  # normalized nose.y drop below calibrated standing nose.y
LEAN_DEADZONE = 0.045          # normalized torso X offset deadzone
STRIKE_COOLDOWN = 0.22         # seconds between strikes on the same hand

# Move Tokens & Base Damage
MOVE_NAMES = {
    "L": "LEFT JAB",
    "R": "RIGHT CROSS",
    "H_L": "LEFT HOOK",
    "H_R": "RIGHT HOOK",
    "U": "UPPERCUT",
}

MOVE_DAMAGE = {
    "L": 10.0,
    "R": 12.0,
    "H_L": 16.0,
    "H_R": 18.0,
    "U": 22.0,
}

GUARD_DAMAGE_REDUCTION = 1.00  # 100% block against normal & counter strikes

# Special Moves & Cursed Energy
MAX_ENERGY = 100.0
ENERGY_PER_HIT = 14.0
ENERGY_PER_BLOCK = 18.0
ENERGY_PER_DODGE = 25.0
BLACK_FLASH_COST = 50.0
BLACK_FLASH_DAMAGE = 48.0
CLEAVE_COST = 35.0
CLEAVE_DAMAGE = 32.0
DASH_COST = 20.0
DASH_SPEED = 960.0
DASH_DURATION = 0.22

# Awakened / Power Mode & Ultimate Powers
AWAKENED_SPEED_MULT = 1.40
AWAKENED_DAMAGE_MULT = 1.35
AWAKENED_ENERGY_REGEN = 28.0
DOMAIN_COST = 75.0
DOMAIN_DURATION = 6.5
DOMAIN_RADIUS = 430.0
HOLLOW_PURPLE_COST = 80.0
HOLLOW_PURPLE_DAMAGE = 85.0

# Combo System
COMBO_WINDOW = 2.4  # seconds
COMBOS = {
    ("L", "R", "H_R"): {
        "name": "Black Flash Rush",
        "bonus_damage": 24.0,
        "color": VIOLET,
    },
    ("L", "R", "U"): {
        "name": "Rising Dragon",
        "bonus_damage": 28.0,
        "color": GOLD,
    },
    ("R", "L", "H_L"): {
        "name": "Shadow Barrage",
        "bonus_damage": 22.0,
        "color": CYAN,
    },
    ("R", "L", "U"): {
        "name": "Sky Splitter",
        "bonus_damage": 26.0,
        "color": GREEN,
    },
    ("L", "L", "R"): {
        "name": "Rapid Blitz",
        "bonus_damage": 18.0,
        "color": ORANGE,
    },
    ("R", "R", "L"): {
        "name": "Cross Counter",
        "bonus_damage": 20.0,
        "color": CYAN,
    },
    ("H_L", "H_R", "U"): {
        "name": "Cursed Breaker",
        "bonus_damage": 32.0,
        "color": CRIMSON,
    },
    ("U", "U", "U"): {
        "name": "Void Burst",
        "bonus_damage": 34.0,
        "color": VIOLET,
    },
    ("H_R", "L", "U"): {
        "name": "Void Burst",
        "bonus_damage": 34.0,
        "color": VIOLET,
    },
}

# 4-Hit Unseen Finisher (bypasses Total Adaptation)
FOUR_HIT_COMBOS = {
    ("L", "R", "H_L", "U"): {
        "name": "Divergent Apex",
        "bonus_damage": 65.0,
        "color": GOLD_BRIGHT,
    },
    ("L", "R", "H_R", "U"): {
        "name": "Cursed Apex",
        "bonus_damage": 65.0,
        "color": VIOLET,
    },
}

# Mahoraga Adaptive AI
NGRAM_CONFIDENCE_THRESHOLD = 0.48
MAX_RESISTANCE = 1.00             # Full 100% immunity once wheel finishes adapting
RESISTANCE_GAIN_PER_HIT = 0.18    # Adapts much faster per hit
TECHNIQUE_RESISTANCE_STEP = 0.50  # 2 uses of a special technique -> 100% immune
ADAPTATION_MILESTONE_STEP = 0.25  # Trigger wheel spin at 25%, 50%, 75%, 100%
HAND_BIAS_THRESHOLD = 0.62        # 62% left or right dominance triggers wheel spin

ANTI_TURTLE_WINDOW = 5.5          # seconds
ANTI_TURTLE_GUARD_LIMIT = 2.0     # cumulative guard seconds in window
OVERHEAD_SLAM_TELEGRAPH = 0.95    # faster red warning before slam lands
OVERHEAD_SLAM_DAMAGE = 45.0
BOSS_ATTACK_INTERVAL = 1.65       # faster aggression between attacks
BOSS_STALK_SPEED = 165.0          # faster 3D movement toward player
BOSS_WINDUP_TIME = 0.42           # faster strike windup
BOSS_NORMAL_DAMAGE = 24.0
PARRY_COUNTER_DAMAGE = 28.0

# Visual Adaptation Wheel & Lore Mechanics
WHEEL_SPOKES = 8
WHEEL_STEP_DEG = 45.0
WHEEL_SPIN_HEAL = 15.0            # +15 HP per adaptation spin
TOTAL_ADAPTATION_SPINS = 8        # 8/8 spins -> Total Adaptation (90% basic strike DR + World-Cutting Slash)
TOTAL_ADAPTATION_DR = 0.90
DOMAIN_WHEEL_FREEZE = 8.0         # Domain Expansion freezes Mahoraga's wheel for 8.0s
BOSS_HEAVY_WINDUP = 0.65          # Fair 0.65s windup telegraph for Sword / Slam
SWORD_REACH_MULT = 1.40           # Sword of Extermination extends right-arm reach by 40%
SWORD_CHIP_RATIO = 0.50           # Sword pierces standard GUARD for 50% chip damage

# Stamina & Level Lighting Themes
STAMINA_MAX = 100.0
STAMINA_PUNCH_COST = 8.0
STAMINA_DASH_COST = 18.0
STAMINA_REGEN = 28.0
LEVEL_THEMES = (
    ((22, 46, 68), (35, 130, 170)),   # Lvl 1: Cyan Dojo
    ((58, 38, 18), (185, 115, 35)),   # Lvl 2: Amber Forge
    ((64, 18, 28), (195, 45, 70)),    # Lvl 3: Crimson Shrine
    ((48, 24, 78), (145, 70, 225)),   # Lvl 4: Violet Void
    ((68, 58, 26), (235, 200, 95)),   # Lvl 5: White/Gold Awakening
)
