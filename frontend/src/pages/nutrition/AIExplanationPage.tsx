import { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Bot, ExternalLink, FileCheck2 } from 'lucide-react';
import { AppLayout } from '../../components/layout/AppLayout';
import { useAuth } from '../../context/AuthContext';
import { PrimaryButton, SecondaryButton } from '../../components/ui/Buttons';
import { StatCard, WarningCard } from '../../components/ui/Cards';
import { EmptyState, LoadingSkeleton } from '../../components/ui/Feedback';
import { PageHeader } from '../../components/ui/NavigationUI';
import { StatusBadge } from '../../components/ui/Badges';
import { MarkdownText } from '../../components/ui/MarkdownText';
import {
  healthProfileApi,
  nutritionBackendApi,
} from '../../services/nutritionApi';
import type {
  DailyRecommendationsResponse,
  HealthProfile,
  MealType,
  RecommendationExplanation,
} from '../../types/nutrition';

const MEAL_LABELS: Record<MealType, string> = {
  breakfast: 'Bữa sáng',
  lunch: 'Bữa trưa',
  dinner: 'Bữa tối',
  snack: 'Bữa phụ',
};

const SOURCE_LABELS: Record<string, string> = {
  nutrition_engine: 'Tính toán dinh dưỡng',
  rag_gemini: 'Trợ lý giải thích y khoa',
};

function todayStr(): string {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
}

export function AIExplanationPage() {
  const { user } = useAuth();
  const navigate = useNavigate();
  const today = todayStr();

  const [loading, setLoading] = useState(true);
  const [profile, setProfile] = useState<HealthProfile | null>(null);
  const [dailyPlan, setDailyPlan] = useState<DailyRecommendationsResponse | null>(null);
  const [selectedRecId, setSelectedRecId] = useState<string | null>(null);

  const [expLoading, setExpLoading] = useState(false);
  const [expError, setExpError] = useState<string | null>(null);
  const [explanation, setExplanation] = useState<RecommendationExplanation | null>(null);

  useEffect(() => {
    if (!user) return;
    let active = true;
    setLoading(true);
    Promise.all([
      healthProfileApi.getMe().catch(() => null),
      nutritionBackendApi.getToday(today).catch(() => null),
    ])
      .then(([hp, todayRecs]) => {
        if (!active) return;
        setProfile(hp);
        setDailyPlan(todayRecs);
        if (todayRecs && todayRecs.meals.length > 0) {
          setSelectedRecId(todayRecs.meals[0].recommendation_id);
        } else {
          setSelectedRecId(null);
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [user, today]);

  useEffect(() => {
    if (!selectedRecId) {
      setExplanation(null);
      return;
    }
    let active = true;
    setExpLoading(true);
    setExpError(null);
    nutritionBackendApi
      .getExplanation(selectedRecId)
      .then((res) => {
        if (active) setExplanation(res);
      })
      .catch((err) => {
        if (active) {
          setExpError(
            err instanceof Error
              ? err.message
              : 'Không thể tải giải thích từ máy chủ.'
          );
          setExplanation(null);
        }
      })
      .finally(() => {
        if (active) setExpLoading(false);
      });
    return () => {
      active = false;
    };
  }, [selectedRecId]);

  if (!user) return null;

  const targetKcal =
    profile?.target_energy_kcal != null ? Math.round(profile.target_energy_kcal) : null;
  const mealValues = dailyPlan?.meals ?? [];
  const selectedMeal =
    mealValues.find((m) => m.recommendation_id === selectedRecId) ?? mealValues[0] ?? null;

  const selectedSodium = selectedMeal
    ? Math.round(
        selectedMeal.total_sodium_mg ??
          selectedMeal.items.reduce((s, it) => s + (it.sodium_mg ?? 0), 0)
      )
    : 0;

  return (
    <AppLayout
      breadcrumbs={[
        { label: 'Diabetes Care', to: '/dashboard' },
        { label: 'Dinh dưỡng', to: '/nutrition' },
        { label: 'Giải thích đề xuất AI' },
      ]}
    >
      <PageHeader
        title="Giải thích thực đơn & Cơ sở y khoa"
        subtitle="Giải thích lý do lựa chọn từng món ăn kèm tài liệu y khoa tham khảo"
        actions={
          <SecondaryButton onClick={() => navigate('/nutrition/daily')}>
            Quay lại thực đơn
          </SecondaryButton>
        }
      />

      {loading ? (
        <LoadingSkeleton rows={4} />
      ) : mealValues.length === 0 ? (
        <EmptyState
          icon={<Bot size={26} />}
          title="Chưa có thực đơn hôm nay để giải thích"
          description="Hãy tạo thực đơn hằng ngày trước để hệ thống phân tích lý do lựa chọn món và nguồn tham khảo y khoa."
          actionLabel="Tạo thực đơn ngay"
          onAction={() => navigate('/nutrition/generate')}
        />
      ) : (
        <>
          {/* Meal Selector */}
          <section className="dc-card" style={{ display: 'flex', flexWrap: 'wrap', gap: 10, alignItems: 'center' }}>
            <span style={{ fontSize: 13.5, fontWeight: 600, color: 'var(--dc-text-secondary)' }}>
              Chọn bữa ăn hôm nay ({dailyPlan?.date || today}):
            </span>
            {mealValues.map((m) => {
              const isSelected = m.recommendation_id === selectedMeal?.recommendation_id;
              return (
                <SecondaryButton
                  key={m.recommendation_id}
                  size="sm"
                  variant={isSelected ? 'blue' : 'default'}
                  onClick={() => setSelectedRecId(m.recommendation_id)}
                >
                  {MEAL_LABELS[m.meal_type] ?? m.meal_type} ({Math.round(m.total_energy_kcal)} kcal)
                </SecondaryButton>
              );
            })}
          </section>

          {selectedMeal && (
            <section className="dc-card" style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 8 }}>
                <h2 style={{ fontSize: 17 }}>
                  A. Tổng quan {MEAL_LABELS[selectedMeal.meal_type] ?? selectedMeal.meal_type}
                </h2>
                <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
                  {explanation && (
                    <StatusBadge tone="info">
                      {SOURCE_LABELS[explanation.generated_by] ?? 'Giải thích dinh dưỡng'}
                    </StatusBadge>
                  )}
                </div>
              </div>
              <div className="dc-grid-3">
                <StatCard
                  label="Năng lượng bữa ăn"
                  value={`${Math.round(selectedMeal.total_energy_kcal)} kcal`}
                  subtitle={`Mục tiêu cả ngày: ${targetKcal ?? 'Chưa đủ hồ sơ'} kcal`}
                />
                <StatCard
                  label="Carb / Chất xơ"
                  value={`${selectedMeal.total_carbohydrate_g}g / ${selectedMeal.total_fiber_g}g`}
                  subtitle={`Đạm ${selectedMeal.total_protein_g}g · Béo ${selectedMeal.total_fat_g}g`}
                  tone="secondary"
                />
                <StatCard
                  label="Natri ước tính"
                  value={`${selectedSodium} mg`}
                  subtitle={`Chế độ: ${profile?.dietary_preference || 'Cân bằng ĐTĐ'}`}
                  tone="primary"
                />
              </div>
            </section>
          )}

          {expLoading ? (
            <LoadingSkeleton rows={4} />
          ) : expError ? (
            <WarningCard level="error" title="Không tải được giải thích">
              {expError}
            </WarningCard>
          ) : explanation ? (
            <>
              {/* B. Summary & Why This Meal */}
              <section className="dc-card" style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
                <h2 style={{ fontSize: 17 }}>B. Tóm tắt & Lý do lựa chọn thực đơn</h2>
                <WarningCard level="info" title="Kết luận tổng hợp">
                  <MarkdownText content={explanation.summary} />
                </WarningCard>

                <div className="dc-grid-3">
                  {explanation.reasoning.map((item, idx) => (
                    <div
                      key={idx}
                      className="dc-card dc-card-compact"
                      style={{ background: 'var(--dc-surface-subtle)', display: 'flex', flexDirection: 'column', gap: 8 }}
                    >
                      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 6 }}>
                        <h3 style={{ fontSize: 15 }}>{item.title}</h3>
                        <StatusBadge tone="neutral">
                          {SOURCE_LABELS[item.source_type] ?? 'Phân tích lâm sàng'}
                        </StatusBadge>
                      </div>
                      <p style={{ fontSize: 13.5, color: 'var(--dc-text-secondary)', margin: 0 }}>
                        {item.content}
                      </p>
                    </div>
                  ))}
                </div>
              </section>

              {/* C. Verified Citations from Backend */}
              <section className="dc-card" style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                  <FileCheck2 size={18} color="var(--dc-primary)" />
                  <h2 style={{ fontSize: 17 }}>C. Tài liệu y khoa tham khảo</h2>
                </div>

                <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
                  {explanation.citations.map((cit) => (
                    <div
                      key={cit.id}
                      style={{
                        padding: 14,
                        borderRadius: 12,
                        border: '1px solid var(--dc-border)',
                        background: 'var(--dc-surface-subtle)',
                      }}
                    >
                      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 8 }}>
                        <strong style={{ fontSize: 14.5 }}>
                          [{cit.citation_id}] {cit.title}
                        </strong>
                        {(cit.publisher || cit.published_year) && (
                          <StatusBadge tone="success">
                            {cit.publisher || 'Nguồn xác thực'}
                            {cit.published_year ? ` (${cit.published_year})` : ''}
                          </StatusBadge>
                        )}
                      </div>
                      <div style={{ fontSize: 12.5, color: 'var(--dc-text-secondary)', marginTop: 4 }}>
                        Mã nguồn: <code>{cit.source_id}</code>
                      </div>
                      {cit.source_url && (
                        <a
                          href={cit.source_url}
                          target="_blank"
                          rel="noreferrer"
                          style={{ display: 'inline-flex', alignItems: 'center', gap: 5, fontSize: 13, marginTop: 6 }}
                        >
                          <span>Xem tài liệu gốc</span>
                          <ExternalLink size={13} />
                        </a>
                      )}
                    </div>
                  ))}
                </div>

                <div style={{ display: 'flex', justifyContent: 'flex-end', marginTop: 8 }}>
                  <PrimaryButton onClick={() => navigate('/nutrition/daily')}>
                    Quay lại thực đơn hằng ngày
                  </PrimaryButton>
                </div>
              </section>
            </>
          ) : null}
        </>
      )}
    </AppLayout>
  );
}
