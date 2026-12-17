import { useCallback, useEffect, useMemo, useState, type FormEvent } from 'react';
import {
  Activity,
  ArrowDownRight,
  ArrowUpRight,
  Droplets,
  Edit3,
  Plus,
  Printer,
  ShieldCheck,
  Target,
  Trash2,
  TrendingUp,
} from 'lucide-react';
import { AppLayout } from '../components/layout/AppLayout';
import { useAuth } from '../context/AuthContext';
import { PrimaryButton, SecondaryButton } from '../components/ui/Buttons';
import { StatCard, WarningCard } from '../components/ui/Cards';
import { StatusBadge } from '../components/ui/Badges';
import { FormField } from '../components/ui/FormControls';
import { EmptyState, LoadingSkeleton } from '../components/ui/Feedback';
import { PageHeader } from '../components/ui/NavigationUI';
import { exerciseApi } from '../services/exerciseApi';
import { glucoseApi } from '../services/glucoseApi';
import { healthProfileApi, progressApi } from '../services/nutritionApi';
import type { ExerciseWeeklyStats } from '../types/exercise';
import type {
  GlucoseRecord,
  GlucoseStats,
  GlucoseUnitType,
  MeasurementContextType,
} from '../types/glucose';
import type { HealthProfile, NutritionProgressResponse } from '../types/nutrition';

const MGDL_PER_MMOL = 18.0182;

const CONTEXT_OPTIONS: Array<{ value: MeasurementContextType; label: string }> = [
  { value: 'fasting', label: 'Lúc đói (Sáng)' },
  { value: 'before_meal', label: 'Trước bữa ăn' },
  { value: 'after_meal', label: 'Sau ăn 2 giờ' },
  { value: 'random', label: 'Đo bất kỳ' },
  { value: 'other', label: 'Khác' },
];

const CONTEXT_LABEL_MAP: Record<MeasurementContextType, string> = {
  fasting: 'Lúc đói',
  before_meal: 'Trước ăn',
  after_meal: 'Sau ăn 2 giờ',
  random: 'Đo bất kỳ',
  other: 'Khác',
};

function toLocalDateTimeInput(date: Date): string {
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

function convertValue(value: number, from: GlucoseUnitType, to: GlucoseUnitType): number {
  if (from === to) return value;
  if (from === 'mmol/L' && to === 'mg/dL') return Number((value * MGDL_PER_MMOL).toFixed(1));
  return Number((value / MGDL_PER_MMOL).toFixed(2));
}

function classifyGlucose(
  value: number,
  unit: GlucoseUnitType,
  context: MeasurementContextType | null
): { label: string; tone: 'danger' | 'warning' | 'success' } {
  const mmol = unit === 'mmol/L' ? value : value / MGDL_PER_MMOL;
  if (mmol < 3.9) {
    return { label: 'Thấp (Hạ ĐH)', tone: 'danger' };
  }
  const upperNormal = context === 'after_meal' ? 10.0 : 7.2;
  if (mmol <= upperNormal) {
    return { label: 'Bình thường', tone: 'success' };
  }
  if (mmol >= 13.9) {
    return { label: 'Rất cao', tone: 'danger' };
  }
  return { label: 'Cao', tone: 'warning' };
}

function formatDateTimeVi(iso: string): string {
  try {
    return new Date(iso).toLocaleString('vi-VN', {
      day: '2-digit',
      month: '2-digit',
      year: 'numeric',
      hour: '2-digit',
      minute: '2-digit',
    });
  } catch {
    return iso;
  }
}

export function HealthTrackingPage() {
  const { user } = useAuth();

  // Display unit & filter
  const [displayUnit, setDisplayUnit] = useState<GlucoseUnitType>('mmol/L');
  const [filterContext, setFilterContext] = useState<MeasurementContextType | ''>('');

  // Server data
  const [loading, setLoading] = useState(true);
  const [records, setRecords] = useState<GlucoseRecord[]>([]);
  const [stats, setStats] = useState<GlucoseStats | null>(null);
  const [profile, setProfile] = useState<HealthProfile | null>(null);
  const [exerciseStats, setExerciseStats] = useState<ExerciseWeeklyStats | null>(null);
  const [nutritionProgress, setNutritionProgress] = useState<NutritionProgressResponse | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);

  // Create form state
  const [valueInput, setValueInput] = useState('');
  const [unitInput, setUnitInput] = useState<GlucoseUnitType>('mmol/L');
  const [contextInput, setContextInput] = useState<MeasurementContextType>('fasting');
  const [measuredAtInput, setMeasuredAtInput] = useState(() => toLocalDateTimeInput(new Date()));
  const [noteInput, setNoteInput] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [formFeedback, setFormFeedback] = useState<{ type: 'success' | 'error'; msg: string } | null>(null);

  // Edit modal state
  const [editingRecord, setEditingRecord] = useState<GlucoseRecord | null>(null);
  const [editValue, setEditValue] = useState('');
  const [editUnit, setEditUnit] = useState<GlucoseUnitType>('mmol/L');
  const [editContext, setEditContext] = useState<MeasurementContextType>('fasting');
  const [editMeasuredAt, setEditMeasuredAt] = useState('');
  const [editNote, setEditNote] = useState('');
  const [editSaving, setEditSaving] = useState(false);
  const [editError, setEditError] = useState<string | null>(null);

  // Delete confirmation modal state
  const [deletingRecord, setDeletingRecord] = useState<GlucoseRecord | null>(null);
  const [deletingBusy, setDeletingBusy] = useState(false);

  // Chart hover state
  const [hoverPoint, setHoverPoint] = useState<{
    record: GlucoseRecord;
    convertedValue: number;
  } | null>(null);

  const loadData = useCallback(
    async (userId: string, unit: GlucoseUnitType, ctx: MeasurementContextType | '') => {
      setLoading(true);
      setLoadError(null);
      try {
        const [listRes, statsRes, hpRes, exRes, progRes] = await Promise.all([
          glucoseApi.listByUser(userId, {
            context: ctx || undefined,
            limit: 100,
          }),
          glucoseApi.getStats(userId, unit),
          healthProfileApi.getMe().catch(() => null),
          exerciseApi.getStats(7).catch(() => null),
          progressApi.getProgress().catch(() => null),
        ]);
        setRecords(listRes);
        setStats(statsRes);
        setProfile(hpRes);
        setExerciseStats(exRes);
        setNutritionProgress(progRes);
      } catch (err) {
        setLoadError(
          err instanceof Error ? err.message : 'Không thể tải dữ liệu đường huyết. Vui lòng thử lại.'
        );
      } finally {
        setLoading(false);
      }
    },
    []
  );

  useEffect(() => {
    if (!user) return;
    void loadData(user.id, displayUnit, filterContext);
  }, [user, displayUnit, filterContext, loadData]);

  const validateGlucoseNumber = (raw: string, unit: GlucoseUnitType): string | null => {
    const num = Number(raw);
    if (!raw.trim() || Number.isNaN(num) || num <= 0) {
      return 'Vui lòng nhập chỉ số đường huyết lớn hơn 0.';
    }
    if (unit === 'mmol/L' && (num < 1.0 || num > 45.0)) {
      return 'Giá trị theo mmol/L thông thường nằm trong khoảng 1.0 – 45.0 mmol/L.';
    }
    if (unit === 'mg/dL' && (num < 20 || num > 800)) {
      return 'Giá trị theo mg/dL thông thường nằm trong khoảng 20 – 800 mg/dL.';
    }
    if (num > 1000) {
      return 'Giá trị không được vượt quá 1000.';
    }
    return null;
  };

  const handleCreate = async (e: FormEvent) => {
    e.preventDefault();
    if (!user) return;
    setFormFeedback(null);

    const errMsg = validateGlucoseNumber(valueInput, unitInput);
    if (errMsg) {
      setFormFeedback({ type: 'error', msg: errMsg });
      return;
    }

    setSubmitting(true);
    try {
      await glucoseApi.create({
        user_id: user.id,
        glucose_value: Number(Number(valueInput).toFixed(2)),
        unit: unitInput,
        measurement_context: contextInput,
        measured_at: measuredAtInput ? new Date(measuredAtInput).toISOString() : undefined,
        note: noteInput.trim() || null,
      });

      setValueInput('');
      setNoteInput('');
      setMeasuredAtInput(toLocalDateTimeInput(new Date()));
      setFormFeedback({
        type: 'success',
        msg: 'Đã ghi nhận chỉ số đường huyết thành công.',
      });
      await loadData(user.id, displayUnit, filterContext);
    } catch (err) {
      setFormFeedback({
        type: 'error',
        msg: err instanceof Error ? err.message : 'Không thể lưu chỉ số đường huyết.',
      });
    } finally {
      setSubmitting(false);
    }
  };

  const openEditModal = (rec: GlucoseRecord) => {
    setEditingRecord(rec);
    setEditValue(String(rec.glucose_value));
    setEditUnit(rec.unit);
    setEditContext(rec.measurement_context || 'fasting');
    setEditMeasuredAt(toLocalDateTimeInput(new Date(rec.measured_at)));
    setEditNote(rec.note || '');
    setEditError(null);
  };

  const handleUpdate = async (e: FormEvent) => {
    e.preventDefault();
    if (!user || !editingRecord) return;
    setEditError(null);

    const errMsg = validateGlucoseNumber(editValue, editUnit);
    if (errMsg) {
      setEditError(errMsg);
      return;
    }

    setEditSaving(true);
    try {
      await glucoseApi.update(editingRecord.id, {
        glucose_value: Number(Number(editValue).toFixed(2)),
        unit: editUnit,
        measurement_context: editContext,
        measured_at: editMeasuredAt ? new Date(editMeasuredAt).toISOString() : undefined,
        note: editNote.trim() || null,
      });
      setEditingRecord(null);
      await loadData(user.id, displayUnit, filterContext);
    } catch (err) {
      setEditError(err instanceof Error ? err.message : 'Không thể cập nhật bản ghi.');
    } finally {
      setEditSaving(false);
    }
  };

  const handleConfirmDelete = async () => {
    if (!user || !deletingRecord) return;
    setDeletingBusy(true);
    try {
      await glucoseApi.remove(deletingRecord.id);
      setDeletingRecord(null);
      await loadData(user.id, displayUnit, filterContext);
    } catch (err) {
      setLoadError(err instanceof Error ? err.message : 'Không thể xóa bản ghi.');
    } finally {
      setDeletingBusy(false);
    }
  };

  // Prepare chronological chart series (oldest -> newest) normalized to displayUnit
  const chartPoints = useMemo(() => {
    return [...records]
      .sort((a, b) => new Date(a.measured_at).getTime() - new Date(b.measured_at).getTime())
      .map((rec) => ({
        record: rec,
        convertedValue: convertValue(rec.glucose_value, rec.unit, displayUnit),
      }));
  }, [records, displayUnit]);

  if (!user) return null;

  const avgStatus =
    stats?.avg_value != null
      ? classifyGlucose(stats.avg_value, stats.unit, null)
      : null;

  // SVG chart layout
  const chartW = 640;
  const chartH = 210;
  const padL = 46;
  const padR = 20;
  const padT = 18;
  const padB = 34;
  const innerW = chartW - padL - padR;
  const innerH = chartH - padT - padB;

  const targetLow = displayUnit === 'mmol/L' ? 3.9 : 70;
  const targetHigh = displayUnit === 'mmol/L' ? 10.0 : 180;

  const rawValues = chartPoints.map((p) => p.convertedValue);
  const minVal =
    rawValues.length > 0
      ? Math.max(0, Math.min(...rawValues, targetLow) - (displayUnit === 'mmol/L' ? 1 : 15))
      : displayUnit === 'mmol/L'
        ? 3
        : 50;
  const maxVal =
    rawValues.length > 0
      ? Math.max(...rawValues, targetHigh) + (displayUnit === 'mmol/L' ? 1.5 : 25)
      : displayUnit === 'mmol/L'
        ? 12
        : 220;
  const spanVal = Math.max(1, maxVal - minVal);

  const yFor = (v: number) => padT + innerH - ((v - minVal) / spanVal) * innerH;
  const xFor = (idx: number, total: number) =>
    total <= 1 ? padL + innerW / 2 : padL + (idx / (total - 1)) * innerW;

  const bandTop = yFor(targetHigh);
  const bandBottom = yFor(targetLow);

  const latestRecord = records[0] ?? null;
  const latestMmol = latestRecord
    ? latestRecord.unit === 'mmol/L'
      ? latestRecord.glucose_value
      : latestRecord.glucose_value / MGDL_PER_MMOL
    : null;

  return (
    <AppLayout
      breadcrumbs={[
        { label: 'Diabetes Care', to: '/dashboard' },
        { label: 'Theo dõi sức khỏe' },
      ]}
    >
      {/* Printable Clinical Summary Header (visible when printing / saving PDF for doctor visit) */}
      <section className="dc-print-only dc-card" style={{ marginBottom: 16 }}>
        <h1 style={{ fontSize: 20, marginBottom: 4 }}>
          BÁO CÁO TỰ THEO DÕI ĐÁI THÁO ĐƯỜNG TYPE 2 — DIABETES CARE
        </h1>
        <div style={{ fontSize: 13, color: '#334155', marginBottom: 8 }}>
          Người bệnh: <strong>{user.full_name}</strong> ({user.email}) · Ngày xuất:{' '}
          <strong>{new Date().toLocaleDateString('vi-VN')}</strong>
        </div>
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: 8, fontSize: 12.5 }}>
          <div>
            <strong>Hồ sơ:</strong> BMI {profile?.bmi ?? '—'} · Mục tiêu{' '}
            {profile?.target_energy_kcal ? `${Math.round(profile.target_energy_kcal)} kcal/ngày` : '—'}
          </div>
          <div>
            <strong>Dinh dưỡng (30 ngày):</strong> Tuân thủ{' '}
            {nutritionProgress ? `${Math.round(nutritionProgress.summary.meal_logging_rate * 100)}%` : '—'} (
            {nutritionProgress?.summary.total_meals_logged ?? 0} bữa đã ghi)
          </div>
          <div>
            <strong>Vận động (7 ngày):</strong> {exerciseStats?.total_duration_minutes ?? 0} / 150 phút WHO (
            {exerciseStats?.total_sessions ?? 0} buổi)
          </div>
        </div>
      </section>

      <PageHeader
        title="Theo dõi đường huyết"
        subtitle="Ghi nhận, thống kê TIR / GMI và xuất báo cáo tái khám cho người bệnh ĐTĐ Type 2"
        actions={
          <div className="dc-no-print" style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
            <span style={{ fontSize: 13, color: 'var(--dc-text-secondary)' }}>Đơn vị hiển thị:</span>
            <SecondaryButton
              size="sm"
              variant={displayUnit === 'mmol/L' ? 'blue' : 'default'}
              onClick={() => setDisplayUnit('mmol/L')}
            >
              mmol/L
            </SecondaryButton>
            <SecondaryButton
              size="sm"
              variant={displayUnit === 'mg/dL' ? 'blue' : 'default'}
              onClick={() => setDisplayUnit('mg/dL')}
            >
              mg/dL
            </SecondaryButton>
            <PrimaryButton
              size="sm"
              icon={<Printer size={14} />}
              onClick={() => window.print()}
            >
              In / Xuất PDF tái khám
            </PrimaryButton>
          </div>
        }
      />

      {/* Immediate Closed-Loop Emergency Guidance for Hypoglycemia / Severe Hyperglycemia */}
      {latestMmol !== null && latestMmol < 3.9 && latestRecord && (
        <WarningCard level="critical" title="CẢNH BÁO HẠ ĐƯỜNG HUYẾT (< 3,9 mmol/L) — ÁP DỤNG QUY TẮC 15–15">
          Chỉ số đo gần nhất là <strong>{latestRecord.glucose_value} {latestRecord.unit}</strong> (
          {formatDateTimeVi(latestRecord.measured_at)}). Hãy <strong>ngừng ngay mọi vận động</strong>, bổ sung ngay{' '}
          <strong>15g đường hấp thu nhanh</strong> (1/2 ly nước trái cây, 3–4 viên đường glucose hoặc 1 thìa mật ong), nghỉ ngơi và đo lại sau 15 phút. Nếu không cải thiện, hãy liên hệ cơ sở y tế ngay.
        </WarningCard>
      )}

      {latestMmol !== null && latestMmol >= 13.9 && latestRecord && (
        <WarningCard level="critical" title="CẢNH BÁO ĐƯỜNG HUYẾT RẤT CAO (>= 13,9 mmol/L)">
          Chỉ số đo gần nhất là <strong>{latestRecord.glucose_value} {latestRecord.unit}</strong> (
          {formatDateTimeVi(latestRecord.measured_at)}). Tránh tập thể dục cường độ mạnh khi đường huyết cao, uống đủ nước lọc và liên hệ bác sĩ điều trị nếu xuất hiện mệt lả, buồn nôn hoặc khó thở.
        </WarningCard>
      )}

      <WarningCard level="info" title="Ngưỡng tham khảo tự theo dõi (ADA / Bộ Y tế)">
        Đường huyết đói/trước ăn mục tiêu: <strong>3.9 – 7.2 mmol/L (70 – 130 mg/dL)</strong> · Sau ăn 2 giờ:{' '}
        <strong>&lt; 10.0 mmol/L (&lt; 180 mg/dL)</strong>. Nếu đường huyết &lt; 3.9 mmol/L hoặc &ge; 13.9 mmol/L kèm
        triệu chứng bất thường, hãy liên hệ bác sĩ hoặc cơ sở y tế ngay.
      </WarningCard>

      {loadError && (
        <WarningCard level="error" title="Không tải được dữ liệu đường huyết">
          {loadError}
        </WarningCard>
      )}

      {/* 1. Stats Cards + Clinical Diabetes Metrics (TIR, Fasting vs Post-meal, GMI) */}
      {loading ? (
        <LoadingSkeleton rows={3} />
      ) : (
        <>
          <section className="dc-grid-4">
            <StatCard
              label="Đường huyết trung bình"
              value={stats?.avg_value != null ? stats.avg_value : 'Chưa có'}
              unit={stats?.avg_value != null ? stats.unit : undefined}
              subtitle={avgStatus ? `Đánh giá chung: ${avgStatus.label}` : 'Chưa có lần đo nào'}
              icon={<Droplets size={18} />}
              tone={
                avgStatus?.tone === 'success'
                  ? 'primary'
                  : avgStatus?.tone === 'warning' || avgStatus?.tone === 'danger'
                    ? 'warning'
                    : 'secondary'
              }
            />
            <StatCard
              label="Tỷ lệ đạt mục tiêu (TIR)"
              value={stats?.time_in_range_pct != null ? `${stats.time_in_range_pct}%` : '—'}
              subtitle="Trong khoảng 3.9 – 10.0 mmol/L (Mục tiêu >= 70%)"
              icon={<Target size={18} />}
              tone={
                stats?.time_in_range_pct != null && stats.time_in_range_pct >= 70
                  ? 'primary'
                  : 'warning'
              }
            />
            <StatCard
              label="Đói TB / Sau ăn 2h TB"
              value={
                stats?.fasting_avg != null || stats?.post_meal_avg != null
                  ? `${stats?.fasting_avg ?? '—'} / ${stats?.post_meal_avg ?? '—'}`
                  : '—'
              }
              unit={stats?.fasting_avg != null || stats?.post_meal_avg != null ? stats.unit : undefined}
              subtitle="Tách riêng lúc đói (< 7.2) & sau ăn (< 10.0)"
              icon={<ShieldCheck size={18} />}
              tone="secondary"
            />
            <StatCard
              label="HbA1c ước tính (GMI)"
              value={stats?.estimated_hba1c != null ? `${stats.estimated_hba1c}%` : 'Cần >= 3 lần đo'}
              subtitle={
                stats && stats.count > 0
                  ? `Từ ${stats.count} lần đo (Min ${stats.min_value} · Max ${stats.max_value} ${stats.unit})`
                  : 'Công thức GMI tham khảo (không thay xét nghiệm)'
              }
              icon={<Activity size={18} />}
              tone="primary"
            />
          </section>

          <section className="dc-grid-2 dc-no-print" style={{ marginTop: -4 }}>
            <div className="dc-card dc-card-compact" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', fontSize: 13.5 }}>
              <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6, color: 'var(--dc-text-secondary)' }}>
                <ArrowUpRight size={15} color="#D97706" />
                Số lần rất cao (&ge; 13.9 mmol/L):
              </span>
              <strong>{stats?.hyper_count ?? 0} lần</strong>
            </div>
            <div className="dc-card dc-card-compact" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', fontSize: 13.5 }}>
              <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6, color: 'var(--dc-text-secondary)' }}>
                <ArrowDownRight size={15} color="#DC2626" />
                Số lần hạ đường huyết (&lt; 3.9 mmol/L):
              </span>
              <strong>{stats?.hypo_count ?? 0} lần</strong>
            </div>
          </section>
        </>
      )}

      {/* 2. Create Form + 3. Trend Chart */}
      <div className="dc-split-main">
        {/* Form ghi nhận mới */}
        <form
          onSubmit={handleCreate}
          className="dc-card"
          style={{ display: 'flex', flexDirection: 'column', gap: 16 }}
        >
          <h2 style={{ fontSize: 17 }}>Ghi nhận chỉ số đường huyết mới</h2>

          {formFeedback && (
            <WarningCard
              level={formFeedback.type === 'success' ? 'success' : 'error'}
              title={formFeedback.type === 'success' ? 'Lưu thành công' : 'Kiểm tra lại dữ liệu'}
            >
              {formFeedback.msg}
            </WarningCard>
          )}

          <div className="dc-grid-2">
            <FormField label="Giá trị đường huyết" required>
              <input
                type="number"
                step="0.1"
                className="dc-input"
                placeholder={unitInput === 'mmol/L' ? 'Ví dụ: 6.4' : 'Ví dụ: 115'}
                value={valueInput}
                onChange={(e) => setValueInput(e.target.value)}
                disabled={submitting}
              />
            </FormField>

            <FormField label="Đơn vị đo" required>
              <select
                className="dc-select"
                value={unitInput}
                onChange={(e) => setUnitInput(e.target.value as GlucoseUnitType)}
                disabled={submitting}
              >
                <option value="mmol/L">mmol/L</option>
                <option value="mg/dL">mg/dL</option>
              </select>
            </FormField>
          </div>

          <div className="dc-grid-2">
            <FormField label="Thời điểm đo">
              <select
                className="dc-select"
                value={contextInput}
                onChange={(e) => setContextInput(e.target.value as MeasurementContextType)}
                disabled={submitting}
              >
                {CONTEXT_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </select>
            </FormField>

            <FormField label="Thời gian đo">
              <input
                type="datetime-local"
                className="dc-input"
                value={measuredAtInput}
                onChange={(e) => setMeasuredAtInput(e.target.value)}
                disabled={submitting}
              />
            </FormField>
          </div>

          <FormField label="Ghi chú (tùy chọn)">
            <input
              className="dc-input"
              placeholder="Ví dụ: Sau ăn trưa cơm gạo lứt, đi bộ 20 phút..."
              value={noteInput}
              onChange={(e) => setNoteInput(e.target.value)}
              disabled={submitting}
            />
          </FormField>

          <div style={{ display: 'flex', justifyContent: 'flex-end' }}>
            <PrimaryButton type="submit" loading={submitting} icon={<Plus size={16} />}>
              Lưu chỉ số
            </PrimaryButton>
          </div>
        </form>

        {/* Biểu đồ xu hướng đường huyết (SVG) */}
        <section className="dc-card" style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 8 }}>
            <div>
              <h2 style={{ fontSize: 17 }}>Biểu đồ xu hướng đường huyết ({displayUnit})</h2>
              <span style={{ fontSize: 12.5, color: 'var(--dc-text-secondary)' }}>
                Vùng xanh nhạt: khoảng tham khảo {targetLow} – {targetHigh} {displayUnit}
              </span>
            </div>
            <StatusBadge tone="info">
              <TrendingUp size={13} />
              <span>{chartPoints.length} điểm đo</span>
            </StatusBadge>
          </div>

          {chartPoints.length === 0 ? (
            <EmptyState
              icon={<Droplets size={24} />}
              title="Chưa có dữ liệu đường huyết"
              description="Nhập chỉ số đo đầu tiên ở biểu mẫu bên cạnh để hiển thị biểu đồ xu hướng theo thời gian."
            />
          ) : (
            <div style={{ overflowX: 'auto' }}>
              <svg viewBox={`0 0 ${chartW} ${chartH}`} style={{ width: '100%', minWidth: 360, height: 220 }}>
                {/* Vùng an toàn tham khảo */}
                <rect
                  x={padL}
                  y={Math.max(padT, bandTop)}
                  width={innerW}
                  height={Math.max(0, Math.min(padT + innerH, bandBottom) - Math.max(padT, bandTop))}
                  fill="rgba(22, 134, 90, 0.09)"
                />
                {/* Trục tọa độ */}
                <line x1={padL} y1={padT} x2={padL} y2={padT + innerH} stroke="#CBD5E1" />
                <line x1={padL} y1={padT + innerH} x2={chartW - padR} y2={padT + innerH} stroke="#CBD5E1" />

                <text x={4} y={padT + 8} fontSize={10.5} fill="#64748B">
                  {maxVal.toFixed(displayUnit === 'mmol/L' ? 1 : 0)}
                </text>
                <text x={4} y={yFor(targetHigh) + 4} fontSize={10} fill="#16865A">
                  {targetHigh}
                </text>
                <text x={4} y={padT + innerH} fontSize={10.5} fill="#64748B">
                  {minVal.toFixed(displayUnit === 'mmol/L' ? 1 : 0)}
                </text>

                {chartPoints.length > 1 && (
                  <polyline
                    fill="none"
                    stroke="#0284C7"
                    strokeWidth={2.5}
                    points={chartPoints
                      .map((pt, i) => `${xFor(i, chartPoints.length)},${yFor(pt.convertedValue)}`)
                      .join(' ')}
                  />
                )}

                {chartPoints.map((pt, i) => {
                  const x = xFor(i, chartPoints.length);
                  const y = yFor(pt.convertedValue);
                  const cls = classifyGlucose(
                    pt.record.glucose_value,
                    pt.record.unit,
                    pt.record.measurement_context
                  );
                  const dotColor =
                    cls.tone === 'success'
                      ? '#16865A'
                      : cls.tone === 'warning'
                        ? '#D97706'
                        : '#DC2626';
                  const showLabel =
                    chartPoints.length <= 7 ||
                    i === 0 ||
                    i === chartPoints.length - 1 ||
                    i % Math.ceil(chartPoints.length / 6) === 0;
                  const shortDate = new Date(pt.record.measured_at).toLocaleDateString('vi-VN', {
                    day: '2-digit',
                    month: '2-digit',
                  });

                  return (
                    <g
                      key={pt.record.id}
                      onMouseEnter={() => setHoverPoint(pt)}
                      onMouseLeave={() => setHoverPoint(null)}
                      style={{ cursor: 'pointer' }}
                    >
                      <circle cx={x} cy={y} r={5} fill={dotColor} stroke="#ffffff" strokeWidth={2} />
                      {showLabel && (
                        <text x={x - 16} y={chartH - 12} fontSize={10} fill="#64748B">
                          {shortDate}
                        </text>
                      )}
                    </g>
                  );
                })}
              </svg>

              {hoverPoint && (
                <div
                  style={{
                    fontSize: 13,
                    padding: '8px 12px',
                    borderRadius: 8,
                    background: 'var(--dc-surface-subtle)',
                    border: '1px solid var(--dc-border)',
                    marginTop: 6,
                  }}
                >
                  <strong>
                    {hoverPoint.convertedValue} {displayUnit}
                  </strong>{' '}
                  · {formatDateTimeVi(hoverPoint.record.measured_at)} ·{' '}
                  {hoverPoint.record.measurement_context
                    ? CONTEXT_LABEL_MAP[hoverPoint.record.measurement_context]
                    : 'Không rõ thời điểm'}
                  {hoverPoint.record.note ? ` — "${hoverPoint.record.note}"` : ''}
                </div>
              )}
            </div>
          )}
        </section>
      </div>

      {/* 4. History Table */}
      <section className="dc-card" style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 12 }}>
          <div>
            <h2 style={{ fontSize: 17 }}>Lịch sử đo đường huyết</h2>
            <span style={{ fontSize: 13, color: 'var(--dc-text-secondary)' }}>
              Hiển thị mới nhất lên đầu · Tổng {records.length} bản ghi
            </span>
          </div>

          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <span style={{ fontSize: 13, color: 'var(--dc-text-secondary)' }}>Lọc thời điểm:</span>
            <select
              className="dc-select"
              style={{ width: 190, minHeight: 36 }}
              value={filterContext}
              onChange={(e) => setFilterContext(e.target.value as MeasurementContextType | '')}
            >
              <option value="">Tất cả thời điểm</option>
              {CONTEXT_OPTIONS.map((opt) => (
                <option key={opt.value} value={opt.value}>
                  {opt.label}
                </option>
              ))}
            </select>
          </div>
        </div>

        {records.length === 0 ? (
          <EmptyState
            icon={<Activity size={24} />}
            title="Chưa có bản ghi đường huyết nào"
            description={
              filterContext
                ? 'Không có bản ghi nào khớp bộ lọc thời điểm đang chọn.'
                : 'Hãy ghi nhận lần đo đầu tiên ở biểu mẫu phía trên để bắt đầu theo dõi.'
            }
          />
        ) : (
          <div className="dc-table-wrap">
            <table className="dc-table">
              <thead>
                <tr>
                  <th>Thời gian đo</th>
                  <th>Chỉ số</th>
                  <th>Đánh giá</th>
                  <th>Thời điểm</th>
                  <th>Ghi chú</th>
                  <th style={{ textAlign: 'right' }}>Thao tác</th>
                </tr>
              </thead>
              <tbody>
                {records.map((rec) => {
                  const status = classifyGlucose(
                    rec.glucose_value,
                    rec.unit,
                    rec.measurement_context
                  );
                  return (
                    <tr key={rec.id}>
                      <td>{formatDateTimeVi(rec.measured_at)}</td>
                      <td>
                        <strong>
                          {rec.glucose_value} {rec.unit}
                        </strong>
                      </td>
                      <td>
                        <StatusBadge tone={status.tone}>{status.label}</StatusBadge>
                      </td>
                      <td>
                        {rec.measurement_context
                          ? CONTEXT_LABEL_MAP[rec.measurement_context]
                          : '—'}
                      </td>
                      <td style={{ color: 'var(--dc-text-secondary)', maxWidth: 260 }}>
                        {rec.note || '—'}
                      </td>
                      <td>
                        <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 6 }}>
                          <SecondaryButton
                            size="sm"
                            icon={<Edit3 size={14} />}
                            onClick={() => openEditModal(rec)}
                          >
                            Sửa
                          </SecondaryButton>
                          <SecondaryButton
                            size="sm"
                            icon={<Trash2 size={14} />}
                            onClick={() => setDeletingRecord(rec)}
                          >
                            Xóa
                          </SecondaryButton>
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {/* Edit Modal */}
      {editingRecord && (
        <div className="dc-modal-backdrop" role="dialog" aria-modal="true">
          <form
            onSubmit={handleUpdate}
            className="dc-modal"
            style={{ maxWidth: 520, display: 'flex', flexDirection: 'column', gap: 14 }}
          >
            <h3 style={{ fontSize: 18 }}>Chỉnh sửa bản ghi đường huyết</h3>

            {editError && (
              <WarningCard level="error" title="Lỗi cập nhật">
                {editError}
              </WarningCard>
            )}

            <div className="dc-grid-2">
              <FormField label="Giá trị" required>
                <input
                  type="number"
                  step="0.1"
                  className="dc-input"
                  value={editValue}
                  onChange={(e) => setEditValue(e.target.value)}
                  disabled={editSaving}
                />
              </FormField>
              <FormField label="Đơn vị" required>
                <select
                  className="dc-select"
                  value={editUnit}
                  onChange={(e) => setEditUnit(e.target.value as GlucoseUnitType)}
                  disabled={editSaving}
                >
                  <option value="mmol/L">mmol/L</option>
                  <option value="mg/dL">mg/dL</option>
                </select>
              </FormField>
            </div>

            <div className="dc-grid-2">
              <FormField label="Thời điểm đo">
                <select
                  className="dc-select"
                  value={editContext}
                  onChange={(e) => setEditContext(e.target.value as MeasurementContextType)}
                  disabled={editSaving}
                >
                  {CONTEXT_OPTIONS.map((opt) => (
                    <option key={opt.value} value={opt.value}>
                      {opt.label}
                    </option>
                  ))}
                </select>
              </FormField>
              <FormField label="Thời gian đo">
                <input
                  type="datetime-local"
                  className="dc-input"
                  value={editMeasuredAt}
                  onChange={(e) => setEditMeasuredAt(e.target.value)}
                  disabled={editSaving}
                />
              </FormField>
            </div>

            <FormField label="Ghi chú">
              <input
                className="dc-input"
                value={editNote}
                onChange={(e) => setEditNote(e.target.value)}
                disabled={editSaving}
              />
            </FormField>

            <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 10, marginTop: 6 }}>
              <SecondaryButton
                onClick={() => setEditingRecord(null)}
                disabled={editSaving}
              >
                Hủy
              </SecondaryButton>
              <PrimaryButton type="submit" loading={editSaving}>
                Lưu thay đổi
              </PrimaryButton>
            </div>
          </form>
        </div>
      )}

      {/* Delete Confirmation Modal */}
      {deletingRecord && (
        <div className="dc-modal-backdrop" role="dialog" aria-modal="true">
          <div
            className="dc-modal"
            style={{ maxWidth: 440, display: 'flex', flexDirection: 'column', gap: 14 }}
          >
            <h3 style={{ fontSize: 18 }}>Xác nhận xóa bản ghi</h3>
            <p style={{ fontSize: 14, color: 'var(--dc-text-secondary)' }}>
              Bạn có chắc muốn xóa bản ghi đường huyết{' '}
              <strong>
                {deletingRecord.glucose_value} {deletingRecord.unit}
              </strong>{' '}
              đo lúc {formatDateTimeVi(deletingRecord.measured_at)}? Thao tác này không thể hoàn tác.
            </p>
            <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 10 }}>
              <SecondaryButton
                onClick={() => setDeletingRecord(null)}
                disabled={deletingBusy}
              >
                Hủy
              </SecondaryButton>
              <PrimaryButton loading={deletingBusy} onClick={handleConfirmDelete}>
                Xác nhận xóa
              </PrimaryButton>
            </div>
          </div>
        </div>
      )}
    </AppLayout>
  );
}
