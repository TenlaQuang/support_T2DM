import {
  ArrowRight,
  CalendarCheck,
  Coffee,
  Moon,
  PlusCircle,
  RefreshCw,
  Sun,
  Sunset,
  Utensils,
} from 'lucide-react';
import type {
  DailyRecommendationsResponse,
  MealLog,
  MealRecommendationResponse,
  MealType,
} from '../../types/nutrition';
import {
  formatNullableNum,
  MEAL_STATUS_META,
  MEAL_TYPE_META,
  MEAL_TYPE_ORDER,
} from './dashboardHelpers';

interface TodayMealsSectionProps {
  todayPlan: DailyRecommendationsResponse | null;
  todayLogs: MealLog[];
  onNavigate: (to: string) => void;
}

const MEAL_ICONS: Record<MealType, typeof Sun> = {
  breakfast: Coffee,
  lunch: Sun,
  dinner: Sunset,
  snack: Moon,
};

function findMatchingLog(
  mealType: MealType,
  meal: MealRecommendationResponse | undefined,
  todayLogs: MealLog[]
): MealLog | undefined {
  if (meal) {
    const exact = todayLogs.find(
      (log) => log.recommendation_id === meal.recommendation_id
    );
    if (exact) return exact;
  }
  return todayLogs.find((log) => log.meal_type === mealType);
}

export function TodayMealsSection({
  todayPlan,
  todayLogs,
  onNavigate,
}: TodayMealsSectionProps) {
  const meals = todayPlan?.meals ?? [];
  const hasAnyMeal = meals.length > 0;
  const totalDayKcal = todayPlan?.daily_summary.total_energy_kcal
    ? Math.round(todayPlan.daily_summary.total_energy_kcal)
    : 0;

  return (
    <section aria-label="Thực đơn hôm nay">
      <div className="lc-section-head">
        <div className="lc-section-title-group">
          <h2 className="lc-section-title">
            <Utensils size={18} color="#059669" />
            Thực đơn hôm nay
          </h2>
          <p className="lc-section-sub">
            {hasAnyMeal
              ? `Đã thiết lập ${meals.length}/4 bữa ăn • Tổng kế hoạch ${totalDayKcal.toLocaleString('vi-VN')} kcal`
              : 'Thực đơn cân bằng theo Plate Method phù hợp đường huyết và bệnh nền'}
          </p>
        </div>

        <button
          type="button"
          className="lc-link-btn"
          onClick={() => onNavigate(hasAnyMeal ? '/nutrition/daily' : '/nutrition/generate')}
        >
          {hasAnyMeal ? 'Mở thực đơn ngày' : 'Tạo thực đơn AI'}
          <ArrowRight size={14} />
        </button>
      </div>

      {!hasAnyMeal ? (
        <div className="lc-empty-box">
          <div className="lc-kpi-icon-box lc-kpi-icon-box--blue" style={{ width: 46, height: 46 }}>
            <Utensils size={22} />
          </div>
          <h3 className="lc-empty-title">Bạn chưa tạo thực đơn AI cho hôm nay</h3>
          <p className="lc-empty-desc">
            Hệ thống sẽ tính nhu cầu năng lượng theo hồ sơ sức khỏe, loại trừ dị nguyên và đề xuất 4 bữa ăn chuẩn chỉ số đường huyết.
          </p>
          <button
            type="button"
            className="lc-btn-hero-primary"
            style={{ background: '#059669', color: '#FFFFFF' }}
            onClick={() => onNavigate('/nutrition/generate')}
          >
            <PlusCircle size={16} />
            Tạo thực đơn hôm nay
          </button>
        </div>
      ) : (
        <div className="lc-meal-grid">
          {MEAL_TYPE_ORDER.map((mealType) => {
            const meal = meals.find((m) => m.meal_type === mealType);
            const matchedLog = findMatchingLog(mealType, meal, todayLogs);
            const meta = MEAL_TYPE_META[mealType];
            const Icon = MEAL_ICONS[mealType];

            const statusBadge = matchedLog
              ? MEAL_STATUS_META[matchedLog.status]
              : { label: 'Chưa ghi nhận', pillTone: 'neutral' as const };

            const isAbstained = meal?.status === 'abstained';
            const totalSodium =
              meal && meal.total_sodium_mg !== null && meal.total_sodium_mg !== undefined
                ? Math.round(meal.total_sodium_mg)
                : null;

            return (
              <article key={mealType} className="lc-meal-card">
                <div className="lc-meal-head">
                  <div className="lc-meal-head-left">
                    <span className="lc-meal-icon">
                      <Icon size={16} />
                    </span>
                    <div>
                      <div className="lc-meal-name">{meta.label}</div>
                      <div style={{ fontSize: 11.5, color: '#64748B' }}>
                        {meta.timeHint}
                      </div>
                    </div>
                  </div>

                  <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                    {meal && !isAbstained && (
                      <span className="lc-meal-kcal">
                        {Math.round(meal.total_energy_kcal)} kcal
                      </span>
                    )}
                    <span className={`lc-pill lc-pill--${statusBadge.pillTone}`}>
                      {statusBadge.label}
                    </span>
                  </div>
                </div>

                {!meal ? (
                  <div className="lc-meal-body" style={{ justifyContent: 'center', alignItems: 'center', textAlign: 'center', minHeight: 132 }}>
                    <p style={{ margin: 0, fontSize: 13, color: '#64748B' }}>
                      Chưa có gợi ý cho {meta.label.toLowerCase()} hôm nay.
                    </p>
                    <button
                      type="button"
                      className="lc-link-btn"
                      onClick={() => onNavigate('/nutrition/generate')}
                    >
                      <PlusCircle size={14} /> Tạo {meta.label.toLowerCase()}
                    </button>
                  </div>
                ) : isAbstained ? (
                  <div className="lc-meal-body">
                    <div
                      style={{
                        padding: '10px 12px',
                        borderRadius: 10,
                        background: '#FEF2F2',
                        border: '1px solid #FECACA',
                        color: '#991B1B',
                        fontSize: 13,
                      }}
                    >
                      <strong>Hệ thống tạm dừng gợi ý bữa này:</strong>{' '}
                      {meal.safety_notes[0] ||
                        'Cần tham khảo bác sĩ hoặc chuyên gia dinh dưỡng do điều kiện an toàn lâm sàng.'}
                    </div>
                  </div>
                ) : (
                  <div className="lc-meal-body">
                    <ul className="lc-meal-food-list">
                      {meal.items.map((item, idx) => {
                        const grams = Math.round(
                          item.serving_size_g * item.serving_multiplier
                        );
                        return (
                          <li key={`${item.food_id}-${idx}`} className="lc-meal-food-item">
                            <button
                              type="button"
                              className="lc-meal-food-link"
                              onClick={() => onNavigate(`/nutrition/food/${item.food_id}`)}
                            >
                              {item.food_name}
                            </button>
                            <span className="lc-meal-food-serving">
                              {grams}g • {Math.round(item.energy_kcal)} kcal
                            </span>
                          </li>
                        );
                      })}
                    </ul>

                    <div className="lc-meal-micros">
                      <div className="lc-meal-micro-cell">
                        <span className="lc-meal-micro-label">Carb</span>
                        <span className="lc-meal-micro-val">
                          {formatNullableNum(meal.total_carbohydrate_g, 'g', 1)}
                        </span>
                      </div>
                      <div className="lc-meal-micro-cell">
                        <span className="lc-meal-micro-label">Đạm</span>
                        <span className="lc-meal-micro-val">
                          {formatNullableNum(meal.total_protein_g, 'g', 1)}
                        </span>
                      </div>
                      <div className="lc-meal-micro-cell">
                        <span className="lc-meal-micro-label">Béo</span>
                        <span className="lc-meal-micro-val">
                          {formatNullableNum(meal.total_fat_g, 'g', 1)}
                        </span>
                      </div>
                      <div className="lc-meal-micro-cell">
                        <span className="lc-meal-micro-label">Chất xơ</span>
                        <span className="lc-meal-micro-val">
                          {formatNullableNum(meal.total_fiber_g, 'g', 1)}
                        </span>
                      </div>
                      <div className="lc-meal-micro-cell">
                        <span className="lc-meal-micro-label">Natri</span>
                        <span className="lc-meal-micro-val">
                          {totalSodium !== null ? `${totalSodium}mg` : '—'}
                        </span>
                      </div>
                    </div>
                  </div>
                )}

                {meal && !isAbstained && (
                  <div className="lc-meal-footer">
                    <button
                      type="button"
                      className="lc-meal-btn lc-meal-btn--soft"
                      onClick={() => onNavigate('/nutrition/daily')}
                    >
                      <RefreshCw size={13} />
                      Xem & Đổi món
                    </button>
                    <button
                      type="button"
                      className="lc-meal-btn lc-meal-btn--plain"
                      onClick={() => onNavigate('/nutrition/diary')}
                    >
                      <CalendarCheck size={13} />
                      Ghi nhật ký
                    </button>
                  </div>
                )}
              </article>
            );
          })}
        </div>
      )}
    </section>
  );
}
