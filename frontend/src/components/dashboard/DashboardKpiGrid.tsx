import {
  Activity,
  ArrowRight,
  Award,
  Droplets,
  Flame,
  Scale,
} from 'lucide-react';
import type { GlucoseRecord, GlucoseStats } from '../../types/glucose';
import type {
  HealthProfile,
  MealLog,
  NutritionProgressResponse,
  SafetyAlertsResponse,
} from '../../types/nutrition';
import {
  classifyBmi,
  classifyGlucose,
  formatDateTimeVi,
  GLUCOSE_CONTEXT_LABELS,
} from './dashboardHelpers';

interface DashboardKpiGridProps {
  latestGlucose: GlucoseRecord | null;
  glucoseStats: GlucoseStats | null;
  todayLogs: MealLog[];
  healthProfile: HealthProfile | null;
  safetyAlerts: SafetyAlertsResponse | null;
  progress: NutritionProgressResponse | null;
  onNavigate: (to: string) => void;
}

export function DashboardKpiGrid({
  latestGlucose,
  glucoseStats,
  todayLogs,
  healthProfile,
  safetyAlerts,
  progress,
  onNavigate,
}: DashboardKpiGridProps) {
  // 1. Latest glucose KPI
  const glucoseBadge = latestGlucose
    ? classifyGlucose(
        latestGlucose.glucose_value,
        latestGlucose.unit,
        latestGlucose.measurement_context
      )
    : null;

  const glucoseContextLabel = latestGlucose?.measurement_context
    ? GLUCOSE_CONTEXT_LABELS[latestGlucose.measurement_context]
    : 'Chưa rõ bối cảnh';

  // 2. Today's energy KPI
  const todayActual = todayLogs.reduce(
    (acc, log) => {
      if (log.status === 'skipped') return acc;
      acc.kcal += log.actual_nutrition.calories_kcal || 0;
      acc.carbs += log.actual_nutrition.carbs_g || 0;
      acc.protein += log.actual_nutrition.protein_g || 0;
      acc.fat += log.actual_nutrition.fat_g || 0;
      return acc;
    },
    { kcal: 0, carbs: 0, protein: 0, fat: 0 }
  );
  const actualKcal = Math.round(todayActual.kcal);
  const targetKcal =
    healthProfile?.target_energy_kcal ?? safetyAlerts?.target_energy_kcal ?? null;
  const energyPct =
    targetKcal && targetKcal > 0
      ? Math.min(100, Math.round((actualKcal / targetKcal) * 100))
      : 0;
  const energyBarColor =
    targetKcal && actualKcal > targetKcal * 1.15
      ? '#DC2626'
      : targetKcal && actualKcal >= targetKcal * 0.75
        ? '#059669'
        : '#0D9488';

  // 3. Weight & BMI KPI
  const latestWeight =
    progress?.weight.latest_kg ?? healthProfile?.weight_kg ?? null;
  const previousWeight = progress?.weight.previous_kg ?? null;
  const weightDelta =
    latestWeight !== null && previousWeight !== null
      ? Number((latestWeight - previousWeight).toFixed(1))
      : null;
  const bmi = healthProfile?.bmi ?? safetyAlerts?.bmi ?? null;
  const bmiCategory = safetyAlerts?.bmi_category ?? classifyBmi(bmi);

  // 4. 30-day nutrition adherence KPI
  const summary = progress?.summary;
  const loggedMeals = summary?.total_meals_logged ?? 0;
  const skippedMeals = summary?.total_meals_skipped ?? 0;
  const totalTracked = loggedMeals + skippedMeals;
  const adherencePct = Math.round((summary?.meal_logging_rate ?? 0) * 100);
  const adherenceBadge =
    totalTracked === 0
      ? { text: 'Chưa có nhật ký', tone: 'neutral' as const }
      : adherencePct >= 75
        ? { text: 'Tuân thủ tốt', tone: 'success' as const }
        : adherencePct >= 45
          ? { text: 'Mức khá', tone: 'warning' as const }
          : { text: 'Cần cải thiện', tone: 'danger' as const };

  return (
    <section aria-label="Chỉ số sức khỏe tổng quan" className="lc-kpi-grid">
      {/* Thẻ 1: Đường huyết gần nhất */}
      <article className="lc-kpi-card">
        <div className="lc-kpi-header">
          <div className="lc-kpi-title-wrap">
            <span className="lc-kpi-icon-box lc-kpi-icon-box--blue">
              <Droplets size={19} />
            </span>
            <span className="lc-kpi-label">Đường huyết gần nhất</span>
          </div>
          {glucoseBadge ? (
            <span className={`lc-pill lc-pill--${glucoseBadge.pillTone}`}>
              {glucoseBadge.label}
            </span>
          ) : (
            <span className="lc-pill lc-pill--neutral">Chưa có mẫu</span>
          )}
        </div>

        <div className="lc-kpi-body">
          {latestGlucose ? (
            <div className="lc-kpi-value-row">
              <div className="lc-kpi-value">
                {latestGlucose.glucose_value}
                <span className="lc-kpi-unit">{latestGlucose.unit}</span>
              </div>
              <span style={{ fontSize: 12, color: '#64748B' }}>
                {formatDateTimeVi(latestGlucose.measured_at)}
              </span>
            </div>
          ) : (
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
              <span className="lc-kpi-value" style={{ fontSize: 20, color: '#64748B' }}>
                Chưa đo
              </span>
              <button
                type="button"
                className="lc-link-btn"
                style={{ padding: '5px 10px', fontSize: 12 }}
                onClick={() => onNavigate('/health-tracking')}
              >
                Ghi ngay <ArrowRight size={13} />
              </button>
            </div>
          )}
        </div>

        <div className="lc-kpi-footer">
          <span>{latestGlucose ? glucoseContextLabel : 'Theo dõi hàng ngày'}</span>
          <span>
            {glucoseStats?.avg_value !== null && glucoseStats?.avg_value !== undefined
              ? `TB: ${glucoseStats.avg_value} ${glucoseStats.unit}`
              : 'TB: —'}
          </span>
        </div>
      </article>

      {/* Thẻ 2: Năng lượng hôm nay */}
      <article className="lc-kpi-card">
        <div className="lc-kpi-header">
          <div className="lc-kpi-title-wrap">
            <span className="lc-kpi-icon-box lc-kpi-icon-box--teal">
              <Flame size={19} />
            </span>
            <span className="lc-kpi-label">Năng lượng hôm nay</span>
          </div>
          {targetKcal ? (
            <span className="lc-pill lc-pill--info">
              {energyPct}% mục tiêu
            </span>
          ) : (
            <span className="lc-pill lc-pill--neutral">Chưa đặt mục tiêu</span>
          )}
        </div>

        <div className="lc-kpi-body">
          <div className="lc-kpi-value-row">
            <div className="lc-kpi-value">
              {actualKcal.toLocaleString('vi-VN')}
              <span className="lc-kpi-unit">
                / {targetKcal ? Math.round(targetKcal).toLocaleString('vi-VN') : '—'} kcal
              </span>
            </div>
          </div>
          <div className="lc-progress-track" aria-hidden="true">
            <div
              className="lc-progress-fill"
              style={{
                width: `${energyPct}%`,
                backgroundColor: energyBarColor,
              }}
            />
          </div>
        </div>

        <div className="lc-kpi-footer">
          <div className="lc-macro-chips">
            <span className="lc-macro-chip">
              Carb {Math.round(todayActual.carbs)}g
            </span>
            <span className="lc-macro-chip">
              Đạm {Math.round(todayActual.protein)}g
            </span>
            <span className="lc-macro-chip">
              Béo {Math.round(todayActual.fat)}g
            </span>
          </div>
        </div>
      </article>

      {/* Thẻ 3: Cân nặng & BMI */}
      <article className="lc-kpi-card">
        <div className="lc-kpi-header">
          <div className="lc-kpi-title-wrap">
            <span className="lc-kpi-icon-box lc-kpi-icon-box--amber">
              <Scale size={19} />
            </span>
            <span className="lc-kpi-label">Cân nặng & BMI</span>
          </div>
          {weightDelta !== null ? (
            <span
              className={`lc-pill ${
                weightDelta === 0
                  ? 'lc-pill--neutral'
                  : weightDelta < 0
                    ? 'lc-pill--success'
                    : 'lc-pill--warning'
              }`}
            >
              {weightDelta > 0 ? `+${weightDelta}` : weightDelta} kg
            </span>
          ) : (
            <span className="lc-pill lc-pill--neutral">Mới nhất</span>
          )}
        </div>

        <div className="lc-kpi-body">
          {latestWeight !== null ? (
            <div className="lc-kpi-value-row">
              <div className="lc-kpi-value">
                {Number(latestWeight.toFixed(1))}
                <span className="lc-kpi-unit">kg</span>
              </div>
              <button
                type="button"
                className="lc-link-btn"
                style={{ padding: '4px 9px', fontSize: 11.5 }}
                onClick={() => onNavigate('/nutrition/progress')}
              >
                Cập nhật
              </button>
            </div>
          ) : (
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
              <span className="lc-kpi-value" style={{ fontSize: 20, color: '#64748B' }}>
                Chưa có
              </span>
              <button
                type="button"
                className="lc-link-btn"
                style={{ padding: '5px 10px', fontSize: 12 }}
                onClick={() => onNavigate('/nutrition/profile')}
              >
                Cập nhật hồ sơ
              </button>
            </div>
          )}
        </div>

        <div className="lc-kpi-footer">
          <span>
            BMI: <strong>{bmi !== null ? Number(bmi.toFixed(1)) : '—'}</strong>
          </span>
          <span>{bmiCategory}</span>
        </div>
      </article>

      {/* Thẻ 4: Tuân thủ dinh dưỡng (30 ngày) */}
      <article className="lc-kpi-card">
        <div className="lc-kpi-header">
          <div className="lc-kpi-title-wrap">
            <span className="lc-kpi-icon-box lc-kpi-icon-box--purple">
              <Award size={19} />
            </span>
            <span className="lc-kpi-label">Tuân thủ dinh dưỡng</span>
          </div>
          <span className={`lc-pill lc-pill--${adherenceBadge.tone}`}>
            {adherenceBadge.text}
          </span>
        </div>

        <div className="lc-kpi-body">
          <div className="lc-kpi-value-row">
            <div className="lc-kpi-value">
              {totalTracked > 0 ? `${adherencePct}%` : '—'}
              <span className="lc-kpi-unit">30 ngày qua</span>
            </div>
            <Activity size={17} color="#059669" />
          </div>
        </div>

        <div className="lc-kpi-footer">
          <span>Đã ghi: <strong>{loggedMeals}</strong> bữa</span>
          <span>Bỏ bữa: <strong>{skippedMeals}</strong> bữa</span>
        </div>
      </article>
    </section>
  );
}
