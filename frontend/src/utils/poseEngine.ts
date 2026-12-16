import type {
  ExerciseCode,
  ExerciseFeedbackPayload,
  FeedbackSeverity,
} from '../types/exercise';

export interface PoseLandmark {
  x: number;
  y: number;
  z?: number;
  visibility?: number;
}

export type ExercisePhase = 'ready' | 'active' | 'paused_low_visibility';

export interface PoseFrameResult {
  phase: ExercisePhase;
  phaseLabelVi: string;
  repCount: number;
  validRepCount: number;
  postureScore: number;
  primaryMetricLabel: string;
  primaryMetricValue: string;
  isLowVisibility: boolean;
  activeFeedback: Array<{
    code: string;
    message: string;
    severity: FeedbackSeverity;
  }>;
  statusMessage: string;
}

export interface SessionAnalyticsSnapshot {
  repCount: number;
  validRepCount: number;
  postureScore: number;
  lowVisibilityRatio: number;
  feedbackEvents: ExerciseFeedbackPayload[];
}

// MediaPipe Pose 33 Landmark Indices
export const LM = {
  LEFT_SHOULDER: 11,
  RIGHT_SHOULDER: 12,
  LEFT_ELBOW: 13,
  RIGHT_ELBOW: 14,
  LEFT_WRIST: 15,
  RIGHT_WRIST: 16,
  LEFT_HIP: 23,
  RIGHT_HIP: 24,
  LEFT_KNEE: 25,
  RIGHT_KNEE: 26,
  LEFT_ANKLE: 27,
  RIGHT_ANKLE: 28,
  LEFT_HEEL: 29,
  RIGHT_HEEL: 30,
  LEFT_FOOT_INDEX: 31,
  RIGHT_FOOT_INDEX: 32,
} as const;

export const SKELETON_CONNECTIONS: Array<[number, number]> = [
  [LM.LEFT_SHOULDER, LM.RIGHT_SHOULDER],
  [LM.LEFT_SHOULDER, LM.LEFT_ELBOW],
  [LM.LEFT_ELBOW, LM.LEFT_WRIST],
  [LM.RIGHT_SHOULDER, LM.RIGHT_ELBOW],
  [LM.RIGHT_ELBOW, LM.RIGHT_WRIST],
  [LM.LEFT_SHOULDER, LM.LEFT_HIP],
  [LM.RIGHT_SHOULDER, LM.RIGHT_HIP],
  [LM.LEFT_HIP, LM.RIGHT_HIP],
  [LM.LEFT_HIP, LM.LEFT_KNEE],
  [LM.LEFT_KNEE, LM.LEFT_ANKLE],
  [LM.RIGHT_HIP, LM.RIGHT_KNEE],
  [LM.RIGHT_KNEE, LM.RIGHT_ANKLE],
  [LM.LEFT_ANKLE, LM.LEFT_HEEL],
  [LM.LEFT_ANKLE, LM.LEFT_FOOT_INDEX],
  [LM.RIGHT_ANKLE, LM.RIGHT_HEEL],
  [LM.RIGHT_ANKLE, LM.RIGHT_FOOT_INDEX],
];

/**
 * Compute interior angle (degrees, 0..180) at vertex B formed by segments BA and BC.
 * Scales X coordinates by aspectRatio (width / height) to eliminate 16:9 widescreen angular distortion.
 */
export function calculateJointAngle(
  a: PoseLandmark,
  b: PoseLandmark,
  c: PoseLandmark,
  aspectRatio = 1.0
): number {
  const ux = (a.x - b.x) * aspectRatio;
  const uy = a.y - b.y;
  const vx = (c.x - b.x) * aspectRatio;
  const vy = c.y - b.y;
  const magU = Math.hypot(ux, uy);
  const magV = Math.hypot(vx, vy);
  if (magU < 1e-6 || magV < 1e-6) return 180;
  const cosTheta = Math.max(-1, Math.min(1, (ux * vx + uy * vy) / (magU * magV)));
  return (Math.acos(cosTheta) * 180) / Math.PI;
}

/**
 * Compute trunk lean angle relative to vertical axis (0 = perfectly upright),
 * compensating for frame aspect ratio (width / height).
 */
export function calculateTrunkLeanDeg(
  shoulder: PoseLandmark,
  hip: PoseLandmark,
  aspectRatio = 1.0
): number {
  const dx = Math.abs(shoulder.x - hip.x) * aspectRatio;
  const dy = Math.abs(hip.y - shoulder.y);
  if (dy < 1e-6) return 90;
  return (Math.atan2(dx, dy) * 180) / Math.PI;
}

function getVis(lm?: PoseLandmark): number {
  if (!lm) return 0;
  return typeof lm.visibility === 'number' ? lm.visibility : 1.0;
}

function dist2D(a: PoseLandmark, b: PoseLandmark, aspectRatio = 1.0): number {
  return Math.hypot((a.x - b.x) * aspectRatio, a.y - b.y);
}

class RollingSmoother {
  private values: number[] = [];
  private readonly maxWindow: number;

  constructor(maxWindow = 5) {
    this.maxWindow = maxWindow;
  }

  push(v: number): number {
    this.values.push(v);
    if (this.values.length > this.maxWindow) {
      this.values.shift();
    }
    const sum = this.values.reduce((acc, x) => acc + x, 0);
    return sum / this.values.length;
  }

  reset() {
    this.values = [];
  }
}

interface AggregatedError {
  error_code: string;
  message_vi: string;
  severity: FeedbackSeverity;
  occurrence_count: number;
  first_seen_sec: number;
  lastRecordedSec: number;
}

/**
 * Stateful real-time Pose Analyzer for the 4 T2DM-safe exercises.
 * Implements visibility gating, signal smoothing, hysteresis Rep State Machine,
 * and debounced posture feedback.
 */
export class ExercisePoseAnalyzer {
  private readonly exerciseCode: ExerciseCode;
  private readonly minVisibility = 0.55;

  private phase: ExercisePhase = 'ready';
  private repCount = 0;
  private validRepCount = 0;
  private currentRepHasError = false;
  private reachedShallowDip = false;

  private totalFrames = 0;
  private lowVisFrames = 0;
  private goodPostureFrames = 0;
  private validFrames = 0;

  // Smoothers
  private primarySmoother = new RollingSmoother(5);
  private secondarySmoother = new RollingSmoother(5);
  private leftSmoother = new RollingSmoother(4);
  private rightSmoother = new RollingSmoother(4);

  // Calf raise baseline calibration
  private calfBaselineSamples: number[] = [];
  private calfBaselineY: number | null = null;

  // Marching alternating leg state
  private activeMarchLeg: 'left' | 'right' | null = null;

  // Debounced feedback map
  private errorLog: Map<string, AggregatedError> = new Map();

  constructor(exerciseCode: ExerciseCode) {
    this.exerciseCode = exerciseCode;
  }

  reset() {
    this.phase = 'ready';
    this.repCount = 0;
    this.validRepCount = 0;
    this.currentRepHasError = false;
    this.reachedShallowDip = false;
    this.totalFrames = 0;
    this.lowVisFrames = 0;
    this.goodPostureFrames = 0;
    this.validFrames = 0;
    this.primarySmoother.reset();
    this.secondarySmoother.reset();
    this.leftSmoother.reset();
    this.rightSmoother.reset();
    this.calfBaselineSamples = [];
    this.calfBaselineY = null;
    this.activeMarchLeg = null;
    this.errorLog.clear();
  }

  private recordError(
    code: string,
    message: string,
    severity: FeedbackSeverity,
    elapsedSec: number
  ) {
    const existing = this.errorLog.get(code);
    if (!existing) {
      this.errorLog.set(code, {
        error_code: code,
        message_vi: message,
        severity,
        occurrence_count: 1,
        first_seen_sec: Number(elapsedSec.toFixed(1)),
        lastRecordedSec: elapsedSec,
      });
      return;
    }
    // Debounce occurrence increment (at least 1.5s between distinct counts of same error)
    if (elapsedSec - existing.lastRecordedSec >= 1.5) {
      existing.occurrence_count += 1;
      existing.lastRecordedSec = elapsedSec;
    }
  }

  private pickBestSide(
    landmarks: PoseLandmark[],
    leftIndices: number[],
    rightIndices: number[]
  ): { side: 'left' | 'right'; minVis: number } {
    const leftMin = Math.min(...leftIndices.map((idx) => getVis(landmarks[idx])));
    const rightMin = Math.min(...rightIndices.map((idx) => getVis(landmarks[idx])));
    if (leftMin >= rightMin) {
      return { side: 'left', minVis: leftMin };
    }
    return { side: 'right', minVis: rightMin };
  }

  private computePostureScore(): number {
    if (this.repCount > 0) {
      const repRatio = (this.validRepCount / this.repCount) * 100;
      const frameRatio =
        this.validFrames > 0 ? (this.goodPostureFrames / this.validFrames) * 100 : repRatio;
      return Math.round(Math.max(0, Math.min(100, repRatio * 0.7 + frameRatio * 0.3)));
    }
    if (this.validFrames > 0) {
      return Math.round((this.goodPostureFrames / this.validFrames) * 100);
    }
    return 100;
  }

  processFrame(
    landmarks: PoseLandmark[] | null,
    elapsedSec: number,
    frameWidth = 1,
    frameHeight = 1
  ): PoseFrameResult {
    this.totalFrames += 1;
    const aspectRatio = frameWidth > 0 && frameHeight > 0 ? frameWidth / frameHeight : 1.0;

    if (!landmarks || landmarks.length < 33) {
      this.lowVisFrames += 1;
      return {
        phase: 'paused_low_visibility',
        phaseLabelVi: 'Tạm dừng — Không thấy người tập',
        repCount: this.repCount,
        validRepCount: this.validRepCount,
        postureScore: this.computePostureScore(),
        primaryMetricLabel: 'Trạng thái',
        primaryMetricValue: '--',
        isLowVisibility: true,
        activeFeedback: [
          {
            code: 'NO_PERSON_DETECTED',
            message: 'Chưa phát hiện khung xương trong khung hình. Vui lòng đứng vào vùng nhìn của camera.',
            severity: 'warning',
          },
        ],
        statusMessage: 'Tạm dừng đếm nhịp do chưa thấy rõ người tập.',
      };
    }

    switch (this.exerciseCode) {
      case 'mini_squat':
        return this.analyzeMiniSquat(landmarks, elapsedSec, aspectRatio);
      case 'calf_raise':
        return this.analyzeCalfRaise(landmarks, elapsedSec, aspectRatio);
      case 'arm_raise':
        return this.analyzeArmRaise(landmarks, elapsedSec, aspectRatio);
      case 'marching_in_place':
        return this.analyzeMarching(landmarks, elapsedSec, aspectRatio);
    }
  }

  private lowVisResponse(metricLabel: string, hint: string, elapsedSec: number): PoseFrameResult {
    this.lowVisFrames += 1;
    this.recordError('LOW_VISIBILITY', hint, 'info', elapsedSec);
    return {
      phase: 'paused_low_visibility',
      phaseLabelVi: 'Tạm dừng — Thiếu điểm mốc',
      repCount: this.repCount,
      validRepCount: this.validRepCount,
      postureScore: this.computePostureScore(),
      primaryMetricLabel: metricLabel,
      primaryMetricValue: '--',
      isLowVisibility: true,
      activeFeedback: [{ code: 'LOW_VISIBILITY', message: hint, severity: 'warning' }],
      statusMessage: 'Tạm dừng đánh giá để tránh kết luận sai tư thế.',
    };
  }

  private analyzeMiniSquat(
    landmarks: PoseLandmark[],
    elapsedSec: number,
    aspectRatio: number
  ): PoseFrameResult {
    const { side, minVis } = this.pickBestSide(
      landmarks,
      [LM.LEFT_SHOULDER, LM.LEFT_HIP, LM.LEFT_KNEE, LM.LEFT_ANKLE],
      [LM.RIGHT_SHOULDER, LM.RIGHT_HIP, LM.RIGHT_KNEE, LM.RIGHT_ANKLE]
    );
    if (minVis < this.minVisibility) {
      return this.lowVisResponse(
        'Góc đầu gối',
        'Khớp hông, gối hoặc cổ chân bị khuất. Hãy lùi ra xa camera khoảng 2m và đứng nghiêng 45°–90°.',
        elapsedSec
      );
    }

    const shoulder = landmarks[side === 'left' ? LM.LEFT_SHOULDER : LM.RIGHT_SHOULDER];
    const hip = landmarks[side === 'left' ? LM.LEFT_HIP : LM.RIGHT_HIP];
    const knee = landmarks[side === 'left' ? LM.LEFT_KNEE : LM.RIGHT_KNEE];
    const ankle = landmarks[side === 'left' ? LM.LEFT_ANKLE : LM.RIGHT_ANKLE];

    const kneeAngle = this.primarySmoother.push(calculateJointAngle(hip, knee, ankle, aspectRatio));
    const trunkLean = this.secondarySmoother.push(calculateTrunkLeanDeg(shoulder, hip, aspectRatio));
    this.validFrames += 1;

    const activeFeedback: PoseFrameResult['activeFeedback'] = [];

    if (trunkLean > 42) {
      const msg = 'Lưng đang nghiêng về trước quá nhiều — hãy giữ ngực mở và lưng thẳng tự nhiên.';
      activeFeedback.push({ code: 'TRUNK_LEAN_EXCESSIVE', message: msg, severity: 'warning' });
      this.recordError('TRUNK_LEAN_EXCESSIVE', msg, 'warning', elapsedSec);
      this.currentRepHasError = true;
    }

    if (kneeAngle < 95) {
      const msg = 'Hạ gối hơi sâu — với người ĐTĐ type 2 chỉ cần Squat nông (góc gối ~115°–135°) để bảo vệ khớp.';
      activeFeedback.push({ code: 'SQUAT_TOO_DEEP', message: msg, severity: 'info' });
      this.recordError('SQUAT_TOO_DEEP', msg, 'info', elapsedSec);
    }

    // State machine: ready (>=156) -> active (<=138) -> completed (>=156)
    if (this.phase === 'ready' || this.phase === 'paused_low_visibility') {
      if (kneeAngle <= 138) {
        this.phase = 'active';
        this.reachedShallowDip = false;
      } else if (kneeAngle <= 150) {
        this.reachedShallowDip = true;
      } else if (this.reachedShallowDip && kneeAngle >= 158) {
        const msg = 'Biên độ hạ gối còn hơi nông — hạ nhẹ thêm đến khoảng 130° nếu khớp gối thoải mái.';
        activeFeedback.push({ code: 'SQUAT_SHALLOW', message: msg, severity: 'info' });
        this.recordError('SQUAT_SHALLOW', msg, 'info', elapsedSec);
        this.reachedShallowDip = false;
      }
    } else if (this.phase === 'active') {
      if (kneeAngle >= 156) {
        this.repCount += 1;
        if (!this.currentRepHasError) {
          this.validRepCount += 1;
        }
        this.phase = 'ready';
        this.currentRepHasError = false;
        this.reachedShallowDip = false;
      }
    }

    if (activeFeedback.length === 0) {
      this.goodPostureFrames += 1;
    }

    return {
      phase: this.phase,
      phaseLabelVi: this.phase === 'active' ? 'Đang hạ gối (Squat)' : 'Sẵn sàng (Đứng thẳng)',
      repCount: this.repCount,
      validRepCount: this.validRepCount,
      postureScore: this.computePostureScore(),
      primaryMetricLabel: 'Góc đầu gối',
      primaryMetricValue: `${Math.round(kneeAngle)}°`,
      isLowVisibility: false,
      activeFeedback,
      statusMessage:
        activeFeedback.length === 0
          ? 'Tư thế ổn định — giữ nhịp thở đều.'
          : activeFeedback[0].message,
    };
  }

  private analyzeCalfRaise(
    landmarks: PoseLandmark[],
    elapsedSec: number,
    aspectRatio: number
  ): PoseFrameResult {
    const { side, minVis } = this.pickBestSide(
      landmarks,
      [LM.LEFT_HIP, LM.LEFT_KNEE, LM.LEFT_ANKLE, LM.LEFT_FOOT_INDEX],
      [LM.RIGHT_HIP, LM.RIGHT_KNEE, LM.RIGHT_ANKLE, LM.RIGHT_FOOT_INDEX]
    );
    if (minVis < this.minVisibility) {
      return this.lowVisResponse(
        'Độ nâng gót',
        'Không thấy rõ khớp gối, cổ chân và bàn chân. Hãy đặt camera thấy trọn từ hông tới bàn chân.',
        elapsedSec
      );
    }

    const hip = landmarks[side === 'left' ? LM.LEFT_HIP : LM.RIGHT_HIP];
    const knee = landmarks[side === 'left' ? LM.LEFT_KNEE : LM.RIGHT_KNEE];
    const ankle = landmarks[side === 'left' ? LM.LEFT_ANKLE : LM.RIGHT_ANKLE];
    const heel = landmarks[side === 'left' ? LM.LEFT_HEEL : LM.RIGHT_HEEL];

    const kneeAngle = this.secondarySmoother.push(calculateJointAngle(hip, knee, ankle, aspectRatio));
    const shinLen = Math.max(0.08, dist2D(knee, ankle, aspectRatio));
    const heelY = getVis(heel) >= 0.45 ? heel.y : ankle.y;

    // Auto-calibrate standing floor reference only on stable upright frames (kneeAngle >= 158)
    if (this.calfBaselineSamples.length < 15 && kneeAngle >= 158) {
      this.calfBaselineSamples.push(heelY);
      this.calfBaselineY = Math.max(...this.calfBaselineSamples);
    } else if (this.calfBaselineY === null) {
      this.calfBaselineY = heelY;
    } else if (heelY > this.calfBaselineY) {
      // Gently adapt floor reference downward if camera shifts slightly
      this.calfBaselineY = this.calfBaselineY * 0.85 + heelY * 0.15;
    }

    const rawLiftRatio =
      this.calfBaselineY !== null ? Math.max(0, (this.calfBaselineY - heelY) / shinLen) : 0;
    const liftRatio = this.primarySmoother.push(rawLiftRatio);
    this.validFrames += 1;

    const activeFeedback: PoseFrameResult['activeFeedback'] = [];
    if (kneeAngle < 150) {
      const msg = 'Đầu gối đang hơi gập — giữ thẳng chân tự nhiên khi nhón gót.';
      activeFeedback.push({ code: 'KNEE_BENT_CALF_RAISE', message: msg, severity: 'warning' });
      this.recordError('KNEE_BENT_CALF_RAISE', msg, 'warning', elapsedSec);
      this.currentRepHasError = true;
    }

    // Hysteresis state machine for ankle lift normalized by shin length
    if (this.phase === 'ready' || this.phase === 'paused_low_visibility') {
      if (liftRatio >= 0.085) {
        this.phase = 'active';
      }
    } else if (this.phase === 'active') {
      if (liftRatio <= 0.035) {
        this.repCount += 1;
        if (!this.currentRepHasError) {
          this.validRepCount += 1;
        }
        this.phase = 'ready';
        this.currentRepHasError = false;
      }
    }

    if (activeFeedback.length === 0) {
      this.goodPostureFrames += 1;
    }

    return {
      phase: this.phase,
      phaseLabelVi: this.phase === 'active' ? 'Đang nhón gót chân' : 'Sẵn sàng (Chạm sàn)',
      repCount: this.repCount,
      validRepCount: this.validRepCount,
      postureScore: this.computePostureScore(),
      primaryMetricLabel: 'Biên độ nâng gót',
      primaryMetricValue: `${Math.round(liftRatio * 100)}%`,
      isLowVisibility: false,
      activeFeedback,
      statusMessage:
        activeFeedback.length === 0
          ? 'Nhón gót chậm rãi, giữ 1 giây ở đỉnh rồi hạ nhẹ.'
          : activeFeedback[0].message,
    };
  }

  private analyzeArmRaise(
    landmarks: PoseLandmark[],
    elapsedSec: number,
    aspectRatio: number
  ): PoseFrameResult {
    const reqIndices = [
      LM.LEFT_SHOULDER,
      LM.RIGHT_SHOULDER,
      LM.LEFT_ELBOW,
      LM.RIGHT_ELBOW,
      LM.LEFT_HIP,
      LM.RIGHT_HIP,
    ];
    const minVis = Math.min(...reqIndices.map((idx) => getVis(landmarks[idx])));
    if (minVis < this.minVisibility) {
      return this.lowVisResponse(
        'Góc nâng vai',
        'Không thấy rõ hai vai, khuỷu tay hoặc hông. Hãy đứng chính diện camera cách khoảng 2m.',
        elapsedSec
      );
    }

    const leftShoulderAngle = this.leftSmoother.push(
      calculateJointAngle(
        landmarks[LM.LEFT_HIP],
        landmarks[LM.LEFT_SHOULDER],
        landmarks[LM.LEFT_ELBOW],
        aspectRatio
      )
    );
    const rightShoulderAngle = this.rightSmoother.push(
      calculateJointAngle(
        landmarks[LM.RIGHT_HIP],
        landmarks[LM.RIGHT_SHOULDER],
        landmarks[LM.RIGHT_ELBOW],
        aspectRatio
      )
    );
    const avgShoulderAngle = (leftShoulderAngle + rightShoulderAngle) / 2;

    const leftElbow = calculateJointAngle(
      landmarks[LM.LEFT_SHOULDER],
      landmarks[LM.LEFT_ELBOW],
      landmarks[LM.LEFT_WRIST],
      aspectRatio
    );
    const rightElbow = calculateJointAngle(
      landmarks[LM.RIGHT_SHOULDER],
      landmarks[LM.RIGHT_ELBOW],
      landmarks[LM.RIGHT_WRIST],
      aspectRatio
    );
    const minElbowAngle = Math.min(leftElbow, rightElbow);
    this.validFrames += 1;

    const activeFeedback: PoseFrameResult['activeFeedback'] = [];
    if (Math.abs(leftShoulderAngle - rightShoulderAngle) > 25 && avgShoulderAngle > 55) {
      const msg = 'Hai tay nâng chưa đều nhau — cố gắng nâng đồng đều cả hai bên vai.';
      activeFeedback.push({ code: 'SHOULDER_ASYMMETRY', message: msg, severity: 'warning' });
      this.recordError('SHOULDER_ASYMMETRY', msg, 'warning', elapsedSec);
      this.currentRepHasError = true;
    }

    if (
      avgShoulderAngle > 60 &&
      getVis(landmarks[LM.LEFT_WRIST]) >= 0.5 &&
      getVis(landmarks[LM.RIGHT_WRIST]) >= 0.5 &&
      minElbowAngle < 130
    ) {
      const msg = 'Khuỷu tay đang gập nhiều — duỗi nhẹ cánh tay khi dang ngang vai.';
      activeFeedback.push({ code: 'ELBOW_TOO_BENT', message: msg, severity: 'info' });
      this.recordError('ELBOW_TOO_BENT', msg, 'info', elapsedSec);
    }

    if (this.phase === 'ready' || this.phase === 'paused_low_visibility') {
      if (avgShoulderAngle >= 85) {
        this.phase = 'active';
      }
    } else if (this.phase === 'active') {
      if (avgShoulderAngle <= 42) {
        this.repCount += 1;
        if (!this.currentRepHasError) {
          this.validRepCount += 1;
        }
        this.phase = 'ready';
        this.currentRepHasError = false;
      }
    }

    if (activeFeedback.length === 0) {
      this.goodPostureFrames += 1;
    }

    return {
      phase: this.phase,
      phaseLabelVi: this.phase === 'active' ? 'Đang nâng tay ngang/cao vai' : 'Sẵn sàng (Tay xuôi)',
      repCount: this.repCount,
      validRepCount: this.validRepCount,
      postureScore: this.computePostureScore(),
      primaryMetricLabel: 'Góc nâng vai TB',
      primaryMetricValue: `${Math.round(avgShoulderAngle)}°`,
      isLowVisibility: false,
      activeFeedback,
      statusMessage:
        activeFeedback.length === 0
          ? 'Tư thế tốt — hít vào khi nâng tay, thở ra khi hạ tay.'
          : activeFeedback[0].message,
    };
  }

  private analyzeMarching(
    landmarks: PoseLandmark[],
    elapsedSec: number,
    aspectRatio: number
  ): PoseFrameResult {
    const reqIndices = [
      LM.LEFT_SHOULDER,
      LM.RIGHT_SHOULDER,
      LM.LEFT_HIP,
      LM.RIGHT_HIP,
      LM.LEFT_KNEE,
      LM.RIGHT_KNEE,
    ];
    const minVis = Math.min(...reqIndices.map((idx) => getVis(landmarks[idx])));
    if (minVis < this.minVisibility) {
      return this.lowVisResponse(
        'Góc nâng hông',
        'Không thấy rõ vai, hông và hai đầu gối. Hãy đứng cách camera 2–2,5m để thấy trọn toàn thân.',
        elapsedSec
      );
    }

    const leftHipAngle = this.leftSmoother.push(
      calculateJointAngle(
        landmarks[LM.LEFT_SHOULDER],
        landmarks[LM.LEFT_HIP],
        landmarks[LM.LEFT_KNEE],
        aspectRatio
      )
    );
    const rightHipAngle = this.rightSmoother.push(
      calculateJointAngle(
        landmarks[LM.RIGHT_SHOULDER],
        landmarks[LM.RIGHT_HIP],
        landmarks[LM.RIGHT_KNEE],
        aspectRatio
      )
    );
    const minHipAngle = Math.min(leftHipAngle, rightHipAngle);

    const midShoulder: PoseLandmark = {
      x: (landmarks[LM.LEFT_SHOULDER].x + landmarks[LM.RIGHT_SHOULDER].x) / 2,
      y: (landmarks[LM.LEFT_SHOULDER].y + landmarks[LM.RIGHT_SHOULDER].y) / 2,
    };
    const midHip: PoseLandmark = {
      x: (landmarks[LM.LEFT_HIP].x + landmarks[LM.RIGHT_HIP].x) / 2,
      y: (landmarks[LM.LEFT_HIP].y + landmarks[LM.RIGHT_HIP].y) / 2,
    };
    const trunkLean = this.secondarySmoother.push(
      calculateTrunkLeanDeg(midShoulder, midHip, aspectRatio)
    );
    this.validFrames += 1;

    const activeFeedback: PoseFrameResult['activeFeedback'] = [];
    if (trunkLean > 25) {
      const msg = 'Thân người đang nghiêng — giữ thẳng lưng và siết nhẹ bụng khi nâng gối.';
      activeFeedback.push({ code: 'TRUNK_LEAN_MARCHING', message: msg, severity: 'warning' });
      this.recordError('TRUNK_LEAN_MARCHING', msg, 'warning', elapsedSec);
      this.currentRepHasError = true;
    }

    if (this.phase === 'ready' || this.phase === 'paused_low_visibility') {
      if (leftHipAngle <= 145 && leftHipAngle <= rightHipAngle) {
        this.phase = 'active';
        this.activeMarchLeg = 'left';
      } else if (rightHipAngle <= 145) {
        this.phase = 'active';
        this.activeMarchLeg = 'right';
      }
    } else if (this.phase === 'active') {
      const activeAngle = this.activeMarchLeg === 'left' ? leftHipAngle : rightHipAngle;
      if (activeAngle >= 158) {
        this.repCount += 1;
        if (!this.currentRepHasError) {
          this.validRepCount += 1;
        }
        this.phase = 'ready';
        this.activeMarchLeg = null;
        this.currentRepHasError = false;
      }
    }

    if (activeFeedback.length === 0) {
      this.goodPostureFrames += 1;
    }

    return {
      phase: this.phase,
      phaseLabelVi:
        this.phase === 'active'
          ? `Đang nâng gối (${this.activeMarchLeg === 'left' ? 'chân trái' : 'chân phải'})`
          : 'Sẵn sàng (Bước tiếp)',
      repCount: this.repCount,
      validRepCount: this.validRepCount,
      postureScore: this.computePostureScore(),
      primaryMetricLabel: 'Góc nâng hông',
      primaryMetricValue: `${Math.round(minHipAngle)}°`,
      isLowVisibility: false,
      activeFeedback,
      statusMessage:
        activeFeedback.length === 0
          ? 'Bước đều nhịp nhàng và thở đều.'
          : activeFeedback[0].message,
    };
  }

  getSummary(): SessionAnalyticsSnapshot {
    const lowVisibilityRatio =
      this.totalFrames > 0 ? Number((this.lowVisFrames / this.totalFrames).toFixed(3)) : 0;
    const feedbackEvents: ExerciseFeedbackPayload[] = Array.from(this.errorLog.values()).map(
      (e) => ({
        error_code: e.error_code,
        message_vi: e.message_vi,
        severity: e.severity,
        occurrence_count: e.occurrence_count,
        first_seen_sec: e.first_seen_sec,
      })
    );
    return {
      repCount: this.repCount,
      validRepCount: this.validRepCount,
      postureScore: this.computePostureScore(),
      lowVisibilityRatio,
      feedbackEvents,
    };
  }
}

/**
 * Draw MediaPipe Pose skeleton overlay onto an HTML5 Canvas.
 */
export function drawPoseSkeleton(
  ctx: CanvasRenderingContext2D,
  landmarks: PoseLandmark[],
  width: number,
  height: number,
  hasWarning: boolean
) {
  ctx.clearRect(0, 0, width, height);
  if (!landmarks || landmarks.length < 33) return;

  const lineColor = hasWarning ? '#F59E0B' : '#10B981';
  const dotColor = hasWarning ? '#EF4444' : '#059669';

  ctx.lineWidth = 3.5;
  ctx.lineCap = 'round';
  ctx.strokeStyle = lineColor;

  for (const [startIdx, endIdx] of SKELETON_CONNECTIONS) {
    const a = landmarks[startIdx];
    const b = landmarks[endIdx];
    if (!a || !b) continue;
    if (getVis(a) < 0.45 || getVis(b) < 0.45) continue;

    ctx.beginPath();
    ctx.moveTo(a.x * width, a.y * height);
    ctx.lineTo(b.x * width, b.y * height);
    ctx.stroke();
  }

  for (let i = 11; i < 33; i++) {
    const lm = landmarks[i];
    if (!lm || getVis(lm) < 0.45) continue;
    ctx.beginPath();
    ctx.arc(lm.x * width, lm.y * height, 5.5, 0, Math.PI * 2);
    ctx.fillStyle = '#FFFFFF';
    ctx.fill();
    ctx.lineWidth = 2.5;
    ctx.strokeStyle = dotColor;
    ctx.stroke();
  }
}
