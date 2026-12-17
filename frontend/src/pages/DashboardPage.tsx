import { useCallback, useEffect, useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  Activity,
  AlertTriangle,
  ArrowRight,
  Bot,
  CalendarDays,
  CheckCircle2,
  ClipboardList,
  Dumbbell,
  FileText,
  Flame,
  HeartPulse,
  RefreshCw,
  Scale,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  TrendingUp,
  UserCheck,
  UserCircle,
  Utensils,
} from 'lucide-react';
import { AppLayout } from '../components/layout/AppLayout';
import { LoadingSkeleton } from '../components/ui/Feedback';
import { DashboardBottomSection } from '../components/dashboard/DashboardBottomSection';
import { DashboardKpiGrid } from '../components/dashboard/DashboardKpiGrid';
import { FeaturedFoodsSection } from '../components/dashboard/FeaturedFoodsSection';
import { TodayMealsSection } from '../components/dashboard/TodayMealsSection';
import {
  DIABETES_TYPE_LABELS,
  DIETARY_PREF_LABELS,
  formatVietnameseDate,
  toLocalIsoDate,
} from '../components/dashboard/dashboardHelpers';
import { useAuth } from '../context/AuthContext';
import { exerciseApi } from '../services/exerciseApi';
import { glucoseApi } from '../services/glucoseApi';
import {
  foodsApi,
  healthProfileApi,
  mealDiaryApi,
  nutritionBackendApi,
  progressApi,
} from '../services/nutritionApi';
import type { ExerciseWeeklyStats } from '../types/exercise';
import type { GlucoseRecord, GlucoseStats } from '../types/glucose';
import type {
  BackendSafetyAlert,
  DailyRecommendationsResponse,
  FoodItem,
  HealthProfile,
  MealLog,
  NutritionProgressResponse,
  SafetyAlertsResponse,
} from '../types/nutrition';
import '../styles/dashboard-longchau.css';

interface DashboardDataState {
  healthProfile: HealthProfile | null;
  safetyAlerts: SafetyAlertsResponse | null;
  todayPlan: DailyRecommendationsResponse | null;
  todayLogs: MealLog[];
  progress: NutritionProgressResponse | null;
  foods: FoodItem[];
  recentGlucose: GlucoseRecord[];
  glucoseStats: GlucoseStats | null;
  exerciseStats: ExerciseWeeklyStats | null;
}

const EMPTY_STATE: DashboardDataState = {
  healthProfile: null,
  safetyAlerts: null,
  todayPlan: null,
  todayLogs: [],
  progress: null,
  foods: [],
  recentGlucose: [],
  glucoseStats: null,
  exerciseStats: null,
};

const ALERT_PRIORITY: Record<BackendSafetyAlert['level'], number> = {
  critical: 4,
  error: 3,
  warning: 2,
  info: 1,
};

const QUICK_ACTION_TILES = [
  { to: '/nutrition/generate', label: 'Tạo thực đơn', icon: Sparkles },
  { to: '/ai-consultation', label: 'Tư vấn AI', icon: Bot },
  { to: '/exercise', label: 'Luyện tập AI', icon: Dumbbell },
  { to: '/health-tracking', label: 'Ghi đường huyết', icon: Activity },
  { to: '/nutrition/diary', label: 'Nhật ký ăn uống', icon: ClipboardList },
  { to: '/nutrition/progress', label: 'Tiến triển', icon: TrendingUp },
];

export function DashboardPage() {
  const { user } = useAuth();
  const navigate = useNavigate();

  const [data, setData] = useState<DashboardDataState>(EMPTY_STATE);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);

  const loadDashboard = useCallback(
    async (isManualRefresh = false) => {
      if (!user?.id) return;
      if (isManualRefresh) {
        setRefreshing(true);
      } else {
        setLoading(true);
      }

      const todayStr = toLocalIsoDate(new Date());

      try {
        const results = await Promise.allSettled([
          healthProfileApi.getMe(),
          nutritionBackendApi.getSafetyAlerts(),
          nutritionBackendApi.getToday(todayStr),
          mealDiaryApi.listLogs({
            date_from: todayStr,
            date_to: todayStr,
            page: 1,
            page_size: 20,
          }),
          progressApi.getProgress(),
          foodsApi.list({ limit: 100 }),
          glucoseApi.listByUser(user.id, { limit: 5 }),
          glucoseApi.getStats(user.id, 'mmol/L'),
          exerciseApi.getStats(7),
        ]);

        const [
          profileRes,
          safetyRes,
          todayPlanRes,
          todayLogsRes,
          progressRes,
          foodsRes,
          glucoseListRes,
          glucoseStatsRes,
          exerciseStatsRes,
        ] = results;

        setData({
          healthProfile:
            profileRes.status === 'fulfilled' ? profileRes.value : null,
          safetyAlerts:
            safetyRes.status === 'fulfilled' ? safetyRes.value : null,
          todayPlan:
            todayPlanRes.status === 'fulfilled' ? todayPlanRes.value : null,
          todayLogs:
            todayLogsRes.status === 'fulfilled' ? todayLogsRes.value.items : [],
          progress:
            progressRes.status === 'fulfilled' ? progressRes.value : null,
          foods: foodsRes.status === 'fulfilled' ? foodsRes.value : [],
          recentGlucose:
            glucoseListRes.status === 'fulfilled' ? glucoseListRes.value : [],
          glucoseStats:
            glucoseStatsRes.status === 'fulfilled'
              ? glucoseStatsRes.value
              : null,
          exerciseStats:
            exerciseStatsRes.status === 'fulfilled'
              ? exerciseStatsRes.value
              : null,
        });
      } finally {
        setLoading(false);
        setRefreshing(false);
      }
    },
    [user?.id]
  );

  useEffect(() => {
    void loadDashboard(false);
  }, [loadDashboard]);

  const todayFormatted = useMemo(() => formatVietnameseDate(new Date()), []);

  const topAlert = useMemo(() => {
    const alerts = data.safetyAlerts?.alerts ?? [];
    if (alerts.length === 0) return null;
    return [...alerts].sort(
      (a, b) => ALERT_PRIORITY[b.level] - ALERT_PRIORITY[a.level]
    )[0];
  }, [data.safetyAlerts]);

  const profile = data.healthProfile;
  const targetKcal =
    profile?.target_energy_kcal ?? data.safetyAlerts?.target_energy_kcal ?? null;
  const bmiVal = profile?.bmi ?? data.safetyAlerts?.bmi ?? null;
  const diabetesLabel = profile?.diabetes_type
    ? DIABETES_TYPE_LABELS[profile.diabetes_type] ?? profile.diabetes_type
    : null;
  const dietLabel = profile?.dietary_preference
    ? DIETARY_PREF_LABELS[profile.dietary_preference] ??
      profile.dietary_preference
    : null;

  const isProfileIncomplete =
    !profile || data.safetyAlerts?.is_profile_complete === false;
  const hasSafetyIssue = Boolean(topAlert) || isProfileIncomplete;
  const extraAlertCount = Math.max(
    0,
    (data.safetyAlerts?.alerts.length ?? 0) - 1
  );

  // Determine right-top safety card tone & route
  const safetyCardTone = !hasSafetyIssue
    ? 'safe'
    : topAlert?.level === 'critical' || topAlert?.level === 'error'
      ? 'error'
      : 'warning';
  const safetyTargetRoute =
    topAlert &&
    topAlert.code !== 'INCOMPLETE_PROFILE' &&
    topAlert.code !== 'MISSING_PROFILE_FIELDS'
      ? '/nutrition/safety'
      : '/nutrition/profile';
  const safetyActionLabel = !hasSafetyIssue
    ? 'Xem kiểm tra'
    : safetyTargetRoute === '/nutrition/profile'
      ? 'Thiết lập ngay'
      : 'Xem ngay';

  return (
    <AppLayout breadcrumbs={[{ label: 'Diabetes Care' }, { label: 'Tổng quan' }]}>
      <div className="lc-dashboard">
        {/* 1. KHỐI ĐẦU TRANG BASIC 2 CỘT (2fr / 1fr) */}
        <section aria-label="Tổng quan cá nhân và an toàn" className="lc-hero-grid">
          {/* Cột trái: Thẻ Banner chính */}
          <header className="lc-hero">
            <div className="lc-hero-header">
              <div className="lc-hero-greeting-wrap">
                <div className="lc-hero-date-row">
                  <CalendarDays size={15} />
                  <span>Hôm nay, {todayFormatted}</span>
                </div>
                <h1 className="lc-hero-title">
                  Xin chào, {user?.full_name || 'bạn'}
                </h1>
                <p className="lc-hero-subtitle">
                  Nền tảng hỗ trợ theo dõi đường huyết và dinh dưỡng chuẩn y khoa cho người đái tháo đường Type 2.
                </p>
              </div>

              <button
                type="button"
                className="lc-btn-hero-icon"
                title="Làm mới dữ liệu"
                aria-label="Làm mới dữ liệu tổng quan"
                disabled={refreshing}
                onClick={() => void loadDashboard(true)}
              >
                <RefreshCw
                  size={16}
                  style={
                    refreshing
                      ? { animation: 'spin 0.9s linear infinite' }
                      : undefined
                  }
                />
              </button>
            </div>

            {profile && (
              <div className="lc-hero-pills">
                {diabetesLabel && (
                  <span className="lc-hero-pill">
                    <HeartPulse size={14} />
                    {diabetesLabel}
                  </span>
                )}
                {bmiVal !== null && (
                  <span className="lc-hero-pill">
                    <Scale size={14} />
                    BMI: {Number(bmiVal.toFixed(1))}
                  </span>
                )}
                {targetKcal !== null && (
                  <span className="lc-hero-pill">
                    <Flame size={14} />
                    {Math.round(targetKcal).toLocaleString('vi-VN')} kcal/ngày
                  </span>
                )}
                {dietLabel && (
                  <span className="lc-hero-pill">
                    <Utensils size={14} />
                    {dietLabel}
                  </span>
                )}
                {profile.comorbidities.length > 0 && (
                  <span className="lc-hero-pill">
                    <UserCheck size={14} />
                    {profile.comorbidities.length} bệnh kèm theo
                  </span>
                )}
              </div>
            )}

            <div className="lc-hero-actions">
              <button
                type="button"
                className="lc-btn-hero-primary"
                onClick={() => navigate('/nutrition/generate')}
              >
                <Sparkles size={16} />
                Tạo thực đơn hôm nay
              </button>
              <button
                type="button"
                className="lc-btn-hero-outline"
                onClick={() => navigate('/health-tracking')}
              >
                <Activity size={16} />
                Ghi đường huyết
              </button>
            </div>
          </header>

          {/* Cột phải: 2 thẻ nhỏ xếp chồng bằng chiều cao cột trái */}
          <aside className="lc-hero-side">
            {/* Thẻ trên: Cảnh báo & An toàn */}
            <div className={`lc-side-card lc-side-card--${safetyCardTone}`}>
              <div className="lc-side-card-head">
                <span
                  className={`lc-side-icon ${
                    safetyCardTone === 'safe'
                      ? 'lc-side-icon--safe'
                      : safetyCardTone === 'error'
                        ? 'lc-side-icon--danger'
                        : 'lc-side-icon--warning'
                  }`}
                >
                  {safetyCardTone === 'safe' ? (
                    <ShieldCheck size={18} />
                  ) : safetyCardTone === 'error' ? (
                    <ShieldAlert size={18} />
                  ) : (
                    <AlertTriangle size={18} />
                  )}
                </span>
                <div style={{ minWidth: 0 }}>
                  <h2 className="lc-side-title">
                    {!hasSafetyIssue
                      ? 'Hồ sơ an toàn & Đã sẵn sàng'
                      : topAlert
                        ? topAlert.title
                        : 'Hồ sơ sức khỏe chưa đầy đủ'}
                  </h2>
                  <p className="lc-side-desc">
                    {!hasSafetyIssue
                      ? 'Không phát hiện xung đột dị nguyên hay cảnh báo lâm sàng cần chú ý.'
                      : topAlert
                        ? topAlert.message
                        : 'Bổ sung chiều cao, cân nặng và tiền sử bệnh để hệ thống tính năng lượng an toàn.'}
                  </p>
                </div>
              </div>

              <div className="lc-side-footer">
                <span style={{ fontSize: 11.5, color: '#64748B', fontWeight: 600 }}>
                  {extraAlertCount > 0
                    ? `+${extraAlertCount} cảnh báo khác`
                    : !hasSafetyIssue
                      ? 'Kiểm tra an toàn lâm sàng'
                      : 'Cảnh báo & An toàn'}
                </span>
                <button
                  type="button"
                  className="lc-side-action"
                  onClick={() => navigate(safetyTargetRoute)}
                >
                  {safetyActionLabel}
                  <ArrowRight size={13} />
                </button>
              </div>
            </div>

            {/* Thẻ dưới: Giải thích thực đơn & Hồ sơ nhanh */}
            <div className="lc-side-card lc-side-card--info">
              <div className="lc-side-card-head">
                <span className="lc-side-icon lc-side-icon--emerald">
                  {profile ? <FileText size={18} /> : <UserCircle size={18} />}
                </span>
                <div style={{ minWidth: 0 }}>
                  <h2 className="lc-side-title">
                    {profile
                      ? 'Giải thích thực đơn & Hồ sơ nhanh'
                      : 'Hoàn thiện hồ sơ dinh dưỡng'}
                  </h2>
                  <p className="lc-side-desc">
                    {profile && targetKcal
                      ? `Mục tiêu hiện tại: ${Math.round(targetKcal).toLocaleString('vi-VN')} kcal/ngày${bmiVal !== null ? ` • BMI ${Number(bmiVal.toFixed(1))}` : ''}. Xem cơ sở y khoa cho thực đơn AI.`
                      : 'Thiết lập thông tin cá nhân để mở khóa tính toán BMR/TDEE và giải thích thực đơn chi tiết.'}
                  </p>
                </div>
              </div>

              <div className="lc-side-footer">
                <button
                  type="button"
                  className="lc-side-action"
                  onClick={() => navigate('/nutrition/profile')}
                >
                  Hồ sơ dinh dưỡng
                </button>
                <button
                  type="button"
                  className="lc-side-action"
                  onClick={() => navigate('/nutrition/explanation')}
                >
                  Giải thích AI
                  <ArrowRight size={13} />
                </button>
              </div>
            </div>
          </aside>
        </section>

        {/* 2. HÀNG 6 Ô TIỆN ÍCH NHANH NẰM NGANG */}
        <nav aria-label="Tiện ích nhanh" className="lc-quick-bar">
          {QUICK_ACTION_TILES.map((tile) => {
            const Icon = tile.icon;
            return (
              <button
                key={tile.to}
                type="button"
                className="lc-quick-tile"
                onClick={() => navigate(tile.to)}
              >
                <span className="lc-quick-tile-icon">
                  <Icon size={20} />
                </span>
                <span className="lc-quick-tile-label">{tile.label}</span>
              </button>
            );
          })}
        </nav>

        {loading ? (
          <LoadingSkeleton rows={6} />
        ) : (
          <>
            {/* 2b. HƯỚNG DẪN BẮT ĐẦU NHANH 3 BƯỚC CHO NGƯỜI MỚI */}
            {isProfileIncomplete && (
              <section
                className="dc-card"
                style={{
                  border: '1.5px solid var(--dc-primary-border)',
                  background: 'linear-gradient(135deg, #F0FDF4 0%, #FFFFFF 100%)',
                  display: 'flex',
                  flexDirection: 'column',
                  gap: 12,
                }}
              >
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 8 }}>
                  <div>
                    <h2 style={{ fontSize: 16.5, marginBottom: 2 }}>
                      Bắt đầu nhanh với Diabetes Care (3 bước)
                    </h2>
                    <p style={{ fontSize: 13.5, color: 'var(--dc-text-secondary)', margin: 0 }}>
                      Hoàn thiện hồ sơ cá nhân để hệ thống cá thể hóa thực đơn, cảnh báo an toàn và bài tập phù hợp nhất.
                    </p>
                  </div>
                </div>
                <div className="dc-grid-3">
                  <button
                    type="button"
                    onClick={() => navigate('/nutrition/profile')}
                    style={{
                      textAlign: 'left',
                      padding: 12,
                      borderRadius: 12,
                      border: '1px solid var(--dc-primary)',
                      background: '#FFFFFF',
                      cursor: 'pointer',
                    }}
                  >
                    <div style={{ fontWeight: 700, fontSize: 14, color: 'var(--dc-primary)' }}>
                      Bước 1: Điền Hồ sơ sức khỏe
                    </div>
                    <div style={{ fontSize: 12.5, color: 'var(--dc-text-secondary)', marginTop: 4 }}>
                      Chiều cao, cân nặng, bệnh đồng mắc & dị ứng thực phẩm.
                    </div>
                  </button>
                  <button
                    type="button"
                    onClick={() => navigate('/nutrition/generate')}
                    style={{
                      textAlign: 'left',
                      padding: 12,
                      borderRadius: 12,
                      border: '1px solid var(--dc-border)',
                      background: '#FFFFFF',
                      cursor: 'pointer',
                    }}
                  >
                    <div style={{ fontWeight: 700, fontSize: 14, color: 'var(--dc-text-primary)' }}>
                      Bước 2: Tạo thực đơn hôm nay
                    </div>
                    <div style={{ fontSize: 12.5, color: 'var(--dc-text-secondary)', marginTop: 4 }}>
                      Nhận thực đơn chuẩn Đĩa ăn ĐTĐ kèm giải thích y khoa.
                    </div>
                  </button>
                  <button
                    type="button"
                    onClick={() => navigate('/exercise')}
                    style={{
                      textAlign: 'left',
                      padding: 12,
                      borderRadius: 12,
                      border: '1px solid var(--dc-border)',
                      background: '#FFFFFF',
                      cursor: 'pointer',
                    }}
                  >
                    <div style={{ fontWeight: 700, fontSize: 14, color: 'var(--dc-text-primary)' }}>
                      Bước 3: Tập vận động nhẹ & Hỏi AI
                    </div>
                    <div style={{ fontSize: 12.5, color: 'var(--dc-text-secondary)', marginTop: 4 }}>
                      Tập 4 bài an toàn tại nhà với camera hoặc hỏi đáp tri thức.
                    </div>
                  </button>
                </div>
              </section>
            )}

            {/* 3. 4 THẺ KPI CHI TIẾT */}
            <DashboardKpiGrid
              latestGlucose={data.recentGlucose[0] ?? null}
              glucoseStats={data.glucoseStats}
              todayLogs={data.todayLogs}
              healthProfile={data.healthProfile}
              safetyAlerts={data.safetyAlerts}
              progress={data.progress}
              onNavigate={navigate}
            />

            {/* 3b. HAI TRỤ CỘT AI: LUYỆN TẬP TUẦN (WHO 150 PHÚT) & TƯ VẤN TRI THỨC AI */}
            <section className="dc-grid-2">
              <div className="dc-card" style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8 }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                    <Dumbbell size={18} color="var(--dc-primary)" />
                    <h2 style={{ fontSize: 16 }}>Vận động tuần này (Mục tiêu WHO)</h2>
                  </div>
                  <button
                    type="button"
                    className="lc-side-action"
                    onClick={() => navigate('/exercise')}
                  >
                    Vào phòng tập
                    <ArrowRight size={13} />
                  </button>
                </div>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', fontSize: 13.5 }}>
                  <span>
                    <strong style={{ fontSize: 22, color: 'var(--dc-primary)' }}>
                      {data.exerciseStats?.total_duration_minutes ?? 0}
                    </strong>{' '}
                    / {data.exerciseStats?.weekly_goal_minutes ?? 150} phút
                  </span>
                  <span style={{ color: 'var(--dc-text-secondary)' }}>
                    {data.exerciseStats?.total_sessions ?? 0} buổi · {data.exerciseStats?.total_reps ?? 0} nhịp
                    {data.exerciseStats?.avg_posture_score != null
                      ? ` · Tư thế ${data.exerciseStats.avg_posture_score}%`
                      : ''}
                  </span>
                </div>
                <div style={{ height: 9, background: '#E2E8F0', borderRadius: 999, overflow: 'hidden' }}>
                  <div
                    style={{
                      width: `${Math.min(100, data.exerciseStats?.goal_progress_pct ?? 0)}%`,
                      height: '100%',
                      background: 'var(--dc-primary)',
                      borderRadius: 999,
                    }}
                  />
                </div>
                <div style={{ fontSize: 12.5, color: 'var(--dc-text-secondary)' }}>
                  Giám sát tư thế bằng MediaPipe Pose ngay trên trình duyệt — không lưu video, có hướng dẫn giọng nói.
                </div>
              </div>

              <div className="dc-card" style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8 }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                    <Bot size={18} color="var(--dc-secondary)" />
                    <h2 style={{ fontSize: 16 }}>Trợ lý Tư vấn Y khoa AI (RAG)</h2>
                  </div>
                  <button
                    type="button"
                    className="lc-side-action"
                    onClick={() => navigate('/ai-consultation')}
                  >
                    Đặt câu hỏi
                    <ArrowRight size={13} />
                  </button>
                </div>
                <p style={{ fontSize: 13.5, color: 'var(--dc-text-secondary)', margin: 0, lineHeight: 1.55 }}>
                  Hỏi đáp kiến thức dinh dưỡng, đường huyết và tập luyện có trích dẫn nguồn ADA, WHO, IDF và Bộ Y tế — tự động tham chiếu hồ sơ sức khỏe ẩn danh của bạn.
                </p>
                <div style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 12.5, color: 'var(--dc-primary)', fontWeight: 600, marginTop: 'auto' }}>
                  <CheckCircle2 size={15} />
                  <span>Không kê đơn, không chẩn đoán — luôn kèm trích dẫn nguồn xác thực</span>
                </div>
              </div>
            </section>

            {/* 4. THỰC ĐƠN HÔM NAY (4 BỮA) */}
            <TodayMealsSection
              todayPlan={data.todayPlan}
              todayLogs={data.todayLogs}
              onNavigate={navigate}
            />

            {/* 5. DANH MỤC THỰC PHẨM VIỆT NAM GỢI Ý */}
            <FeaturedFoodsSection foods={data.foods} onNavigate={navigate} />

            {/* 6. KHỐI CHI TIẾT 2 CỘT DƯỚI (7/12 + 5/12) */}
            <DashboardBottomSection
              recentGlucose={data.recentGlucose}
              onNavigate={navigate}
            />
          </>
        )}

        {/* Lưu ý phạm vi y khoa */}
        <footer className="lc-medical-note">
          <ShieldCheck size={16} color="#059669" style={{ flexShrink: 0 }} />
          <span>
            Thông tin dinh dưỡng và theo dõi chỉ số mang tính hỗ trợ tự quản lý đái tháo đường Type 2, không thay thế chẩn đoán hoặc phác đồ điều trị của bác sĩ.
          </span>
        </footer>
      </div>
    </AppLayout>
  );
}
