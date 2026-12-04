"""Procedural NumPy + pygame.sndarray sound synthesizer (zero external assets)."""

from __future__ import annotations

from typing import Dict, Optional

import numpy as np
import pygame


class SoundSynth:
    """Generates and plays procedural sound effects using NumPy waveforms."""

    SAMPLE_RATE = 44100

    def __init__(self) -> None:
        self.enabled = False
        self._channels = 2
        self._sounds: Dict[str, pygame.mixer.Sound] = {}

        try:
            if not pygame.mixer.get_init():
                pygame.mixer.init(
                    frequency=self.SAMPLE_RATE,
                    size=-16,
                    channels=2,
                    buffer=512,
                )
            init_info = pygame.mixer.get_init()
            if init_info is not None:
                self._channels = init_info[2]
                self.enabled = True
                self._build_all_sounds()
        except pygame.error:
            self.enabled = False

    def play(self, name: str) -> None:
        """Play a synthesized sound effect by name if audio is available."""
        if not self.enabled:
            return
        snd = self._sounds.get(name)
        if snd is not None:
            snd.play()

    def _to_sound(self, mono: np.ndarray, volume: float = 0.55) -> pygame.mixer.Sound:
        clipped = np.clip(mono * volume, -1.0, 1.0)
        pcm16 = (clipped * 32767.0).astype(np.int16)
        if self._channels == 2:
            stereo = np.column_stack((pcm16, pcm16))
            return pygame.sndarray.make_sound(np.ascontiguousarray(stereo))
        return pygame.sndarray.make_sound(np.ascontiguousarray(pcm16))

    def _build_all_sounds(self) -> None:
        rng = np.random.default_rng(42)

        # 1. Light punch (jab / cross)
        t = np.linspace(0, 0.14, int(self.SAMPLE_RATE * 0.14), endpoint=False)
        freq = 160.0 * np.exp(-18.0 * t) + 45.0
        body = np.sin(2.0 * np.pi * np.cumsum(freq) / self.SAMPLE_RATE)
        snap = rng.uniform(-1.0, 1.0, size=t.shape) * np.exp(-35.0 * t)
        env = np.exp(-20.0 * t)
        self._sounds["punch_light"] = self._to_sound((0.75 * body + 0.35 * snap) * env, 0.55)

        # 2. Heavy punch (hook / uppercut)
        t = np.linspace(0, 0.22, int(self.SAMPLE_RATE * 0.22), endpoint=False)
        freq = 140.0 * np.exp(-14.0 * t) + 38.0
        body = np.sin(2.0 * np.pi * np.cumsum(freq) / self.SAMPLE_RATE)
        snap = rng.uniform(-1.0, 1.0, size=t.shape) * np.exp(-26.0 * t)
        env = np.exp(-13.0 * t)
        self._sounds["punch_heavy"] = self._to_sound((0.85 * body + 0.45 * snap) * env, 0.65)

        # 3. Combo finisher (Black Flash / Rising Dragon impact)
        t = np.linspace(0, 0.42, int(self.SAMPLE_RATE * 0.42), endpoint=False)
        sub = np.sin(2.0 * np.pi * (95.0 * np.exp(-6.0 * t) + 36.0) * t)
        ring = 0.4 * np.sin(2.0 * np.pi * 440.0 * t) + 0.25 * np.sin(2.0 * np.pi * 660.0 * t)
        crack = rng.uniform(-1.0, 1.0, size=t.shape) * np.exp(-22.0 * t)
        env = np.exp(-6.5 * t)
        self._sounds["combo_finisher"] = self._to_sound(
            (0.75 * sub + 0.35 * ring + 0.35 * crack) * env, 0.70
        )

        # 4. Metallic Parry clang
        t = np.linspace(0, 0.30, int(self.SAMPLE_RATE * 0.30), endpoint=False)
        clang = (
            0.5 * np.sin(2.0 * np.pi * 780.0 * t)
            + 0.35 * np.sin(2.0 * np.pi * 1190.0 * t)
            + 0.25 * np.sin(2.0 * np.pi * 1840.0 * t)
        )
        env = np.exp(-11.0 * t)
        self._sounds["parry"] = self._to_sound(clang * env, 0.55)

        # 5. Mahoraga Wheel Spin (deep low-frequency chime + ominous resonance)
        t = np.linspace(0, 0.65, int(self.SAMPLE_RATE * 0.65), endpoint=False)
        attack = np.minimum(1.0, t / 0.025)
        chime = (
            0.65 * np.sin(2.0 * np.pi * 110.0 * t)
            + 0.40 * np.sin(2.0 * np.pi * 165.0 * t)
            + 0.30 * np.sin(2.0 * np.pi * 220.0 * t)
            + 0.15 * np.sin(2.0 * np.pi * 330.0 * t)
        )
        env = attack * np.exp(-4.2 * t)
        self._sounds["wheel_spin"] = self._to_sound(chime * env, 0.70)

        # 6. Guard block (dampened thud)
        t = np.linspace(0, 0.12, int(self.SAMPLE_RATE * 0.12), endpoint=False)
        thud = np.sin(2.0 * np.pi * 90.0 * t) * np.exp(-24.0 * t)
        self._sounds["guard_block"] = self._to_sound(thud, 0.45)

        # 7. Overhead Slam Warning
        t = np.linspace(0, 0.28, int(self.SAMPLE_RATE * 0.28), endpoint=False)
        sweep = np.sin(2.0 * np.pi * np.cumsum(320.0 + 420.0 * t) / self.SAMPLE_RATE)
        env = np.exp(-5.0 * t)
        self._sounds["slam_warning"] = self._to_sound(sweep * env, 0.50)

        # 8. Overhead Slam Impact
        t = np.linspace(0, 0.45, int(self.SAMPLE_RATE * 0.45), endpoint=False)
        boom = np.sin(2.0 * np.pi * (80.0 * np.exp(-5.0 * t) + 30.0) * t)
        noise = rng.uniform(-1.0, 1.0, size=t.shape) * np.exp(-12.0 * t)
        self._sounds["slam_hit"] = self._to_sound((0.8 * boom + 0.4 * noise) * np.exp(-5.5 * t), 0.72)

        # 9. Slip / Duck / Dash Whoosh
        t = np.linspace(0, 0.18, int(self.SAMPLE_RATE * 0.18), endpoint=False)
        air = rng.uniform(-1.0, 1.0, size=t.shape) * np.sin(np.pi * t / 0.18)
        tone = 0.35 * np.sin(2.0 * np.pi * (240.0 + 380.0 * t) * t)
        whoosh = self._to_sound((0.65 * air + tone) * np.exp(-8.0 * t), 0.42)
        self._sounds["dodge_whoosh"] = whoosh
        self._sounds["dash"] = whoosh

        # 10. Hollow Purple Charge Hum
        t = np.linspace(0, 0.35, int(self.SAMPLE_RATE * 0.35), endpoint=False)
        hum = 0.55 * np.sin(2.0 * np.pi * (140.0 + 260.0 * t) * t) + 0.3 * np.sin(2.0 * np.pi * 420.0 * t)
        self._sounds["purple_charge"] = self._to_sound(hum * np.sin(np.pi * t / 0.35), 0.40)

        # 11. Mimic Combo Warning Chime
        t = np.linspace(0, 0.24, int(self.SAMPLE_RATE * 0.24), endpoint=False)
        mimic = 0.5 * np.sin(2.0 * np.pi * 520.0 * t) + 0.4 * np.sin(2.0 * np.pi * 780.0 * t)
        self._sounds["mimic_chime"] = self._to_sound(mimic * np.exp(-10.0 * t), 0.45)
