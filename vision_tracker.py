"""Threaded OpenCV + MediaPipe Pose tracker and kinematic strike classifier."""

from __future__ import annotations

import math
import os
import sys
import threading
import time
import urllib.request
from collections import deque
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

import cv2
import numpy as np

import config

try:
    import mediapipe as mp
except ImportError:
    mp = None


TRACKED_LANDMARKS = (
    "nose",
    "left_shoulder",
    "right_shoulder",
    "left_elbow",
    "right_elbow",
    "left_wrist",
    "right_wrist",
    "left_hip",
    "right_hip",
    "left_knee",
    "right_knee",
    "left_foot",
    "right_foot",
)


@dataclass
class PoseSnapshot:
    """Thread-safe snapshot of the player's smoothed pose and state."""

    landmarks: Dict[str, Tuple[float, float]]
    is_guarding: bool
    is_crouching: bool
    lean_x: float
    left_elbow_angle: float
    right_elbow_angle: float
    pose_detected: bool
    camera_available: bool
    camera_initializing: bool
    status_message: str
    mini_frame_rgb: Optional[np.ndarray]
    purple_hold_progress: float = 0.0
    domain_hold_progress: float = 0.0
    both_hands_raised: bool = False
    move_z: float = 0.0
    landmarks_z: Dict[str, float] = field(default_factory=dict)


def _compute_angle_deg(
    a: Tuple[float, float],
    b: Tuple[float, float],
    c: Tuple[float, float],
) -> float:
    """Compute the 2D interior angle (degrees) at vertex b formed by a-b-c."""
    ba_x, ba_y = a[0] - b[0], a[1] - b[1]
    bc_x, bc_y = c[0] - b[0], c[1] - b[1]
    mag_ba = math.hypot(ba_x, ba_y)
    mag_bc = math.hypot(bc_x, bc_y)
    if mag_ba < 1e-6 or mag_bc < 1e-6:
        return 180.0
    cos_val = (ba_x * bc_x + ba_y * bc_y) / (mag_ba * mag_bc)
    cos_val = max(-1.0, min(1.0, cos_val))
    return math.degrees(math.acos(cos_val))


def _dist_2d(a: Tuple[float, float], b: Tuple[float, float]) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


class VisionTracker:
    """Runs webcam capture and MediaPipe Pose in a background daemon thread."""

    def __init__(self, camera_index: int = config.CAMERA_INDEX) -> None:
        self.camera_index = camera_index
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None

        self._camera_available = False
        self._camera_initializing = True
        self._status_message = "Initializing camera..."
        self._pose_detected = False

        self._smoothed: Dict[str, Tuple[float, float]] = {}
        self._smoothed_z: Dict[str, float] = {}
        self._prev_smoothed: Dict[str, Tuple[float, float]] = {}
        self._prev_time: float = time.perf_counter()

        # Calibration baselines (auto-set on first valid pose, resettable with R/P)
        self._baseline_nose_x: Optional[float] = None
        self._baseline_nose_y: Optional[float] = None
        self._baseline_torso_x: Optional[float] = None
        self._baseline_knee_y: Optional[float] = None
        self._move_z: float = 0.0
        self._baseline_shoulder_width: float = 0.22
        self._baseline_torso_height: float = 0.28
        self._prev_torso_mid_x: Optional[float] = None
        self._prev_nose_x: Optional[float] = None
        self._still_timer: float = 0.0
        self._calib_collecting: bool = False
        self._calib_samples: List[Dict[str, float]] = []
        self._calib_target_samples: int = 36
        self._calib_last_torso: Optional[Tuple[float, float]] = None
        self._calib_stable: bool = False

        # Kinematic history for strike detection
        self._left_angle_hist: deque[Tuple[float, float]] = deque(maxlen=20)
        self._right_angle_hist: deque[Tuple[float, float]] = deque(maxlen=20)
        self._left_wrist_hist: deque[Tuple[float, float, float]] = deque(maxlen=15)
        self._right_wrist_hist: deque[Tuple[float, float, float]] = deque(maxlen=15)

        self._last_strike_time: Dict[str, float] = {"left": 0.0, "right": 0.0}
        self._last_special_gesture_time: float = 0.0
        self._move_queue: deque[str] = deque()

        self._is_guarding = False
        self._is_crouching = False
        self._lean_x = 0.0
        self._left_elbow_angle = 150.0
        self._right_elbow_angle = 150.0
        self._mini_frame_rgb: Optional[np.ndarray] = None
        self._arm_span: float = 0.25
        self._seat_mode: bool = False
        self._purple_hold_timer: float = 0.0
        self._domain_hold_timer: float = 0.0
        self._both_hands_raised: bool = False

    def set_seat_mode(self, enabled: bool) -> None:
        """Toggle seated-play sensitivity for crouch, lean, and chest framing."""
        with self._lock:
            self._seat_mode = bool(enabled)

    def start(self) -> None:
        """Start the background capture and pose inference thread."""
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._run_loop,
            name="VisionTrackerThread",
            daemon=True,
        )
        self._thread.start()

    def stop(self) -> None:
        """Signal the background thread to stop and wait briefly."""
        self._stop_event.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=1.5)

    def begin_body_mark(self) -> None:
        with self._lock:
            self._calib_collecting = True
            self._calib_samples.clear()
            self._calib_last_torso = None
            self._calib_stable = False
            self._lean_x = 0.0
            self._is_crouching = False

    def get_body_mark_progress(self) -> Dict[str, Any]:
        with self._lock:
            count = len(self._calib_samples)
            return {
                "active": self._calib_collecting,
                "sample_count": count,
                "target_samples": self._calib_target_samples,
                "progress": min(1.0, count / max(1, self._calib_target_samples)),
                "pose_detected": self._pose_detected,
                "stable": self._calib_stable,
                "shoulder_width": self._baseline_shoulder_width,
            }

    def finalize_body_mark(self) -> None:
        with self._lock:
            self._calib_collecting = False
            if len(self._calib_samples) >= 3:
                def _med(key: str) -> float:
                    vals = sorted(s[key] for s in self._calib_samples)
                    mid = len(vals) // 2
                    return vals[mid] if len(vals) % 2 else 0.5 * (vals[mid - 1] + vals[mid])

                self._baseline_nose_x = _med("nose_x")
                self._baseline_nose_y = _med("nose_y")
                self._baseline_torso_x = _med("torso_x")
                self._baseline_shoulder_width = max(0.10, _med("shoulder_w"))
                th = _med("torso_h")
                if th > 0.08:
                    self._baseline_torso_height = th
                arm_s = _med("arm_span")
                if arm_s > 0.10:
                    self._arm_span = arm_s
            else:
                if "nose" in self._smoothed:
                    self._baseline_nose_x = self._smoothed["nose"][0]
                    self._baseline_nose_y = self._smoothed["nose"][1]
                if "left_shoulder" in self._smoothed and "right_shoulder" in self._smoothed:
                    self._baseline_torso_x = 0.5 * (self._smoothed["left_shoulder"][0] + self._smoothed["right_shoulder"][0])
                    sw = abs(self._smoothed["left_shoulder"][0] - self._smoothed["right_shoulder"][0])
                    if sw > 0.08:
                        self._baseline_shoulder_width = sw
            self._calib_samples.clear()
            self._is_crouching = False
            self._lean_x = 0.0
            self._left_wrist_hist.clear()
            self._right_wrist_hist.clear()

    def calibrate(self) -> None:
        """Reset standing/seated baseline to the current smoothed nose and torso center."""
        with self._lock:
            if "nose" in self._smoothed:
                self._baseline_nose_x = self._smoothed["nose"][0]
                self._baseline_nose_y = self._smoothed["nose"][1]
            else:
                self._baseline_nose_x = None
                self._baseline_nose_y = None
            if "left_shoulder" in self._smoothed and "right_shoulder" in self._smoothed:
                self._baseline_torso_x = 0.5 * (
                    self._smoothed["left_shoulder"][0]
                    + self._smoothed["right_shoulder"][0]
                )
                sw = abs(self._smoothed["left_shoulder"][0] - self._smoothed["right_shoulder"][0])
                if sw > 0.08:
                    self._baseline_shoulder_width = sw
            else:
                self._baseline_torso_x = None
            self._calib_collecting = False
            self._is_crouching = False
            self._lean_x = 0.0
            self._left_wrist_hist.clear()
            self._right_wrist_hist.clear()

    def get_baseline(self) -> Dict[str, Optional[float]]:
        with self._lock:
            return {
                "baseline_nose_x": self._baseline_nose_x,
                "baseline_nose_y": self._baseline_nose_y,
                "baseline_torso_x": self._baseline_torso_x,
                "shoulder_width": self._baseline_shoulder_width,
                "torso_height": self._baseline_torso_height,
                "arm_span": self._arm_span,
            }

    def set_baseline(
        self,
        nose_y: Optional[float],
        torso_x: Optional[float],
        arm_span: Optional[float] = None,
        shoulder_width: Optional[float] = None,
        torso_height: Optional[float] = None,
        nose_x: Optional[float] = None,
    ) -> None:
        with self._lock:
            if nose_x is not None:
                self._baseline_nose_x = float(nose_x)
            if nose_y is not None:
                self._baseline_nose_y = float(nose_y)
            if torso_x is not None:
                self._baseline_torso_x = float(torso_x)
            if arm_span is not None and arm_span > 0.10:
                self._arm_span = float(arm_span)
            if shoulder_width is not None and shoulder_width > 0.08:
                self._baseline_shoulder_width = float(shoulder_width)
            if torso_height is not None and torso_height > 0.08:
                self._baseline_torso_height = float(torso_height)

    def pop_moves(self) -> List[str]:
        """Pop all newly detected move tokens since the last frame."""
        with self._lock:
            moves = list(self._move_queue)
            self._move_queue.clear()
            return moves

    def get_snapshot(self) -> PoseSnapshot:
        """Return a thread-safe copy of the latest pose state."""
        with self._lock:
            return PoseSnapshot(
                landmarks=dict(self._smoothed),
                is_guarding=self._is_guarding,
                is_crouching=self._is_crouching,
                lean_x=self._lean_x,
                left_elbow_angle=self._left_elbow_angle,
                right_elbow_angle=self._right_elbow_angle,
                pose_detected=self._pose_detected,
                camera_available=self._camera_available,
                camera_initializing=self._camera_initializing,
                status_message=self._status_message,
                mini_frame_rgb=(
                    self._mini_frame_rgb.copy()
                    if self._mini_frame_rgb is not None
                    else None
                ),
                purple_hold_progress=min(1.0, self._purple_hold_timer / config.GESTURE_HOLD_TIME),
                domain_hold_progress=min(1.0, self._domain_hold_timer / config.GESTURE_HOLD_TIME),
                both_hands_raised=self._both_hands_raised,
                move_z=self._move_z,
                landmarks_z=dict(self._smoothed_z),
            )

    def _open_working_camera(self) -> Tuple[Optional[cv2.VideoCapture], int]:
        """Probe common camera indices and backends to find a working webcam."""
        indices: List[int] = []
        for idx in (self.camera_index, 0, 1, 2):
            if idx not in indices:
                indices.append(idx)

        if sys.platform.startswith("win"):
            backends = (cv2.CAP_DSHOW, cv2.CAP_MSMF, cv2.CAP_ANY)
        else:
            backends = (cv2.CAP_ANY,)

        for idx in indices:
            for backend in backends:
                if self._stop_event.is_set():
                    return None, -1
                cap = cv2.VideoCapture(idx, backend)
                if cap is not None and cap.isOpened():
                    cap.set(cv2.CAP_PROP_FRAME_WIDTH, config.CAMERA_WIDTH)
                    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, config.CAMERA_HEIGHT)
                    ok, frame = cap.read()
                    if ok and frame is not None:
                        return cap, idx
                if cap is not None:
                    cap.release()
        return None, -1

    def _get_tasks_model_path(self) -> Optional[str]:
        """Ensure pose_landmarker_lite.task exists locally for MediaPipe Tasks API."""
        model_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".models")
        model_path = os.path.join(model_dir, "pose_landmarker_lite.task")
        if os.path.isfile(model_path):
            return model_path
        os.makedirs(model_dir, exist_ok=True)
        url = (
            "https://storage.googleapis.com/mediapipe-models/"
            "pose_landmarker/pose_landmarker_lite/float16/1/pose_landmarker_lite.task"
        )
        try:
            urllib.request.urlretrieve(url, model_path)
            return model_path
        except Exception:
            return None

    def _run_loop(self) -> None:
        if mp is None:
            with self._lock:
                self._camera_available = False
                self._camera_initializing = False
                self._status_message = (
                    "MediaPipe not installed (pip install mediapipe); Keyboard Mode."
                )
            return

        use_solutions = hasattr(mp, "solutions") and hasattr(mp.solutions, "pose")
        use_tasks = False
        model_path: Optional[str] = None

        if not use_solutions:
            try:
                from mediapipe.tasks import python as mp_tasks
                from mediapipe.tasks.python import vision as mp_vision
                use_tasks = hasattr(mp_vision, "PoseLandmarker")
            except ImportError:
                use_tasks = False

            if not use_tasks:
                with self._lock:
                    self._camera_available = False
                    self._camera_initializing = False
                    self._status_message = (
                        "MediaPipe Pose unavailable; using Keyboard Mode."
                    )
                return

            model_path = self._get_tasks_model_path()
            if model_path is None:
                with self._lock:
                    self._camera_available = False
                    self._camera_initializing = False
                    self._status_message = (
                        "Failed to download PoseLandmarker model; Keyboard Mode."
                    )
                return

        cap, active_idx = self._open_working_camera()
        if cap is None:
            with self._lock:
                self._camera_available = False
                self._camera_initializing = False
                self._status_message = (
                    "No webcam detected (checked indices 0-2); Keyboard Mode active."
                )
            return

        landmark_indices = {
            "nose": 0,
            "left_shoulder": 11,
            "right_shoulder": 12,
            "left_elbow": 13,
            "right_elbow": 14,
            "left_wrist": 15,
            "right_wrist": 16,
            "left_hip": 23,
            "right_hip": 24,
        }

        with self._lock:
            self._camera_available = True
            self._camera_initializing = False
            api_tag = "Solutions" if use_solutions else "Tasks"
            self._status_message = f"Webcam #{active_idx} active (MediaPipe {api_tag})"

        if use_solutions:
            pose = mp.solutions.pose.Pose(
                static_image_mode=False,
                model_complexity=0,
                smooth_landmarks=False,
                min_detection_confidence=0.5,
                min_tracking_confidence=0.5,
            )
        else:
            from mediapipe.tasks import python as mp_tasks
            from mediapipe.tasks.python import vision as mp_vision

            options = mp_vision.PoseLandmarkerOptions(
                base_options=mp_tasks.BaseOptions(model_asset_path=model_path),
                running_mode=mp_vision.RunningMode.VIDEO,
                num_poses=1,
                min_pose_detection_confidence=0.5,
                min_tracking_confidence=0.5,
            )
            pose = mp_vision.PoseLandmarker.create_from_options(options)

        start_ms = time.perf_counter()
        try:
            while not self._stop_event.is_set():
                ok, frame = cap.read()
                if not ok or frame is None:
                    time.sleep(0.02)
                    continue

                now = time.perf_counter()
                rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)

                # Mirror the preview frame horizontally for natural shadowboxing
                preview = cv2.flip(rgb, 1)
                preview_small = cv2.resize(preview, (240, 160))

                lms_list = None
                if use_solutions:
                    results = pose.process(rgb)
                    if results.pose_landmarks:
                        lms_list = results.pose_landmarks.landmark
                else:
                    mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
                    ts_ms = int((now - start_ms) * 1000)
                    results = pose.detect_for_video(mp_image, ts_ms)
                    if results.pose_landmarks:
                        lms_list = results.pose_landmarks[0]

                if lms_list:
                    raw: Dict[str, Tuple[float, float]] = {}
                    raw_z: Dict[str, float] = {}
                    for name, lm_id in landmark_indices.items():
                        lm = lms_list[lm_id]
                        vis = getattr(lm, "visibility", 1.0)
                        if vis is None or vis >= config.MIN_VISIBILITY:
                            # Mirror X so physical left appears on screen left
                            raw[name] = (1.0 - lm.x, lm.y)
                            raw_z[name] = float(getattr(lm, "z", 0.0))

                    self._process_landmarks(raw, raw_z, now, preview_small)
                else:
                    with self._lock:
                        self._pose_detected = False
                        self._mini_frame_rgb = preview_small
        finally:
            pose.close()
            cap.release()

    def _process_landmarks(
        self,
        raw: Dict[str, Tuple[float, float]],
        raw_z: Dict[str, float],
        now: float,
        preview_small: np.ndarray,
    ) -> None:
        with self._lock:
            self._prev_smoothed = dict(self._smoothed)
            filtered_raw = dict(raw)
            for l_key, r_key in (("left_wrist", "right_wrist"), ("left_elbow", "right_elbow")):
                c_l, c_r = filtered_raw.get(l_key), filtered_raw.get(r_key)
                p_l, p_r = self._smoothed.get(l_key), self._smoothed.get(r_key)
                if c_l and c_r and p_l and p_r and math.hypot(p_l[0] - p_r[0], p_l[1] - p_r[1]) > 0.12:
                    same_cost = math.hypot(c_l[0] - p_l[0], c_l[1] - p_l[1]) + math.hypot(c_r[0] - p_r[0], c_r[1] - p_r[1])
                    swap_cost = math.hypot(c_l[0] - p_r[0], c_l[1] - p_r[1]) + math.hypot(c_r[0] - p_l[0], c_r[1] - p_l[1])
                    if swap_cost < same_cost * 0.65:
                        filtered_raw.pop(l_key, None)
                        filtered_raw.pop(r_key, None)
                        continue
                if c_l and p_l and p_r and math.hypot(c_l[0] - p_r[0], c_l[1] - p_r[1]) < 0.045:
                    filtered_raw.pop(l_key, None)
                if c_r and p_l and p_r and math.hypot(c_r[0] - p_l[0], c_r[1] - p_l[1]) < 0.045:
                    filtered_raw.pop(r_key, None)

            for name, pt in filtered_raw.items():
                if name in self._smoothed:
                    px, py = self._smoothed[name]
                    # Velocity-adaptive EMA: fast response (<50ms) on strikes, smooth when idle
                    delta = math.hypot(pt[0] - px, pt[1] - py)
                    alpha = 0.78 if ("wrist" in name and delta > 0.032) else config.EMA_ALPHA
                    self._smoothed[name] = (
                        alpha * pt[0] + (1.0 - alpha) * px,
                        alpha * pt[1] + (1.0 - alpha) * py,
                    )
                else:
                    self._smoothed[name] = pt

            for name, z_val in raw_z.items():
                if name in self._smoothed_z:
                    self._smoothed_z[name] = alpha * z_val + (1.0 - alpha) * self._smoothed_z[name]
                else:
                    self._smoothed_z[name] = z_val

            required = (
                "nose",
                "left_shoulder",
                "right_shoulder",
                "left_elbow",
                "right_elbow",
                "left_wrist",
                "right_wrist",
            )
            has_core = all(k in self._smoothed for k in required)
            self._pose_detected = has_core

            if has_core:
                self._update_kinematics(now)
                self._draw_skeleton_overlay(preview_small)

            self._mini_frame_rgb = preview_small
            self._prev_time = now

    def _update_kinematics(self, now: float) -> None:
        sm = self._smoothed
        dt = max(1e-3, now - self._prev_time)

        nose = sm["nose"]
        l_sh, r_sh = sm["left_shoulder"], sm["right_shoulder"]
        l_el, r_el = sm["left_elbow"], sm["right_elbow"]
        l_wr, r_wr = sm["left_wrist"], sm["right_wrist"]

        torso_mid_x = 0.5 * (l_sh[0] + r_sh[0])
        shoulder_y = 0.5 * (l_sh[1] + r_sh[1])
        shoulder_w = max(0.08, abs(l_sh[0] - r_sh[0]))
        cur_span = max(_dist_2d(l_sh, l_wr), _dist_2d(r_sh, r_wr))
        if "left_hip" in sm and "right_hip" in sm:
            hip_y = 0.5 * (sm["left_hip"][1] + sm["right_hip"][1])
        else:
            hip_y = shoulder_y + 0.28
        torso_h = max(0.10, hip_y - shoulder_y)
        knee_y = 0.5 * (sm["left_knee"][1] + sm["right_knee"][1]) if ("left_knee" in sm and "right_knee" in sm) else None

        if self._calib_collecting:
            prev = self._calib_last_torso
            delta = math.hypot(torso_mid_x - prev[0], nose[1] - prev[1]) if prev is not None else 0.0
            self._calib_last_torso = (torso_mid_x, nose[1])
            if delta < 0.012:
                self._calib_stable = True
                self._calib_samples.append({
                    "nose_x": nose[0],
                    "nose_y": nose[1],
                    "torso_x": torso_mid_x,
                    "shoulder_w": shoulder_w,
                    "torso_h": torso_h,
                    "knee_y": knee_y if knee_y is not None else -1.0,
                    "arm_span": cur_span,
                })
            else:
                self._calib_stable = False
            self._lean_x = 0.0
            self._move_z = 0.0
            self._is_crouching = False
            return

        if self._baseline_nose_x is None:
            self._baseline_nose_x = nose[0]
        if self._baseline_nose_y is None:
            self._baseline_nose_y = nose[1]
        if self._baseline_torso_x is None:
            self._baseline_torso_x = torso_mid_x
        if self._baseline_knee_y is None and knee_y is not None:
            self._baseline_knee_y = knee_y

        torso_vel = abs(torso_mid_x - self._prev_torso_mid_x) / dt if self._prev_torso_mid_x is not None else 0.0
        nose_vel = abs(nose[0] - self._prev_nose_x) / dt if self._prev_nose_x is not None else 0.0
        self._prev_torso_mid_x = torso_mid_x
        self._prev_nose_x = nose[0]
        if torso_vel < 0.025 and nose_vel < 0.028:
            self._still_timer += dt
        else:
            self._still_timer = 0.0

        sw = max(0.15, self._baseline_shoulder_width)
        crouch_thresh = max(0.05, sw * 0.36 * (0.70 if self._seat_mode else 1.0))
        self._is_crouching = (nose[1] - self._baseline_nose_y) > crouch_thresh

        torso_shift = torso_mid_x - self._baseline_torso_x
        head_shift = (nose[0] - self._baseline_nose_x) * (1.0 if self._seat_mode else 0.85)
        primary_shift = head_shift if abs(head_shift) > abs(torso_shift) else torso_shift
        norm_lean = primary_shift / sw
        deadzone = 0.16 if self._seat_mode else 0.18
        if abs(norm_lean) <= deadzone:
            target_lean = 0.0
            if abs(norm_lean) < deadzone * 0.45:
                self._baseline_torso_x = 0.994 * self._baseline_torso_x + 0.006 * torso_mid_x
                self._baseline_nose_x = 0.994 * self._baseline_nose_x + 0.006 * nose[0]
        elif self._still_timer >= 2.8:
            k = 1.0 - math.exp(-3.5 * dt)
            self._baseline_torso_x += (torso_mid_x - self._baseline_torso_x) * k
            self._baseline_nose_x += (nose[0] - self._baseline_nose_x) * k
            target_lean = 0.0
        else:
            sign = 1.0 if norm_lean > 0 else -1.0
            excess = abs(norm_lean) - deadzone
            rng = 0.28 if self._seat_mode else 0.35
            target_lean = sign * min(1.0, excess / rng)

        if target_lean == 0.0:
            self._lean_x = 0.0 if abs(self._lean_x) < 0.06 else self._lean_x * 0.55
        else:
            self._lean_x = self._lean_x * 0.55 + target_lean * 0.45

        target_move_z = 0.0
        if not self._seat_mode and self._still_timer < 1.2:
            if "left_knee" in sm and "right_knee" in sm and self._baseline_knee_y is not None:
                min_knee_y = min(sm["left_knee"][1], sm["right_knee"][1])
                if (self._baseline_knee_y - min_knee_y) > sw * 0.26:
                    target_move_z = 0.85
            w_ratio = (shoulder_w - self._baseline_shoulder_width) / sw
            h_ratio = (torso_h - self._baseline_torso_height) / max(0.14, self._baseline_torso_height)
            if w_ratio > 0.20 and h_ratio > 0.14:
                target_move_z = max(target_move_z, min(1.0, (w_ratio - 0.20) / 0.25))
            elif w_ratio < -0.24 and h_ratio < -0.18:
                target_move_z = -min(1.0, (abs(w_ratio) - 0.24) / 0.25)
        elif self._still_timer >= 1.5:
            k = 1.0 - math.exp(-2.5 * dt)
            self._baseline_shoulder_width += (max(0.10, shoulder_w) - self._baseline_shoulder_width) * k
            self._baseline_torso_height += (torso_h - self._baseline_torso_height) * k
            if knee_y is not None and self._baseline_knee_y is not None:
                self._baseline_knee_y += (knee_y - self._baseline_knee_y) * k
            target_move_z = 0.0
        self._move_z = (0.0 if abs(self._move_z) < 0.05 else self._move_z * 0.55) if target_move_z == 0.0 else (self._move_z * 0.5 + target_move_z * 0.5)

        # High Guard: both wrists held steady near the nose
        near_nose = (
            _dist_2d(l_wr, nose) < config.GUARD_NOSE_DIST
            and _dist_2d(r_wr, nose) < config.GUARD_NOSE_DIST
        )
        self._is_guarding = near_nose

        # Elbow angles
        l_angle = _compute_angle_deg(l_sh, l_el, l_wr)
        r_angle = _compute_angle_deg(r_sh, r_el, r_wr)
        self._left_elbow_angle = l_angle
        self._right_elbow_angle = r_angle

        self._left_angle_hist.append((now, l_angle))
        self._right_angle_hist.append((now, r_angle))
        self._left_wrist_hist.append((now, l_wr[0], l_wr[1]))
        self._right_wrist_hist.append((now, r_wr[0], r_wr[1]))

        # Track player arm-span scale for distance-adaptive thresholds
        cur_span = max(_dist_2d(l_sh, l_wr), _dist_2d(r_sh, r_wr))
        if cur_span > 0.10:
            self._arm_span = 0.92 * self._arm_span + 0.08 * cur_span

        # Hold Gesture 1 (0.8s): Hollow Purple — ONLY ONE arm lifted up above nose/head
        l_raised = l_wr[1] < nose[1] - 0.05
        r_raised = r_wr[1] < nose[1] - 0.05
        one_arm_raised = (l_raised != r_raised)
        if one_arm_raised and not self._is_guarding:
            self._purple_hold_timer += dt
            if self._purple_hold_timer >= config.GESTURE_HOLD_TIME:
                self._purple_hold_timer = 0.0
                if now - self._last_special_gesture_time >= 1.5:
                    self._move_queue.append("PURPLE_HOLD")
                    self._last_special_gesture_time = now
        else:
            self._purple_hold_timer = max(0.0, self._purple_hold_timer - dt * 2.0)

        # Hold Gesture 2 (0.8s): Domain Expansion — BOTH arms lifted up above nose/head
        hands_raised_high = (
            l_raised
            and r_raised
            and _dist_2d(l_wr, r_wr) >= 0.12
        )
        self._both_hands_raised = l_wr[1] < nose[1] - 0.02 and r_wr[1] < nose[1] - 0.02
        if hands_raised_high:
            self._domain_hold_timer += dt
            if self._domain_hold_timer >= config.GESTURE_HOLD_TIME:
                self._domain_hold_timer = 0.0
                if now - self._last_special_gesture_time >= 1.5:
                    self._move_queue.append("DOMAIN_HOLD")
                    self._last_special_gesture_time = now
        else:
            self._domain_hold_timer = max(0.0, self._domain_hold_timer - dt * 2.0)

        if self._is_guarding:
            return

        # Quick rematch / overhead signal
        if (
            now - self._last_special_gesture_time >= 1.8
            and l_wr[1] < nose[1] - 0.14
            and r_wr[1] < nose[1] - 0.14
        ):
            self._move_queue.append("HANDS_UP")
            self._last_special_gesture_time = now
            return

        # Special Gesture 3: Horizontal Slash Sweep -> Cursed Cleave
        if now - self._last_special_gesture_time >= 0.90:
            span_scale = max(0.7, min(1.6, self._arm_span / 0.25))
            for ang, hist in ((l_angle, self._left_wrist_hist), (r_angle, self._right_wrist_hist)):
                if ang > 125.0 and len(hist) >= 3:
                    t0, x0, y0 = hist[-3]
                    t1, x1, y1 = hist[-1]
                    hdt = max(1e-3, t1 - t0)
                    vx = abs(x1 - x0) / hdt
                    vy = abs(y1 - y0) / hdt
                    if vx > 1.35 * span_scale and vy < 0.65 * vx:
                        self._move_queue.append("CLEAVE_GESTURE")
                        self._last_special_gesture_time = now
                        return

        # Special Gesture 2: Simultaneous double-arm extension -> Black Flash / Cleave
        if now - self._last_special_gesture_time >= 1.1:
            l_retracted = any(a < 95.0 for t, a in self._left_angle_hist if now - t <= 0.35)
            r_retracted = any(a < 95.0 for t, a in self._right_angle_hist if now - t <= 0.35)
            if (
                l_retracted
                and r_retracted
                and l_angle > config.JAB_ANGLE_EXTENDED
                and r_angle > config.JAB_ANGLE_EXTENDED
            ):
                self._move_queue.append("DOUBLE_THRUST")
                self._last_special_gesture_time = now
                self._last_strike_time["left"] = now
                self._last_strike_time["right"] = now
                return

        # Classify left and right arm strikes
        self._classify_arm(
            side="left",
            now=now,
            dt=dt,
            angle=l_angle,
            angle_hist=self._left_angle_hist,
            wrist=l_wr,
            wrist_hist=self._left_wrist_hist,
            torso_mid_x=torso_mid_x,
            shoulder_y=shoulder_y,
            nose_y=nose[1],
            jab_token="L",
            hook_token="H_L",
        )
        self._classify_arm(
            side="right",
            now=now,
            dt=dt,
            angle=r_angle,
            angle_hist=self._right_angle_hist,
            wrist=r_wr,
            wrist_hist=self._right_wrist_hist,
            torso_mid_x=torso_mid_x,
            shoulder_y=shoulder_y,
            nose_y=nose[1],
            jab_token="R",
            hook_token="H_R",
        )

    def _classify_arm(
        self,
        side: str,
        now: float,
        dt: float,
        angle: float,
        angle_hist: deque[Tuple[float, float]],
        wrist: Tuple[float, float],
        wrist_hist: deque[Tuple[float, float, float]],
        torso_mid_x: float,
        shoulder_y: float,
        nose_y: float,
        jab_token: str,
        hook_token: str,
    ) -> None:
        if now - self._last_strike_time[side] < config.STRIKE_COOLDOWN:
            return
        if len(wrist_hist) < 2:
            return

        # Use 2-frame (~66ms) window for <100ms trigger latency
        idx_back = max(0, len(wrist_hist) - 2)
        if idx_back > 0 and (now - wrist_hist[idx_back][0]) < 0.025:
            idx_back = max(0, len(wrist_hist) - 3)
        prev_t, prev_x, prev_y = wrist_hist[idx_back]
        step_dt = max(1e-3, now - prev_t)
        vx = (wrist[0] - prev_x) / step_dt
        vy = (wrist[1] - prev_y) / step_dt
        speed = math.hypot(vx, vy)
        span_scale = max(0.16, self._arm_span) / 0.25

        # Z-depth forward punch check (handles punches aimed straight at the camera lens)
        wr_key = f"{side}_wrist"
        sh_key = f"{side}_shoulder"
        z_thrust = (
            wr_key in self._smoothed_z
            and sh_key in self._smoothed_z
            and (self._smoothed_z[wr_key] - self._smoothed_z[sh_key]) < -0.18
        )

        # 1. Uppercut: sharp upward (-dy) acceleration from chest past chin/nose
        recent_low_y = max(y for t, _, y in wrist_hist if now - t <= 0.30)
        if (
            vy < config.UPPERCUT_MIN_VY * span_scale
            and recent_low_y > shoulder_y - 0.03
            and wrist[1] < nose_y + 0.11
        ):
            self._move_queue.append("U")
            self._last_strike_time[side] = now
            return

        # 2. Jab / Cross: rapid elbow opening (<100ms) or Z-thrust toward lens
        recent_angles = [a for t, a in angle_hist if now - t <= 0.28]
        was_retracted = any(a < config.JAB_ANGLE_RETRACTED for a in recent_angles)
        angle_delta = (angle - min(recent_angles)) if recent_angles else 0.0
        if was_retracted and angle_delta >= 22.0 and (
            (angle > config.JAB_ANGLE_EXTENDED and speed > config.JAB_MIN_VELOCITY * span_scale)
            or (z_thrust and angle > 112.0)
        ):
            self._move_queue.append(jab_token)
            self._last_strike_time[side] = now
            return

        # 3. Hook: bent elbow (55-132 deg) sweeping across or rapidly inward toward torso midline
        if config.HOOK_ANGLE_MIN <= angle <= config.HOOK_ANGLE_MAX:
            recent_xs = [x for t, x, _ in wrist_hist if now - t <= 0.16]
            if recent_xs and abs(vx) > config.HOOK_MIN_VX * span_scale:
                crossed_midline = (
                    (min(recent_xs) < torso_mid_x < wrist[0])
                    or (max(recent_xs) > torso_mid_x > wrist[0])
                )
                inward_sweep = (
                    abs(wrist[0] - torso_mid_x) < abs(recent_xs[0] - torso_mid_x) - 0.06 * span_scale
                )
                if crossed_midline or inward_sweep:
                    self._move_queue.append(hook_token)
                    self._last_strike_time[side] = now

    def _draw_skeleton_overlay(self, frame_rgb: np.ndarray) -> None:
        """Draw joints and bones onto the 240x160 mini-feed preview."""
        h, w, _ = frame_rgb.shape
        sm = self._smoothed

        def to_px(pt: Tuple[float, float]) -> Tuple[int, int]:
            return int(pt[0] * w), int(pt[1] * h)

        connections = (
            ("left_shoulder", "right_shoulder"),
            ("left_shoulder", "left_elbow"),
            ("left_elbow", "left_wrist"),
            ("right_shoulder", "right_elbow"),
            ("right_elbow", "right_wrist"),
            ("left_shoulder", "left_hip"),
            ("right_shoulder", "right_hip"),
            ("left_hip", "right_hip"),
        )
        for a, b in connections:
            if a in sm and b in sm:
                cv2.line(frame_rgb, to_px(sm[a]), to_px(sm[b]), (0, 220, 255), 2)

        for name, pt in sm.items():
            color = (255, 210, 60) if "wrist" in name else (0, 255, 200)
            cv2.circle(frame_rgb, to_px(pt), 3, color, -1)
