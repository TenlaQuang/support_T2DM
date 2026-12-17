export type GlucoseUnitType = 'mmol/L' | 'mg/dL';

export type MeasurementContextType =
  | 'fasting'
  | 'before_meal'
  | 'after_meal'
  | 'random'
  | 'other';

/** Khớp chính xác backend GlucoseRecordResponse */
export interface GlucoseRecord {
  id: string;
  user_id: string;
  measured_at: string;
  glucose_value: number;
  unit: GlucoseUnitType;
  measurement_context: MeasurementContextType | null;
  note: string | null;
  created_at: string;
}

/** Khớp chính xác backend GlucoseRecordCreate */
export interface GlucoseRecordCreate {
  user_id: string;
  glucose_value: number;
  unit?: GlucoseUnitType;
  measured_at?: string | null;
  measurement_context?: MeasurementContextType | null;
  note?: string | null;
}

/** Khớp chính xác backend GlucoseRecordUpdate */
export interface GlucoseRecordUpdate {
  measured_at?: string | null;
  glucose_value?: number | null;
  unit?: GlucoseUnitType | null;
  measurement_context?: MeasurementContextType | null;
  note?: string | null;
}

/** Khớp chính xác backend GlucoseStatsResponse */
export interface GlucoseStats {
  user_id: string;
  count: number;
  avg_value: number | null;
  min_value: number | null;
  max_value: number | null;
  unit: GlucoseUnitType;
  fasting_avg?: number | null;
  post_meal_avg?: number | null;
  time_in_range_pct?: number | null;
  estimated_hba1c?: number | null;
  hypo_count?: number;
  hyper_count?: number;
}

export interface GlucoseListParams {
  start_time?: string;
  end_time?: string;
  context?: MeasurementContextType;
  unit?: GlucoseUnitType;
  skip?: number;
  limit?: number;
}
