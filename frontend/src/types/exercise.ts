export type ExerciseCode =
  | 'mini_squat'
  | 'calf_raise'
  | 'arm_raise'
  | 'marching_in_place';

export type ExerciseInputMode = 'webcam' | 'video_upload';
export type ExerciseStoppedReason =
  | 'completed'
  | 'user_stopped'
  | 'emergency_safety_stop';
export type FeedbackSeverity = 'info' | 'warning' | 'critical';

export interface ExerciseTypeItem {
  id: string;
  code: ExerciseCode;
  name_vi: string;
  name_en: string;
  category: string;
  difficulty: string;
  description: string;
  instructions: string[];
  camera_guidance: string;
  safety_notes: string[];
  target_reps_default: number;
  estimated_kcal_per_min: number;
  angle_config: Record<string, unknown>;
  is_active: boolean;
}

export interface ExerciseSafetyAlertItem {
  code: string;
  level: 'info' | 'warning' | 'critical';
  title: string;
  detail: string;
  source_ref: string;
}

export interface ExerciseSafetyCheck {
  can_proceed_light_exercise: boolean;
  pre_exercise_checklist: string[];
  emergency_stop_signs: string[];
  hypoglycemia_guidance: string;
  profile_alerts: ExerciseSafetyAlertItem[];
  clinical_disclaimer: string;
}

export interface ExerciseFeedbackPayload {
  error_code: string;
  message_vi: string;
  severity: FeedbackSeverity;
  occurrence_count: number;
  first_seen_sec?: number | null;
}

export interface ExerciseFeedbackItem extends ExerciseFeedbackPayload {
  id: string;
  created_at: string;
}

export interface ExerciseSessionCreatePayload {
  exercise_type_id?: string | null;
  exercise_code?: ExerciseCode;
  input_mode: ExerciseInputMode;
  started_at: string;
  ended_at: string;
  duration_sec: number;
  rep_count: number;
  valid_rep_count: number;
  posture_score: number;
  low_visibility_ratio: number;
  stopped_reason: ExerciseStoppedReason;
  notes?: string | null;
  feedback_events: ExerciseFeedbackPayload[];
}

export interface ExerciseSessionItem {
  id: string;
  user_id: string;
  exercise_type_id: string;
  exercise_code: ExerciseCode;
  exercise_name_vi: string;
  input_mode: ExerciseInputMode;
  started_at: string;
  ended_at: string;
  duration_sec: number;
  rep_count: number;
  valid_rep_count: number;
  posture_score: number;
  low_visibility_ratio: number;
  stopped_reason: ExerciseStoppedReason;
  notes: string | null;
  feedback_events: ExerciseFeedbackItem[];
  created_at: string;
}

export interface ExerciseSessionListResponse {
  items: ExerciseSessionItem[];
  total: number;
  page: number;
  page_size: number;
}

export interface ExerciseWeeklyStats {
  days_window: number;
  total_sessions: number;
  total_reps: number;
  total_valid_reps: number;
  total_duration_minutes: number;
  weekly_goal_minutes: number;
  goal_progress_pct: number;
  avg_posture_score: number | null;
  emergency_stops_count: number;
  most_common_errors: Array<{
    error_code: string;
    message_vi: string;
    severity: string;
    count: number;
  }>;
}
