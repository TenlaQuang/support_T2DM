"""
Offline & Verification Pose Analyzer for Diabetes AI Self-Management Platform (P9.2).
Mirrors frontend/src/utils/poseEngine.ts for deterministic unit testing and offline video evaluation.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Dict, List, Literal, Optional, Sequence, Tuple

ExerciseCode = Literal["mini_squat", "calf_raise", "arm_raise", "marching_in_place"]
ExercisePhase = Literal["ready", "active", "paused_low_visibility"]

LM = {
    "LEFT_SHOULDER": 11,
    "RIGHT_SHOULDER": 12,
    "LEFT_ELBOW": 13,
    "RIGHT_ELBOW": 14,
    "LEFT_WRIST": 15,
    "RIGHT_WRIST": 16,
    "LEFT_HIP": 23,
    "RIGHT_HIP": 24,
    "LEFT_KNEE": 25,
    "RIGHT_KNEE": 26,
    "LEFT_ANKLE": 27,
    "RIGHT_ANKLE": 28,
    "LEFT_HEEL": 29,
    "RIGHT_HEEL": 30,
    "LEFT_FOOT_INDEX": 31,
    "RIGHT_FOOT_INDEX": 32,
}


@dataclass
class Landmark:
    x: float
    y: float
    z: float = 0.0
    visibility: float = 1.0


@dataclass
class FrameEvaluation:
    phase: ExercisePhase
    rep_count: int
    valid_rep_count: int
    posture_score: float
    is_low_visibility: bool
    primary_metric: Optional[float]
    active_errors: List[str] = field(default_factory=list)


def calculate_joint_angle(
    a: Landmark, b: Landmark, c: Landmark, aspect_ratio: float = 1.0
) -> float:
    """Interior angle (degrees, 0..180) at vertex B formed by BA and BC (compensated for frame aspect ratio)."""
    ux, uy = (a.x - b.x) * aspect_ratio, a.y - b.y
    vx, vy = (c.x - b.x) * aspect_ratio, c.y - b.y
    mag_u = math.hypot(ux, uy)
    mag_v = math.hypot(vx, vy)
    if mag_u < 1e-6 or mag_v < 1e-6:
        return 180.0
    cos_theta = max(-1.0, min(1.0, (ux * vx + uy * vy) / (mag_u * mag_v)))
    return math.degrees(math.acos(cos_theta))


def calculate_trunk_lean_deg(
    shoulder: Landmark, hip: Landmark, aspect_ratio: float = 1.0
) -> float:
    """Trunk inclination relative to vertical axis (0 = upright), compensated for frame aspect ratio."""
    dx = abs(shoulder.x - hip.x) * aspect_ratio
    dy = abs(hip.y - shoulder.y)
    if dy < 1e-6:
        return 90.0
    return math.degrees(math.atan2(dx, dy))


class ExercisePoseAnalyzer:
    """Stateful rep counter & posture checker mirroring frontend PoseEngine."""

    def __init__(
        self,
        exercise_code: ExerciseCode,
        min_visibility: float = 0.55,
        aspect_ratio: float = 1.0,
    ):
        self.exercise_code = exercise_code
        self.min_visibility = min_visibility
        self.aspect_ratio = aspect_ratio if aspect_ratio > 0 else 1.0
        self.phase: ExercisePhase = "ready"
        self.rep_count = 0
        self.valid_rep_count = 0
        self._current_rep_has_error = False
        self.total_frames = 0
        self.low_vis_frames = 0
        self.valid_frames = 0
        self.good_posture_frames = 0
        self._calf_baseline_y: Optional[float] = None
        self._active_march_leg: Optional[str] = None
        self.error_counts: Dict[str, int] = {}

    def _posture_score(self) -> float:
        if self.rep_count > 0:
            rep_ratio = (self.valid_rep_count / self.rep_count) * 100.0
            frame_ratio = (
                (self.good_posture_frames / self.valid_frames) * 100.0
                if self.valid_frames > 0
                else rep_ratio
            )
            return round(max(0.0, min(100.0, rep_ratio * 0.7 + frame_ratio * 0.3)), 1)
        if self.valid_frames > 0:
            return round((self.good_posture_frames / self.valid_frames) * 100.0, 1)
        return 100.0

    def _record_error(self, code: str) -> None:
        self.error_counts[code] = self.error_counts.get(code, 0) + 1

    def process_frame(self, landmarks: Optional[Sequence[Landmark]]) -> FrameEvaluation:
        self.total_frames += 1
        if not landmarks or len(landmarks) < 33:
            self.low_vis_frames += 1
            self._record_error("NO_PERSON_DETECTED")
            return FrameEvaluation(
                phase="paused_low_visibility",
                rep_count=self.rep_count,
                valid_rep_count=self.valid_rep_count,
                posture_score=self._posture_score(),
                is_low_visibility=True,
                primary_metric=None,
                active_errors=["NO_PERSON_DETECTED"],
            )

        if self.exercise_code == "mini_squat":
            return self._analyze_squat(landmarks)
        if self.exercise_code == "arm_raise":
            return self._analyze_arm_raise(landmarks)
        if self.exercise_code == "marching_in_place":
            return self._analyze_marching(landmarks)
        return self._analyze_calf_raise(landmarks)

    def _pick_best_side(
        self, lms: Sequence[Landmark], left_idx: List[int], right_idx: List[int]
    ) -> Tuple[str, float]:
        l_min = min(lms[i].visibility for i in left_idx)
        r_min = min(lms[i].visibility for i in right_idx)
        return ("left", l_min) if l_min >= r_min else ("right", r_min)

    def _low_vis(self) -> FrameEvaluation:
        self.low_vis_frames += 1
        self._record_error("LOW_VISIBILITY")
        return FrameEvaluation(
            phase="paused_low_visibility",
            rep_count=self.rep_count,
            valid_rep_count=self.valid_rep_count,
            posture_score=self._posture_score(),
            is_low_visibility=True,
            primary_metric=None,
            active_errors=["LOW_VISIBILITY"],
        )

    def _analyze_squat(self, lms: Sequence[Landmark]) -> FrameEvaluation:
        side, min_vis = self._pick_best_side(
            lms,
            [LM["LEFT_SHOULDER"], LM["LEFT_HIP"], LM["LEFT_KNEE"], LM["LEFT_ANKLE"]],
            [LM["RIGHT_SHOULDER"], LM["RIGHT_HIP"], LM["RIGHT_KNEE"], LM["RIGHT_ANKLE"]],
        )
        if min_vis < self.min_visibility:
            return self._low_vis()

        s = lms[LM["LEFT_SHOULDER"] if side == "left" else LM["RIGHT_SHOULDER"]]
        h = lms[LM["LEFT_HIP"] if side == "left" else LM["RIGHT_HIP"]]
        k = lms[LM["LEFT_KNEE"] if side == "left" else LM["RIGHT_KNEE"]]
        a = lms[LM["LEFT_ANKLE"] if side == "left" else LM["RIGHT_ANKLE"]]

        knee_angle = calculate_joint_angle(h, k, a, self.aspect_ratio)
        trunk_lean = calculate_trunk_lean_deg(s, h, self.aspect_ratio)
        self.valid_frames += 1
        errors: List[str] = []

        if trunk_lean > 42.0:
            errors.append("TRUNK_LEAN_EXCESSIVE")
            self._record_error("TRUNK_LEAN_EXCESSIVE")
            self._current_rep_has_error = True

        if self.phase in ("ready", "paused_low_visibility"):
            if knee_angle <= 138.0:
                self.phase = "active"
        elif self.phase == "active":
            if knee_angle >= 156.0:
                self.rep_count += 1
                if not self._current_rep_has_error:
                    self.valid_rep_count += 1
                self.phase = "ready"
                self._current_rep_has_error = False

        if not errors:
            self.good_posture_frames += 1

        return FrameEvaluation(
            phase=self.phase,
            rep_count=self.rep_count,
            valid_rep_count=self.valid_rep_count,
            posture_score=self._posture_score(),
            is_low_visibility=False,
            primary_metric=round(knee_angle, 1),
            active_errors=errors,
        )

    def _analyze_arm_raise(self, lms: Sequence[Landmark]) -> FrameEvaluation:
        req = [
            LM["LEFT_SHOULDER"], LM["RIGHT_SHOULDER"],
            LM["LEFT_ELBOW"], LM["RIGHT_ELBOW"],
            LM["LEFT_HIP"], LM["RIGHT_HIP"],
        ]
        if min(lms[i].visibility for i in req) < self.min_visibility:
            return self._low_vis()

        la = calculate_joint_angle(
            lms[LM["LEFT_HIP"]], lms[LM["LEFT_SHOULDER"]], lms[LM["LEFT_ELBOW"]], self.aspect_ratio
        )
        ra = calculate_joint_angle(
            lms[LM["RIGHT_HIP"]], lms[LM["RIGHT_SHOULDER"]], lms[LM["RIGHT_ELBOW"]], self.aspect_ratio
        )
        avg = (la + ra) / 2.0
        self.valid_frames += 1
        errors: List[str] = []

        if abs(la - ra) > 25.0 and avg > 55.0:
            errors.append("SHOULDER_ASYMMETRY")
            self._record_error("SHOULDER_ASYMMETRY")
            self._current_rep_has_error = True

        if self.phase in ("ready", "paused_low_visibility"):
            if avg >= 85.0:
                self.phase = "active"
        elif self.phase == "active":
            if avg <= 42.0:
                self.rep_count += 1
                if not self._current_rep_has_error:
                    self.valid_rep_count += 1
                self.phase = "ready"
                self._current_rep_has_error = False

        if not errors:
            self.good_posture_frames += 1

        return FrameEvaluation(
            phase=self.phase,
            rep_count=self.rep_count,
            valid_rep_count=self.valid_rep_count,
            posture_score=self._posture_score(),
            is_low_visibility=False,
            primary_metric=round(avg, 1),
            active_errors=errors,
        )

    def _analyze_marching(self, lms: Sequence[Landmark]) -> FrameEvaluation:
        req = [
            LM["LEFT_SHOULDER"], LM["RIGHT_SHOULDER"],
            LM["LEFT_HIP"], LM["RIGHT_HIP"],
            LM["LEFT_KNEE"], LM["RIGHT_KNEE"],
        ]
        if min(lms[i].visibility for i in req) < self.min_visibility:
            return self._low_vis()

        lh = calculate_joint_angle(
            lms[LM["LEFT_SHOULDER"]], lms[LM["LEFT_HIP"]], lms[LM["LEFT_KNEE"]], self.aspect_ratio
        )
        rh = calculate_joint_angle(
            lms[LM["RIGHT_SHOULDER"]], lms[LM["RIGHT_HIP"]], lms[LM["RIGHT_KNEE"]], self.aspect_ratio
        )
        self.valid_frames += 1
        errors: List[str] = []

        if self.phase in ("ready", "paused_low_visibility"):
            if lh <= 145.0 and lh <= rh:
                self.phase = "active"
                self._active_march_leg = "left"
            elif rh <= 145.0:
                self.phase = "active"
                self._active_march_leg = "right"
        elif self.phase == "active":
            active_angle = lh if self._active_march_leg == "left" else rh
            if active_angle >= 158.0:
                self.rep_count += 1
                if not self._current_rep_has_error:
                    self.valid_rep_count += 1
                self.phase = "ready"
                self._active_march_leg = None
                self._current_rep_has_error = False

        if not errors:
            self.good_posture_frames += 1

        return FrameEvaluation(
            phase=self.phase,
            rep_count=self.rep_count,
            valid_rep_count=self.valid_rep_count,
            posture_score=self._posture_score(),
            is_low_visibility=False,
            primary_metric=round(min(lh, rh), 1),
            active_errors=errors,
        )

    def _analyze_calf_raise(self, lms: Sequence[Landmark]) -> FrameEvaluation:
        side, min_vis = self._pick_best_side(
            lms,
            [LM["LEFT_HIP"], LM["LEFT_KNEE"], LM["LEFT_ANKLE"], LM["LEFT_FOOT_INDEX"]],
            [LM["RIGHT_HIP"], LM["RIGHT_KNEE"], LM["RIGHT_ANKLE"], LM["RIGHT_FOOT_INDEX"]],
        )
        if min_vis < self.min_visibility:
            return self._low_vis()

        h = lms[LM["LEFT_HIP"] if side == "left" else LM["RIGHT_HIP"]]
        k = lms[LM["LEFT_KNEE"] if side == "left" else LM["RIGHT_KNEE"]]
        a = lms[LM["LEFT_ANKLE"] if side == "left" else LM["RIGHT_ANKLE"]]
        knee_angle = calculate_joint_angle(h, k, a, self.aspect_ratio)
        shin_len = max(0.08, math.hypot((k.x - a.x) * self.aspect_ratio, k.y - a.y))
        if self._calf_baseline_y is None or a.y > self._calf_baseline_y:
            self._calf_baseline_y = a.y

        lift_ratio = max(0.0, (self._calf_baseline_y - a.y) / shin_len)
        self.valid_frames += 1
        errors: List[str] = []

        if knee_angle < 150.0:
            errors.append("KNEE_BENT_CALF_RAISE")
            self._record_error("KNEE_BENT_CALF_RAISE")
            self._current_rep_has_error = True

        if self.phase in ("ready", "paused_low_visibility"):
            if lift_ratio >= 0.085:
                self.phase = "active"
        elif self.phase == "active":
            if lift_ratio <= 0.035:
                self.rep_count += 1
                if not self._current_rep_has_error:
                    self.valid_rep_count += 1
                self.phase = "ready"
                self._current_rep_has_error = False

        if not errors:
            self.good_posture_frames += 1

        return FrameEvaluation(
            phase=self.phase,
            rep_count=self.rep_count,
            valid_rep_count=self.valid_rep_count,
            posture_score=self._posture_score(),
            is_low_visibility=False,
            primary_metric=round(lift_ratio, 3),
            active_errors=errors,
        )
