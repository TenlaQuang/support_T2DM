import type {
  GlucoseUnitType,
  MeasurementContextType,
} from '../../types/glucose';
import type {
  MealLogStatusType,
  MealType,
  PreparationStateType,
} from '../../types/nutrition';

const MGDL_PER_MMOL = 18.0182;

export function toLocalIsoDate(date = new Date()): string {
  const y = date.getFullYear();
  const m = String(date.getMonth() + 1).padStart(2, '0');
  const d = String(date.getDate()).padStart(2, '0');
  return `${y}-${m}-${d}`;
}

export function formatVietnameseDate(date = new Date()): string {
  try {
    return date.toLocaleDateString('vi-VN', {
      weekday: 'long',
      day: '2-digit',
      month: '2-digit',
      year: 'numeric',
    });
  } catch {
    return toLocalIsoDate(date);
  }
}

export function formatDateTimeVi(iso: string): string {
  try {
    return new Date(iso).toLocaleString('vi-VN', {
      day: '2-digit',
      month: '2-digit',
      hour: '2-digit',
      minute: '2-digit',
    });
  } catch {
    return iso;
  }
}

export function formatNullableNum(
  val: number | null | undefined,
  unit = '',
  decimals = 1
): string {
  if (val === null || val === undefined || Number.isNaN(val)) {
    return '—';
  }
  const rounded =
    decimals === 0 ? Math.round(val) : Number(val.toFixed(decimals));
  return unit ? `${rounded}${unit}` : String(rounded);
}

export const DIABETES_TYPE_LABELS: Record<string, string> = {
  type2: 'ĐTĐ Type 2',
  type1: 'ĐTĐ Type 1',
  prediabetes: 'Tiền tiểu đường',
  gestational: 'ĐTĐ thai kỳ',
  other: 'ĐTĐ khác',
};

export const DIETARY_PREF_LABELS: Record<string, string> = {
  normal: 'Chế độ cân bằng',
  balanced: 'Chế độ cân bằng',
  low_carb: 'Giảm tinh bột',
  vegetarian: 'Ăn chay',
  low_sodium: 'Giảm muối',
  mediterranean: 'Địa Trung Hải',
};

export const MEAL_TYPE_ORDER: MealType[] = [
  'breakfast',
  'lunch',
  'dinner',
  'snack',
];

export const MEAL_TYPE_META: Record<MealType, { label: string; timeHint: string }> = {
  breakfast: { label: 'Bữa sáng', timeHint: '06:30 – 08:30' },
  lunch: { label: 'Bữa trưa', timeHint: '11:30 – 13:00' },
  dinner: { label: 'Bữa tối', timeHint: '18:00 – 19:30' },
  snack: { label: 'Bữa phụ', timeHint: 'Giữa buổi / Tối muộn' },
};

export const MEAL_STATUS_META: Record<
  MealLogStatusType,
  { label: string; pillTone: 'success' | 'warning' | 'danger' | 'info' }
> = {
  eaten: { label: 'Đã ăn', pillTone: 'success' },
  partially_eaten: { label: 'Ăn một phần', pillTone: 'warning' },
  skipped: { label: 'Đã bỏ bữa', pillTone: 'danger' },
  eaten_other: { label: 'Ăn món khác', pillTone: 'info' },
};

export const FOOD_CATEGORY_LABELS: Record<string, string> = {
  staple: 'Tinh bột',
  protein: 'Chất đạm',
  vegetables: 'Rau củ',
  fruits: 'Trái cây',
  dairy: 'Sữa & chế phẩm',
  fat_oil: 'Chất béo',
  beverage: 'Đồ uống',
};

export const PREP_STATE_LABELS: Record<PreparationStateType, string> = {
  cooked: 'Đã nấu chín',
  raw: 'Tươi sống',
  ready_to_eat: 'Ăn liền',
};

export const GLUCOSE_CONTEXT_LABELS: Record<MeasurementContextType, string> = {
  fasting: 'Lúc đói',
  before_meal: 'Trước ăn',
  after_meal: 'Sau ăn 2 giờ',
  random: 'Đo bất kỳ',
  other: 'Khác',
};

export function classifyGlucose(
  value: number,
  unit: GlucoseUnitType,
  context: MeasurementContextType | null
): { label: string; pillTone: 'danger' | 'warning' | 'success' } {
  const mmol = unit === 'mmol/L' ? value : value / MGDL_PER_MMOL;
  if (mmol < 3.9) {
    return { label: 'Thấp (Hạ ĐH)', pillTone: 'danger' };
  }
  const upperNormal = context === 'after_meal' ? 10.0 : 7.2;
  if (mmol <= upperNormal) {
    return { label: 'Bình thường', pillTone: 'success' };
  }
  if (mmol >= 13.9) {
    return { label: 'Rất cao', pillTone: 'danger' };
  }
  return { label: 'Cao', pillTone: 'warning' };
}

export function classifyBmi(bmi: number | null | undefined): string {
  if (bmi === null || bmi === undefined) return 'Chưa có BMI';
  if (bmi < 18.5) return 'Thiếu cân';
  if (bmi < 23.0) return 'Bình thường';
  if (bmi < 25.0) return 'Thừa cân';
  return 'Béo phì';
}

export function classifyGi(
  gi: number | null | undefined
): { text: string; pillTone: 'success' | 'warning' | 'danger' | 'neutral' } {
  if (gi === null || gi === undefined) {
    return { text: 'GI: Chưa rõ', pillTone: 'neutral' };
  }
  const rounded = Math.round(gi);
  if (rounded <= 55) {
    return { text: `GI ${rounded} • Thấp`, pillTone: 'success' };
  }
  if (rounded < 70) {
    return { text: `GI ${rounded} • TB`, pillTone: 'warning' };
  }
  return { text: `GI ${rounded} • Cao`, pillTone: 'danger' };
}
