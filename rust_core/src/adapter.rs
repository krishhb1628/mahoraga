use std::collections::VecDeque;

pub const NUM_MOVES: usize = 5;
pub const NUM_TECHS: usize = 4;

// Move indices: 0=L, 1=R, 2=H_L, 3=H_R, 4=U
pub const MOVE_L: usize = 0;
pub const MOVE_R: usize = 1;
pub const MOVE_HL: usize = 2;
pub const MOVE_HR: usize = 3;
pub const MOVE_U: usize = 4;

// Technique indices: 0=BLACK_FLASH, 1=CLEAVE, 2=HOLLOW_PURPLE, 3=DOMAIN
pub const TECH_BLACK_FLASH: usize = 0;
pub const TECH_CLEAVE: usize = 1;
pub const TECH_HOLLOW_PURPLE: usize = 2;
pub const TECH_DOMAIN: usize = 3;

pub const TOTAL_ADAPTATION_SPINS: u32 = 8;
pub const TOTAL_ADAPTATION_DR: f32 = 0.85;
pub const MAX_RESISTANCE: f32 = 1.0;
pub const RESISTANCE_GAIN_PER_HIT: f32 = 0.20;
pub const TECHNIQUE_RESISTANCE_STEP: f32 = 0.34;
pub const ADAPTATION_MILESTONE_STEP: f32 = 0.25;
pub const HAND_BIAS_THRESHOLD: f32 = 0.65;
pub const NGRAM_CONFIDENCE_THRESHOLD: f32 = 0.60;
pub const ANTI_TURTLE_WINDOW: f32 = 3.0;
pub const ANTI_TURTLE_GUARD_LIMIT: f32 = 2.0;

pub fn move_name(idx: usize) -> &'static str {
    match idx {
        MOVE_L => "LEFT JAB",
        MOVE_R => "RIGHT CROSS",
        MOVE_HL => "LEFT HOOK",
        MOVE_HR => "RIGHT HOOK",
        MOVE_U => "UPPERCUT",
        _ => "STRIKE",
    }
}

pub fn tech_name(idx: usize) -> &'static str {
    match idx {
        TECH_BLACK_FLASH => "BLACK FLASH",
        TECH_CLEAVE => "CLEAVE",
        TECH_HOLLOW_PURPLE => "HOLLOW PURPLE",
        TECH_DOMAIN => "DOMAIN",
        _ => "TECHNIQUE",
    }
}

#[derive(Clone, Debug)]
pub struct WheelSpin {
    pub banner: String,
    pub reason: &'static str,
}

#[derive(Clone, Copy, Debug, Default)]
pub struct StrikeOutcome {
    pub parried: bool,
    pub immune: bool,
    pub damage_dealt: f32,
    pub resistance_applied: f32,
    pub counter_triggered: bool,
}

pub struct MahoragaAdapter {
    // Unigram: prev (0..5) -> next (0..5)
    pub unigrams: [[u16; NUM_MOVES]; NUM_MOVES],
    // Bigram: (prev2 * 5 + prev1) (0..25) -> next (0..5)
    pub transitions: [[u16; NUM_MOVES]; NUM_MOVES * NUM_MOVES],
    // Learned trigram bitmask (25 * 5 = 125 bits -> [u32; 4])
    pub learned_patterns: [u32; 4],

    pub recent_moves: VecDeque<usize>,
    pub combo_history: VecDeque<usize>,
    pub replicated_combo: Vec<usize>,

    pub predicted_move: Option<usize>,
    pub prediction_confidence: f32,

    pub move_resistance: [f32; NUM_MOVES],
    pub move_milestones_hit: [u32; NUM_MOVES],
    pub technique_resistance: [f32; NUM_TECHS],

    pub left_hits: u32,
    pub right_hits: u32,
    pub adapted_hand: Option<u8>, // 1 = LEFT, 2 = RIGHT

    pub guard_samples: VecDeque<(f32, f32)>,
    pub elapsed_time: f32,
    pub anti_turtle_cooldown: f32,
    pub pending_spins: Vec<WheelSpin>,

    pub max_res: f32,
    pub res_gain: f32,
    pub wheel_spins: u32,
    pub wheel_frozen_timer: f32,
}

impl Default for MahoragaAdapter {
    fn default() -> Self {
        Self::new()
    }
}

impl MahoragaAdapter {
    pub fn new() -> Self {
        Self {
            unigrams: [[0; NUM_MOVES]; NUM_MOVES],
            transitions: [[0; NUM_MOVES]; NUM_MOVES * NUM_MOVES],
            learned_patterns: [0; 4],
            recent_moves: VecDeque::with_capacity(2),
            combo_history: VecDeque::with_capacity(3),
            replicated_combo: Vec::new(),
            predicted_move: None,
            prediction_confidence: 0.0,
            move_resistance: [0.0; NUM_MOVES],
            move_milestones_hit: [0; NUM_MOVES],
            technique_resistance: [0.0; NUM_TECHS],
            left_hits: 0,
            right_hits: 0,
            adapted_hand: None,
            guard_samples: VecDeque::new(),
            elapsed_time: 0.0,
            anti_turtle_cooldown: 0.0,
            pending_spins: Vec::new(),
            max_res: MAX_RESISTANCE,
            res_gain: RESISTANCE_GAIN_PER_HIT,
            wheel_spins: 0,
            wheel_frozen_timer: 0.0,
        }
    }

    pub fn total_adaptation(&self) -> bool {
        let all_basic = self.move_resistance[MOVE_L] >= 0.75
            && self.move_resistance[MOVE_R] >= 0.75
            && self.move_resistance[MOVE_HL].max(self.move_resistance[MOVE_HR]) >= 0.75
            && self.move_resistance[MOVE_U] >= 0.75;
        self.wheel_spins >= TOTAL_ADAPTATION_SPINS || all_basic
    }

    pub fn top_adapted_move(&self) -> (usize, f32) {
        let mut best_idx = 0;
        let mut best_val = -1.0f32;
        for (i, &v) in self.move_resistance.iter().enumerate() {
            if v > best_val {
                best_val = v;
                best_idx = i;
            }
        }
        (best_idx, best_val.max(0.0))
    }

    pub fn freeze_wheel(&mut self, duration: f32) {
        if duration > self.wheel_frozen_timer {
            self.wheel_frozen_timer = duration;
        }
    }

    pub fn strip_resistances(&mut self) {
        self.move_resistance = [0.0; NUM_MOVES];
        self.move_milestones_hit = [0; NUM_MOVES];
        self.technique_resistance = [0.0; NUM_TECHS];
        self.wheel_spins = 0;
    }

    pub fn configure_level(&mut self, max_res: f32, res_gain: f32) {
        self.max_res = max_res;
        self.res_gain = res_gain;
        for i in 0..NUM_MOVES {
            self.move_resistance[i] = self.move_resistance[i].min(self.max_res);
            self.move_milestones_hit[i] =
                (self.move_resistance[i] / ADAPTATION_MILESTONE_STEP).floor() as u32;
        }
        for i in 0..NUM_TECHS {
            self.technique_resistance[i] = self.technique_resistance[i].min(self.max_res);
        }
    }

    pub fn reset(&mut self, clear_memory: bool) {
        self.recent_moves.clear();
        self.combo_history.clear();
        self.replicated_combo.clear();
        self.guard_samples.clear();
        self.elapsed_time = 0.0;
        self.anti_turtle_cooldown = 0.0;
        self.pending_spins.clear();
        self.wheel_spins = 0;
        self.wheel_frozen_timer = 0.0;

        if clear_memory {
            self.unigrams = [[0; NUM_MOVES]; NUM_MOVES];
            self.transitions = [[0; NUM_MOVES]; NUM_MOVES * NUM_MOVES];
            self.learned_patterns = [0; 4];
            self.predicted_move = None;
            self.prediction_confidence = 0.0;
            self.move_resistance = [0.0; NUM_MOVES];
            self.move_milestones_hit = [0; NUM_MOVES];
            self.technique_resistance = [0.0; NUM_TECHS];
            self.left_hits = 0;
            self.right_hits = 0;
            self.adapted_hand = None;
        }
    }

    pub fn update(&mut self, dt: f32, is_guarding: bool) -> bool {
        self.elapsed_time += dt;
        if self.wheel_frozen_timer > 0.0 {
            self.wheel_frozen_timer = (self.wheel_frozen_timer - dt).max(0.0);
        }
        if self.anti_turtle_cooldown > 0.0 {
            self.anti_turtle_cooldown = (self.anti_turtle_cooldown - dt).max(0.0);
        }
        if is_guarding {
            self.guard_samples.push_back((self.elapsed_time, dt));
        }

        let cutoff = self.elapsed_time - ANTI_TURTLE_WINDOW;
        while let Some(&(t, _)) = self.guard_samples.front() {
            if t < cutoff {
                self.guard_samples.pop_front();
            } else {
                break;
            }
        }

        if self.get_guard_window_seconds() > ANTI_TURTLE_GUARD_LIMIT
            && self.anti_turtle_cooldown <= 0.0
        {
            self.anti_turtle_cooldown = 4.2;
            self.guard_samples.clear();
            self.pending_spins.push(WheelSpin {
                banner: "WHEEL SPIN: ANTI-TURTLE OVERHEAD SLAM".to_string(),
                reason: "anti_turtle",
            });
            return true;
        }
        false
    }

    pub fn get_guard_window_seconds(&self) -> f32 {
        self.guard_samples.iter().map(|&(_, dur)| dur).sum()
    }

    /// Returns (side: 0=NEUTRAL, 1=LEFT, 2=RIGHT, ratio)
    pub fn get_hand_bias(&self) -> (u8, f32) {
        let total = self.left_hits + self.right_hits;
        if total == 0 {
            return (0, 0.5);
        }
        let left_ratio = self.left_hits as f32 / total as f32;
        if left_ratio >= 0.5 {
            (1, left_ratio)
        } else {
            (2, 1.0 - left_ratio)
        }
    }

    pub fn register_technique(&mut self, tech_idx: usize, base_damage: f32) -> StrikeOutcome {
        if tech_idx >= NUM_TECHS {
            return StrikeOutcome {
                damage_dealt: base_damage,
                ..Default::default()
            };
        }
        let cur_res = self.technique_resistance[tech_idx];
        let immune = cur_res >= 0.999;
        let damage_dealt = if immune {
            0.0
        } else {
            base_damage * (1.0 - cur_res)
        };

        if cur_res < self.max_res && self.wheel_frozen_timer <= 0.0 {
            let new_res = (cur_res + TECHNIQUE_RESISTANCE_STEP).min(self.max_res);
            self.technique_resistance[tech_idx] = new_res;
            let pct = (new_res * 100.0).round() as u32;
            let label = tech_name(tech_idx);
            let banner = if new_res >= 0.999 {
                format!("WHEEL SPIN: IMMUNE TO {}!", label)
            } else {
                format!("WHEEL SPIN: ADAPTING TO {} ({}%)", label, pct)
            };
            self.wheel_spins = (self.wheel_spins + 1).min(TOTAL_ADAPTATION_SPINS);
            self.pending_spins.push(WheelSpin {
                banner,
                reason: "technique",
            });
        }

        StrikeOutcome {
            parried: false,
            immune,
            damage_dealt,
            resistance_applied: cur_res,
            counter_triggered: immune,
        }
    }

    pub fn register_strike(&mut self, token: usize, base_damage: f32) -> StrikeOutcome {
        if token >= NUM_MOVES {
            return StrikeOutcome {
                damage_dealt: base_damage,
                ..Default::default()
            };
        }
        let parried = self.predicted_move == Some(token)
            && self.prediction_confidence > NGRAM_CONFIDENCE_THRESHOLD;
        let move_res = self.move_resistance[token];
        let hand_bonus = self.hand_resistance_bonus(token);
        let mut total_res = (move_res + hand_bonus).min(self.max_res);
        if self.total_adaptation() {
            total_res = total_res.max(TOTAL_ADAPTATION_DR);
        }
        let immune = total_res >= 0.999;
        let damage_dealt = if parried || immune {
            0.0
        } else {
            base_damage * (1.0 - total_res)
        };

        if let Some(&prev) = self.recent_moves.back() {
            self.unigrams[prev][token] = self.unigrams[prev][token].saturating_add(1);
        }
        if self.recent_moves.len() == 2 {
            let p2 = self.recent_moves[0];
            let p1 = self.recent_moves[1];
            let bi_idx = p2 * NUM_MOVES + p1;
            self.transitions[bi_idx][token] = self.transitions[bi_idx][token].saturating_add(1);
            self.check_ngram_adaptation(bi_idx, token);
        }

        if self.recent_moves.len() == 2 {
            self.recent_moves.pop_front();
        }
        self.recent_moves.push_back(token);

        if self.combo_history.len() == 3 {
            self.combo_history.pop_front();
        }
        self.combo_history.push_back(token);
        self.replicated_combo = if self.combo_history.len() >= 2 {
            self.combo_history.iter().copied().collect()
        } else {
            vec![token]
        };

        self.refresh_next_prediction();
        if self.wheel_frozen_timer <= 0.0 {
            self.update_resistances(token);
        }

        StrikeOutcome {
            parried,
            immune,
            damage_dealt,
            resistance_applied: total_res,
            counter_triggered: parried || immune,
        }
    }

    fn hand_resistance_bonus(&self, token: usize) -> f32 {
        let (side, ratio) = self.get_hand_bias();
        if ratio < HAND_BIAS_THRESHOLD {
            return 0.0;
        }
        if side == 1 && (token == MOVE_L || token == MOVE_HL) {
            return 0.15;
        }
        if side == 2 && (token == MOVE_R || token == MOVE_HR) {
            return 0.15;
        }
        0.0
    }

    fn check_ngram_adaptation(&mut self, bi_idx: usize, next_token: usize) {
        let row = &self.transitions[bi_idx];
        let total: u32 = row.iter().map(|&c| c as u32).sum();
        if total < 2 {
            return;
        }
        let prob = row[next_token] as f32 / total as f32;
        let bit_idx = bi_idx * NUM_MOVES + next_token;
        let word = bit_idx / 32;
        let mask = 1u32 << (bit_idx % 32);
        if prob > NGRAM_CONFIDENCE_THRESHOLD && (self.learned_patterns[word] & mask) == 0 {
            self.learned_patterns[word] |= mask;
            self.pending_spins.push(WheelSpin {
                banner: format!("WHEEL SPIN: REMEMBERED {}", move_name(next_token)),
                reason: "ngram",
            });
        }
    }

    fn refresh_next_prediction(&mut self) {
        if self.recent_moves.len() >= 2 {
            let bi_idx = self.recent_moves[0] * NUM_MOVES + self.recent_moves[1];
            let row = &self.transitions[bi_idx];
            let total: u32 = row.iter().map(|&c| c as u32).sum();
            if total >= 2 {
                let (best_m, best_c) = row
                    .iter()
                    .enumerate()
                    .max_by_key(|&(_, &c)| c)
                    .map(|(i, &c)| (i, c as u32))
                    .unwrap_or((0, 0));
                let conf = best_c as f32 / total as f32;
                self.prediction_confidence = conf;
                self.predicted_move = if conf > NGRAM_CONFIDENCE_THRESHOLD {
                    Some(best_m)
                } else {
                    None
                };
                if self.predicted_move.is_some() {
                    return;
                }
            }
        }
        if let Some(&last) = self.recent_moves.back() {
            let row = &self.unigrams[last];
            let total: u32 = row.iter().map(|&c| c as u32).sum();
            if total >= 2 {
                let (best_m, best_c) = row
                    .iter()
                    .enumerate()
                    .max_by_key(|&(_, &c)| c)
                    .map(|(i, &c)| (i, c as u32))
                    .unwrap_or((0, 0));
                let conf = best_c as f32 / total as f32;
                self.prediction_confidence = conf;
                self.predicted_move = if conf > NGRAM_CONFIDENCE_THRESHOLD {
                    Some(best_m)
                } else {
                    None
                };
                return;
            }
        }
        self.predicted_move = None;
        self.prediction_confidence = 0.0;
    }

    fn update_resistances(&mut self, token: usize) {
        let new_val = (self.move_resistance[token] + self.res_gain).min(self.max_res);
        self.move_resistance[token] = new_val;
        let milestone = (new_val / ADAPTATION_MILESTONE_STEP).floor() as u32;
        if milestone > self.move_milestones_hit[token] {
            self.move_milestones_hit[token] = milestone;
            let lbl = move_name(token);
            let pct = (new_val * 100.0).round() as u32;
            let banner = if new_val >= 0.999 {
                format!("WHEEL SPIN: IMMUNE TO {}!", lbl)
            } else {
                format!("WHEEL SPIN: ADAPTED TO {} ({}%)", lbl, pct)
            };
            self.wheel_spins = (self.wheel_spins + 1).min(TOTAL_ADAPTATION_SPINS);
            self.pending_spins.push(WheelSpin {
                banner,
                reason: "resistance",
            });
        }

        if token == MOVE_L || token == MOVE_HL {
            self.left_hits += 1;
        } else if token == MOVE_R || token == MOVE_HR {
            self.right_hits += 1;
        }

        if self.left_hits + self.right_hits >= 5 {
            let (side, ratio) = self.get_hand_bias();
            if ratio >= HAND_BIAS_THRESHOLD && (side == 1 || side == 2) && self.adapted_hand != Some(side) {
                self.adapted_hand = Some(side);
                let label = if side == 1 { "LEFT" } else { "RIGHT" };
                self.pending_spins.push(WheelSpin {
                    banner: format!("WHEEL SPIN: ADAPTED TO {} HAND BIAS", label),
                    reason: "handedness",
                });
            }
        }
    }

    /// Returns (atk_type: 0=BLUE, 1=GOLD, 2=OVERHEAD_TELEGRAPH, 3=WORLD_SLASH, arm: 1=LEFT, 2=RIGHT)
    pub fn choose_attack_strategy(&self, is_guarding: bool, dist: f32, roll: f32) -> (u8, u8) {
        let guard_sec = self.get_guard_window_seconds();
        let (side, ratio) = self.get_hand_bias();
        let preferred_arm = if side == 1 && ratio >= HAND_BIAS_THRESHOLD {
            2
        } else if side == 2 && ratio >= HAND_BIAS_THRESHOLD {
            1
        } else if roll < 0.55 {
            2
        } else {
            1
        };

        if is_guarding || guard_sec > 0.75 {
            return if roll < 0.42 { (2, 2) } else { (1, 2) };
        }
        if self.wheel_spins >= 4
            && (dist > 205.0 || self.prediction_confidence > 0.55)
            && roll < 0.28
        {
            return (3, 2);
        }
        if roll < 0.48 {
            (1, 2)
        } else {
            (0, preferred_arm)
        }
    }
}
