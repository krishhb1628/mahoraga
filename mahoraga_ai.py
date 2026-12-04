"""Mahoraga-inspired adaptive AI boss brain with persistent move memory & technique immunity."""

from __future__ import annotations

import json
import os
from collections import defaultdict, deque
from dataclasses import dataclass
from typing import Deque, Dict, List, Optional, Tuple

import config

MEMORY_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "mahoraga_memory.json")


@dataclass
class WheelSpinEvent:
    """Emitted whenever Mahoraga adapts to a player habit or technique."""

    banner_text: str
    reason: str


@dataclass
class StrikeOutcome:
    """Result of a player strike or cursed technique against Mahoraga."""

    parried: bool
    immune: bool
    damage_dealt: float
    resistance_applied: float
    counter_triggered: bool


class MahoragaAdapter:
    """Tracks player habits across rounds, predicts combos, and grants 100% immunity."""

    TECHNIQUES = ("BLACK_FLASH", "CLEAVE", "HOLLOW_PURPLE", "DOMAIN")

    def __init__(self) -> None:
        self._transitions: Dict[Tuple[str, str], Dict[str, int]] = defaultdict(
            lambda: defaultdict(int)
        )
        self._unigrams: Dict[str, Dict[str, int]] = defaultdict(
            lambda: defaultdict(int)
        )
        self._recent_moves: Deque[str] = deque(maxlen=2)
        self._combo_history: Deque[str] = deque(maxlen=3)
        self.replicated_combo: List[str] = []
        self._learned_patterns: set[Tuple[str, str, str]] = set()

        self.predicted_move: Optional[str] = None
        self.prediction_confidence: float = 0.0

        self.move_resistance: Dict[str, float] = {
            token: 0.0 for token in config.MOVE_DAMAGE
        }
        self._move_milestones_hit: Dict[str, int] = {
            token: 0 for token in config.MOVE_DAMAGE
        }

        self.technique_resistance: Dict[str, float] = {
            tech: 0.0 for tech in self.TECHNIQUES
        }

        self.left_hits: int = 0
        self.right_hits: int = 0
        self._adapted_hand: Optional[str] = None

        self._guard_samples: Deque[Tuple[float, float]] = deque()
        self._elapsed_time: float = 0.0
        self._anti_turtle_cooldown: float = 0.0
        self._pending_spins: List[WheelSpinEvent] = []
        self.max_res: float = config.MAX_RESISTANCE
        self.res_gain: float = config.RESISTANCE_GAIN_PER_HIT
        self.wheel_spins: int = 0
        self.wheel_frozen_timer: float = 0.0
        self.adaptation_log: List[Tuple[float, str, int]] = []

        self._load_memory()

    @property
    def total_adaptation(self) -> bool:
        all_basic = (
            self.move_resistance.get("L", 0.0) >= 0.75
            and self.move_resistance.get("R", 0.0) >= 0.75
            and max(self.move_resistance.get("H_L", 0.0), self.move_resistance.get("H_R", 0.0)) >= 0.75
            and self.move_resistance.get("U", 0.0) >= 0.75
        )
        return self.wheel_spins >= config.TOTAL_ADAPTATION_SPINS or all_basic

    def top_adapted_move(self) -> Tuple[str, float]:
        """Return (#1 move/technique name, resistance) Mahoraga adapted to most."""
        best_tok, best_val = max(self.move_resistance.items(), key=lambda kv: kv[1])
        return config.MOVE_NAMES.get(best_tok, best_tok), best_val

    def freeze_wheel(self, duration: float = config.DOMAIN_WHEEL_FREEZE) -> None:
        """Freeze Mahoraga's adaptation wheel during Domain Expansion."""
        self.wheel_frozen_timer = max(self.wheel_frozen_timer, duration)

    def strip_resistances(self) -> None:
        """Reset Mahoraga's active adaptation resistances (triggered by Hollow Purple)."""
        for tok in self.move_resistance:
            self.move_resistance[tok] = 0.0
            self._move_milestones_hit[tok] = 0
        for tech in self.technique_resistance:
            self.technique_resistance[tech] = 0.0
        self.wheel_spins = 0

    def configure_level(self, max_res: float, res_gain: float) -> None:
        """Set level-specific resistance cap and adaptation speed."""
        self.max_res = max_res
        self.res_gain = res_gain
        for tok in self.move_resistance:
            self.move_resistance[tok] = min(self.max_res, self.move_resistance[tok])
            self._move_milestones_hit[tok] = int(
                self.move_resistance[tok] / config.ADAPTATION_MILESTONE_STEP
            )
        for tech in self.technique_resistance:
            self.technique_resistance[tech] = min(self.max_res, self.technique_resistance[tech])

    def reset(self, clear_memory: bool = False) -> None:
        """Reset round timers; optionally wipe persistent cross-match memory."""
        self._recent_moves.clear()
        self._combo_history.clear()
        self.replicated_combo.clear()
        self._guard_samples.clear()
        self._elapsed_time = 0.0
        self._anti_turtle_cooldown = 0.0
        self._pending_spins.clear()
        self.wheel_spins = 0
        self.wheel_frozen_timer = 0.0
        self.adaptation_log.clear()

        if clear_memory:
            self._transitions.clear()
            self._unigrams.clear()
            self._learned_patterns.clear()
            self.predicted_move = None
            self.prediction_confidence = 0.0
            self.move_resistance = {token: 0.0 for token in config.MOVE_DAMAGE}
            self._move_milestones_hit = {token: 0 for token in config.MOVE_DAMAGE}
            self.technique_resistance = {tech: 0.0 for tech in self.TECHNIQUES}
            self.left_hits = 0
            self.right_hits = 0
            self._adapted_hand = None
            if os.path.isfile(MEMORY_FILE):
                try:
                    os.remove(MEMORY_FILE)
                except OSError:
                    pass

    def _save_memory(self) -> None:
        data = {
            "transitions": {
                f"{k[0]}|{k[1]}": dict(v) for k, v in self._transitions.items()
            },
            "unigrams": {k: dict(v) for k, v in self._unigrams.items()},
            "move_resistance": self.move_resistance,
            "technique_resistance": self.technique_resistance,
            "left_hits": self.left_hits,
            "right_hits": self.right_hits,
        }
        try:
            with open(MEMORY_FILE, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
        except OSError:
            pass

    def _load_memory(self) -> None:
        if not os.path.isfile(MEMORY_FILE):
            return
        try:
            with open(MEMORY_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            for key_str, counts in data.get("transitions", {}).items():
                parts = key_str.split("|")
                if len(parts) == 2:
                    self._transitions[(parts[0], parts[1])] = defaultdict(int, counts)
            for k, counts in data.get("unigrams", {}).items():
                self._unigrams[k] = defaultdict(int, counts)
            for tok, val in data.get("move_resistance", {}).items():
                if tok in self.move_resistance:
                    self.move_resistance[tok] = min(config.MAX_RESISTANCE, float(val))
                    self._move_milestones_hit[tok] = int(
                        self.move_resistance[tok] / config.ADAPTATION_MILESTONE_STEP
                    )
            for tech, val in data.get("technique_resistance", {}).items():
                if tech in self.technique_resistance:
                    self.technique_resistance[tech] = min(config.MAX_RESISTANCE, float(val))
            self.left_hits = int(data.get("left_hits", 0))
            self.right_hits = int(data.get("right_hits", 0))
        except (OSError, ValueError, TypeError):
            pass

    def pop_wheel_spins(self) -> List[WheelSpinEvent]:
        """Consume all newly triggered wheel spin events."""
        events = list(self._pending_spins)
        self._pending_spins.clear()
        return events

    def update(self, dt: float, is_guarding: bool) -> bool:
        """Update rolling anti-turtle guard window. Returns True to trigger slam."""
        self._elapsed_time += dt
        if self.wheel_frozen_timer > 0.0:
            self.wheel_frozen_timer = max(0.0, self.wheel_frozen_timer - dt)
        if self._anti_turtle_cooldown > 0.0:
            self._anti_turtle_cooldown = max(0.0, self._anti_turtle_cooldown - dt)

        if is_guarding:
            self._guard_samples.append((self._elapsed_time, dt))

        cutoff = self._elapsed_time - config.ANTI_TURTLE_WINDOW
        while self._guard_samples and self._guard_samples[0][0] < cutoff:
            self._guard_samples.popleft()

        guard_total = self.get_guard_window_seconds()
        if (
            guard_total > config.ANTI_TURTLE_GUARD_LIMIT
            and self._anti_turtle_cooldown <= 0.0
        ):
            self._anti_turtle_cooldown = 4.2
            self._guard_samples.clear()
            self._pending_spins.append(
                WheelSpinEvent(
                    banner_text="WHEEL SPIN: ANTI-TURTLE OVERHEAD SLAM",
                    reason="anti_turtle",
                )
            )
            return True
        return False

    def get_guard_window_seconds(self) -> float:
        return sum(dur for _, dur in self._guard_samples)

    def get_hand_bias(self) -> Tuple[str, float]:
        total = self.left_hits + self.right_hits
        if total == 0:
            return ("NEUTRAL", 0.5)
        left_ratio = self.left_hits / total
        if left_ratio >= 0.5:
            return ("LEFT", left_ratio)
        return ("RIGHT", 1.0 - left_ratio)

    def register_technique(self, tech_name: str, base_damage: float) -> StrikeOutcome:
        """
        Evaluate a special technique (Black Flash, Cleave, Hollow Purple, Domain)
        and spin the wheel toward 100% immunity.
        """
        current_res = self.technique_resistance.get(tech_name, 0.0)
        immune = current_res >= 0.999
        damage_dealt = 0.0 if immune else base_damage * (1.0 - current_res)

        if tech_name in self.technique_resistance and current_res < self.max_res and self.wheel_frozen_timer <= 0.0:
            new_res = min(self.max_res, current_res + config.TECHNIQUE_RESISTANCE_STEP)
            self.technique_resistance[tech_name] = new_res
            pct = int(round(new_res * 100))
            label = tech_name.replace("_", " ")
            msg = (
                f"WHEEL SPIN: IMMUNE TO {label}!"
                if new_res >= 0.999
                else f"WHEEL SPIN: ADAPTING TO {label} ({pct}%)"
            )
            self.wheel_spins = min(config.TOTAL_ADAPTATION_SPINS, self.wheel_spins + 1)
            self.adaptation_log.append((self._elapsed_time, label, pct))
            self._pending_spins.append(WheelSpinEvent(banner_text=msg, reason="technique"))
            self._save_memory()

        return StrikeOutcome(
            parried=False,
            immune=immune,
            damage_dealt=damage_dealt,
            resistance_applied=current_res,
            counter_triggered=immune,
        )

    def register_strike(self, token: str, base_damage: float) -> StrikeOutcome:
        """
        Evaluate a player strike against remembered N-gram predictions & resistances,
        then update persistent memory and spin wheel toward 100% immunity.
        """
        parried = (
            self.predicted_move == token
            and self.prediction_confidence > config.NGRAM_CONFIDENCE_THRESHOLD
        )

        move_res = self.move_resistance.get(token, 0.0)
        hand_bonus = self._get_hand_resistance_bonus(token)
        total_res = min(self.max_res, move_res + hand_bonus)
        if self.total_adaptation:
            total_res = max(total_res, config.TOTAL_ADAPTATION_DR)
        immune = total_res >= 0.999

        if parried or immune:
            damage_dealt = 0.0
        else:
            damage_dealt = base_damage * (1.0 - total_res)

        if len(self._recent_moves) >= 1:
            self._unigrams[self._recent_moves[-1]][token] += 1
        if len(self._recent_moves) == 2:
            bigram = (self._recent_moves[0], self._recent_moves[1])
            self._transitions[bigram][token] += 1
            self._check_ngram_adaptation(bigram, token)

        self._recent_moves.append(token)
        self._combo_history.append(token)
        if len(self._combo_history) >= 2:
            self.replicated_combo = list(self._combo_history)
        else:
            self.replicated_combo = [token]
        self._refresh_next_prediction()
        if self.wheel_frozen_timer <= 0.0:
            self._update_resistances(token)
        self._save_memory()

        return StrikeOutcome(
            parried=parried,
            immune=immune,
            damage_dealt=damage_dealt,
            resistance_applied=total_res,
            counter_triggered=parried or immune,
        )

    def _get_hand_resistance_bonus(self, token: str) -> float:
        side, ratio = self.get_hand_bias()
        if ratio < config.HAND_BIAS_THRESHOLD:
            return 0.0
        if side == "LEFT" and token in ("L", "H_L"):
            return 0.15
        if side == "RIGHT" and token in ("R", "H_R"):
            return 0.15
        return 0.0

    def _check_ngram_adaptation(
        self, bigram: Tuple[str, str], next_token: str
    ) -> None:
        counts = self._transitions[bigram]
        total = sum(counts.values())
        if total < 2:
            return
        prob = counts[next_token] / total
        pattern = (bigram[0], bigram[1], next_token)
        if prob > config.NGRAM_CONFIDENCE_THRESHOLD and pattern not in self._learned_patterns:
            self._learned_patterns.add(pattern)
            move_label = config.MOVE_NAMES.get(next_token, next_token)
            self._pending_spins.append(
                WheelSpinEvent(
                    banner_text=f"WHEEL SPIN: REMEMBERED {move_label}",
                    reason="ngram",
                )
            )

    def _refresh_next_prediction(self) -> None:
        # 1. Prefer 2-gram prediction if seen >= 2 times
        if len(self._recent_moves) >= 2:
            bigram = (self._recent_moves[0], self._recent_moves[1])
            counts = self._transitions.get(bigram)
            if counts and sum(counts.values()) >= 2:
                total = sum(counts.values())
                best_move, best_count = max(counts.items(), key=lambda item: item[1])
                conf = best_count / total
                self.prediction_confidence = conf
                self.predicted_move = (
                    best_move if conf > config.NGRAM_CONFIDENCE_THRESHOLD else None
                )
                if self.predicted_move is not None:
                    return

        # 2. Fallback to 1-gram memory if seen >= 2 times
        if len(self._recent_moves) >= 1:
            last = self._recent_moves[-1]
            counts = self._unigrams.get(last)
            if counts and sum(counts.values()) >= 2:
                total = sum(counts.values())
                best_move, best_count = max(counts.items(), key=lambda item: item[1])
                conf = best_count / total
                self.prediction_confidence = conf
                self.predicted_move = (
                    best_move if conf > config.NGRAM_CONFIDENCE_THRESHOLD else None
                )
                return

        self.predicted_move = None
        self.prediction_confidence = 0.0

    def get_replicated_combo(self) -> List[str]:
        """Return the player's latest move/combo sequence for Mahoraga to mirror."""
        return list(self.replicated_combo)

    def choose_attack_strategy(self, is_guarding: bool, dist: float, roll: float) -> Tuple[str, str]:
        """Select adaptive boss attack ('GOLD', 'BLUE', 'OVERHEAD_TELEGRAPH', 'WORLD_SLASH') and arm."""
        guard_sec = self.get_guard_window_seconds()
        side, ratio = self.get_hand_bias()
        # Counter from the opposite flank of player's dominant hand
        preferred_arm = "RIGHT" if side == "LEFT" and ratio >= config.HAND_BIAS_THRESHOLD else (
            "LEFT" if side == "RIGHT" and ratio >= config.HAND_BIAS_THRESHOLD else ("RIGHT" if roll < 0.55 else "LEFT")
        )

        if is_guarding or guard_sec > 0.75:
            if roll < 0.42:
                return ("OVERHEAD_TELEGRAPH", "RIGHT")
            return ("GOLD", "RIGHT")

        if self.wheel_spins >= 4 and (dist > 205.0 or self.prediction_confidence > 0.55) and roll < 0.28:
            return ("WORLD_SLASH", "RIGHT")

        if roll < 0.48:
            return ("GOLD", "RIGHT")
        return ("BLUE", preferred_arm)

    def _update_resistances(self, token: str) -> None:
        if token in self.move_resistance:
            prev = self.move_resistance[token]
            new_val = min(self.max_res, prev + self.res_gain)
            self.move_resistance[token] = new_val

            milestone = int(new_val / config.ADAPTATION_MILESTONE_STEP)
            if milestone > self._move_milestones_hit[token]:
                self._move_milestones_hit[token] = milestone
                move_label = config.MOVE_NAMES.get(token, token)
                pct = int(round(new_val * 100))
                msg = (
                    f"WHEEL SPIN: IMMUNE TO {move_label}!"
                    if new_val >= 0.999
                    else f"WHEEL SPIN: ADAPTED TO {move_label} ({pct}%)"
                )
                self.wheel_spins = min(config.TOTAL_ADAPTATION_SPINS, self.wheel_spins + 1)
                self.adaptation_log.append((self._elapsed_time, move_label, pct))
                self._pending_spins.append(WheelSpinEvent(banner_text=msg, reason="resistance"))

        if token in ("L", "H_L"):
            self.left_hits += 1
        elif token in ("R", "H_R"):
            self.right_hits += 1

        total_hand_hits = self.left_hits + self.right_hits
        if total_hand_hits >= 5:
            side, ratio = self.get_hand_bias()
            if (
                ratio >= config.HAND_BIAS_THRESHOLD
                and side in ("LEFT", "RIGHT")
                and self._adapted_hand != side
            ):
                self._adapted_hand = side
                self._pending_spins.append(
                    WheelSpinEvent(
                        banner_text=f"WHEEL SPIN: ADAPTED TO {side} HAND BIAS",
                        reason="handedness",
                    )
                )
