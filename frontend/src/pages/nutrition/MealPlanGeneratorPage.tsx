import { useEffect, useState, type FormEvent } from 'react';
import { useNavigate } from 'react-router-dom';
import { ShieldAlert, Sparkles } from 'lucide-react';
import { AppLayout } from '../../components/layout/AppLayout';
import { useAuth } from '../../context/AuthContext';
import { PrimaryButton, SecondaryButton } from '../../components/ui/Buttons';
import { WarningCard } from '../../components/ui/Cards';
import { FormField } from '../../components/ui/FormControls';
import { StatusBadge } from '../../components/ui/Badges';
import { PageHeader } from '../../components/ui/NavigationUI';
import {
  healthProfileApi,
  nutritionBackendApi,
} from '../../services/nutritionApi';
import type {
  HealthProfile,
  HealthProfileCompleteness,
  MealType,
  NutritionGoalType,
} from '../../types/nutrition';

const MEAL_OPTIONS: Array<{ value: MealType; label: string }> = [
  { value: 'breakfast', label: 'Bữa sáng' },
  { value: 'lunch', label: 'Bữa trưa' },
  { value: 'dinner', label: 'Bữa tối' },
  { value: 'snack', label: 'Bữa phụ' },
];

const MISSING_FIELD_LABELS: Record<string, string> = {
  date_of_birth: 'Ngày sinh',
  sex: 'Giới tính',
  height_cm: 'Chiều cao',
  weight_kg: 'Cân nặng',
  activity_level: 'Mức vận động',
};

const SEX_LABELS: Record<string, string> = {
  male: 'Nam',
  female: 'Nữ',
  other: 'Khác',
};

const ACTIVITY_LABELS: Record<string, string> = {
  sedentary: 'Ít vận động',
  light: 'Vận động nhẹ',
  moderate: 'Vận động vừa',
  active: 'Vận động nhiều',
  very_active: 'Vận động rất nhiều',
};

const DIET_LABELS: Record<string, string> = {
  normal: 'Cân bằng (Plate Method)',
  vegetarian: 'Ăn chay',
  vegan: 'Thuần chay',
  low_carb: 'Giảm tinh bột (Low Carb)',
  low_sodium: 'Ít muối (Low Sodium)',
};

const ALLERGY_LABELS: Record<string, string> = {
  shellfish: 'Hải sản có vỏ',
  fish: 'Cá',
  seafood: 'Hải sản chung',
  egg: 'Trứng',
  dairy: 'Sữa & chế phẩm sữa',
  soy: 'Đậu nành',
  peanut: 'Đậu phộng',
  tree_nut: 'Hạt cây',
  gluten: 'Gluten',
  sesame: 'Mè (vừng)',
};

const COMORBIDITY_LABELS: Record<string, string> = {
  type2_diabetes: 'Đái tháo đường Type 2',
  hypertension: 'Tăng huyết áp',
  ckd: 'Bệnh thận mạn (CKD)',
  dyslipidemia: 'Rối loạn mỡ máu',
  retinopathy: 'Bệnh võng mạc ĐTĐ',
  neuropathy: 'Thần kinh ngoại biên',
};

function todayStr(): string {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
}

export function MealPlanGeneratorPage() {
  const { user } = useAuth();
  const navigate = useNavigate();

  const [profile, setProfile] = useState<HealthProfile | null>(null);
  const [completeness, setCompleteness] = useState<HealthProfileCompleteness | null>(null);
  const [date, setDate] = useState(todayStr());
  const [diet, setDiet] = useState('normal');
  const [goal, setGoal] = useState<NutritionGoalType>('maintenance');
  const [extraExcluded, setExtraExcluded] = useState('');
  const [selectedMeals, setSelectedMeals] = useState<MealType[]>(['breakfast', 'lunch', 'dinner', 'snack']);

  const [generating, setGenerating] = useState(false);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);
  const [abstentionError, setAbstentionError] = useState<{
    reasonCode?: string | null;
    message: string;
    notes?: string[];
    isCritical?: boolean;
  } | null>(null);

  useEffect(() => {
    if (!user) return;
    let active = true;
    Promise.all([
      healthProfileApi.getMe().catch(() => null),
      healthProfileApi.getCompleteness().catch(() => null),
    ]).then(([hp, comp]) => {
      if (!active) return;
      setProfile(hp);
      setCompleteness(comp);
      if (hp?.dietary_preference) setDiet(hp.dietary_preference);
      if (hp?.nutrition_goal) setGoal(hp.nutrition_goal);
    });
    return () => {
      active = false;
    };
  }, [user]);

  if (!user) return null;

  const profileAllergies = profile?.allergies ?? [];
  const profileComorbidities = profile?.comorbidities ?? [];
  const hasCKD = profileComorbidities.some(
    (c) => c.toLowerCase().includes('ckd') || c.toLowerCase().includes('bệnh thận')
  );
  const missingFields = (completeness?.missing_fields ?? []).map(
    (f) => MISSING_FIELD_LABELS[f] ?? f
  );

  const toggleMeal = (m: MealType) => {
    setSelectedMeals((prev) =>
      prev.includes(m) ? prev.filter((x) => x !== m) : [...prev, m]
    );
  };

  const handleGenerate = async (e: FormEvent) => {
    e.preventDefault();
    setAbstentionError(null);
    setStatusMsg(null);

    if (selectedMeals.length === 0) {
      setAbstentionError({
        message: 'Vui lòng chọn ít nhất 1 bữa ăn để tạo thực đơn.',
      });
      return;
    }

    setGenerating(true);
    setStatusMsg('Đang kiểm tra điều kiện an toàn và lập thực đơn phù hợp cho bạn...');

    try {
      const extraKeywords = extraExcluded
        .split(',')
        .map((s) => s.trim())
        .filter(Boolean);

      const hasHypertension = profileComorbidities.some(
        (c) => c.toLowerCase().includes('hypertension') || c.toLowerCase().includes('tăng huyết áp')
      );
      const activePref =
        diet !== 'normal' ? diet : hasHypertension ? 'low_sodium' : null;

      // Đồng bộ mục tiêu dinh dưỡng người dùng vừa chọn lên hồ sơ trước khi gọi Engine
      if (profile && profile.nutrition_goal !== goal) {
        const updatedHp = await healthProfileApi.upsertMe({ nutrition_goal: goal });
        setProfile(updatedHp);
      }

      const variationSeed = Math.floor(Date.now() / 1000) % 10000;
      const usedFoodIds: string[] = [];

      for (const mtype of selectedMeals) {
        const res = await nutritionBackendApi.recommendMeal({
          user_id: user.id,
          meal_type: mtype,
          dietary_preference: activePref,
          excluded_allergens: profileAllergies.length > 0 ? profileAllergies : null,
          excluded_keywords: extraKeywords.length > 0 ? extraKeywords : null,
          avoid_food_ids: usedFoodIds.length > 0 ? [...usedFoodIds] : null,
          variation_seed: variationSeed,
          target_date: date,
        });

        // Xử lý trực tiếp từ chối có chủ đích (HTTP 200 status="abstained") từ Backend Safety Guard
        if (res.status === 'abstained') {
          setAbstentionError({
            reasonCode: res.reason_code,
            message: res.meal_balance_evaluation,
            notes: res.safety_notes,
            isCritical: res.reason_code === 'CKD_SPECIALIST_REQUIRED',
          });
          return;
        }

        // Ghi nhận các món đã chọn ở bữa trước để bữa sau tránh lặp món
        for (const item of res.items) {
          if (item.category !== 'fat_oil' && !usedFoodIds.includes(item.food_id)) {
            usedFoodIds.push(item.food_id);
          }
        }
      }

      navigate(`/nutrition/daily?date=${encodeURIComponent(date)}`);
    } catch (err) {
      setAbstentionError({
        message:
          err instanceof Error
            ? err.message
            : 'Không thể tạo thực đơn đáp ứng các ràng buộc hiện tại.',
      });
    } finally {
      setGenerating(false);
      setStatusMsg(null);
    }
  };

  return (
    <AppLayout
      breadcrumbs={[
        { label: 'Diabetes Care', to: '/dashboard' },
        { label: 'Dinh dưỡng', to: '/nutrition' },
        { label: 'Tạo thực đơn AI' },
      ]}
    >
      <PageHeader
        title="Tạo thực đơn cá nhân hóa"
        subtitle="Chọn chế độ ăn và các bữa trong ngày để nhận gợi ý thực đơn phù hợp với hồ sơ của bạn"
      />

      {abstentionError && (
        <WarningCard
          level={abstentionError.isCritical ? 'critical' : 'error'}
          title="Tạm dừng tạo thực đơn tự động"
          action={
            <div style={{ display: 'flex', gap: 8 }}>
              <SecondaryButton size="sm" onClick={() => navigate('/nutrition/safety')}>
                Xem chi tiết cảnh báo an toàn
              </SecondaryButton>
              <SecondaryButton size="sm" onClick={() => navigate('/nutrition/profile')}>
                Kiểm tra hồ sơ
              </SecondaryButton>
            </div>
          }
        >
          <p>{abstentionError.message}</p>
          {abstentionError.notes && abstentionError.notes.length > 0 && (
            <ul style={{ margin: '8px 0 0', paddingLeft: 18 }}>
              {abstentionError.notes.map((n, idx) => (
                <li key={idx}>{n}</li>
              ))}
            </ul>
          )}
        </WarningCard>
      )}

      <div className="dc-split-main">
        <form onSubmit={handleGenerate} className="dc-card" style={{ display: 'flex', flexDirection: 'column', gap: 18 }}>
          <FormField label="Bước 1: Chọn ngày áp dụng thực đơn" required>
            <input
              type="date"
              className="dc-input"
              value={date}
              onChange={(e) => setDate(e.target.value)}
              disabled={generating}
            />
          </FormField>

          <FormField label="Bước 2: Chọn chế độ ăn">
            <select
              className="dc-select"
              value={diet}
              onChange={(e) => setDiet(e.target.value)}
              disabled={generating}
            >
              <option value="normal">Bình thường (Cân bằng theo Plate Method)</option>
              <option value="vegetarian">Ăn chay (Vegetarian)</option>
              <option value="vegan">Thuần chay (Vegan)</option>
              <option value="low_carb">Giảm tinh bột (Low Carb)</option>
              <option value="low_sodium">Ít muối (Low Sodium)</option>
            </select>
          </FormField>

          <FormField label="Bước 3: Chọn mục tiêu dinh dưỡng">
            <select
              className="dc-select"
              value={goal}
              onChange={(e) => setGoal(e.target.value as NutritionGoalType)}
              disabled={generating}
            >
              <option value="maintenance">Ổn định đường huyết & duy trì cân nặng</option>
              <option value="weight_loss">Kiểm soát cân nặng / giảm cân an toàn</option>
            </select>
          </FormField>

          <FormField
            label="Bước 4: Nguyên liệu muốn tránh thêm (ngoài dị ứng trong hồ sơ)"
            hint="Ngăn cách bằng dấu phẩy, ví dụ: tôm, đậu phộng, hành"
          >
            <input
              className="dc-input"
              value={extraExcluded}
              onChange={(e) => setExtraExcluded(e.target.value)}
              placeholder="Ví dụ: cá hồi, đậu phụ..."
              disabled={generating}
            />
          </FormField>

          <FormField label="Bước 5: Chọn các bữa ăn cần tạo">
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: 10 }}>
              {MEAL_OPTIONS.map((opt) => {
                const active = selectedMeals.includes(opt.value);
                return (
                  <label
                    key={opt.value}
                    style={{
                      display: 'inline-flex',
                      alignItems: 'center',
                      gap: 8,
                      padding: '8px 14px',
                      borderRadius: 10,
                      border: `1px solid ${active ? 'var(--dc-primary)' : 'var(--dc-border)'}`,
                      background: active ? 'var(--dc-primary-soft)' : 'var(--dc-surface)',
                      cursor: 'pointer',
                      fontWeight: 500,
                    }}
                  >
                    <input
                      type="checkbox"
                      checked={active}
                      onChange={() => toggleMeal(opt.value)}
                      disabled={generating}
                    />
                    <span>{opt.label}</span>
                  </label>
                );
              })}
            </div>
          </FormField>

          {statusMsg && (
            <WarningCard level="info" title="Đang xử lý">
              {statusMsg}
            </WarningCard>
          )}

          <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 12, paddingTop: 6 }}>
            <PrimaryButton type="submit" loading={generating} icon={<Sparkles size={16} />}>
              Tạo thực đơn
            </PrimaryButton>
          </div>
        </form>

        {/* Profile Summary Card */}
        <aside className="dc-card" style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
            <h2 style={{ fontSize: 16 }}>Tóm tắt hồ sơ áp dụng</h2>
            <StatusBadge tone={completeness?.is_complete ? 'success' : 'warning'}>
              {completeness?.is_complete ? 'Đủ thông tin' : `Thiếu ${missingFields.length} trường`}
            </StatusBadge>
          </div>

          <div style={{ display: 'flex', flexDirection: 'column', gap: 8, fontSize: 13.5 }}>
            <div>Ngày sinh: <strong>{profile?.date_of_birth || 'Chưa có'}</strong></div>
            <div>Giới tính: <strong>{profile?.sex ? (SEX_LABELS[profile.sex] ?? profile.sex) : 'Chưa có'}</strong></div>
            <div>Chiều cao: <strong>{profile?.height_cm != null ? `${profile.height_cm} cm` : 'Chưa có'}</strong></div>
            <div>Cân nặng: <strong>{profile?.weight_kg != null ? `${profile.weight_kg} kg` : 'Chưa có'}</strong></div>
            <div>
              Mức vận động:{' '}
              <strong>
                {profile?.activity_level
                  ? (ACTIVITY_LABELS[profile.activity_level] ?? profile.activity_level)
                  : 'Chưa có'}
              </strong>
            </div>
            <div>
              Mục tiêu năng lượng:{' '}
              <strong>
                {profile?.target_energy_kcal != null
                  ? `${Math.round(profile.target_energy_kcal)} kcal/ngày`
                  : 'Chưa tính được'}
              </strong>
            </div>
            <div>Mục tiêu: <strong>{goal === 'weight_loss' ? 'Giảm cân an toàn' : 'Duy trì cân nặng'}</strong></div>
            <div>Chế độ ăn: <strong>{DIET_LABELS[diet] ?? diet}</strong></div>
            <div>
              Dị ứng:{' '}
              <strong>
                {profileAllergies.length > 0
                  ? profileAllergies.map((a) => ALLERGY_LABELS[a.toLowerCase()] ?? a).join(', ')
                  : 'Không'}
              </strong>
            </div>
            <div>
              Bệnh lý:{' '}
              <strong>
                {profileComorbidities.length > 0
                  ? profileComorbidities.map((c) => COMORBIDITY_LABELS[c.toLowerCase()] ?? c).join(', ')
                  : 'Đái tháo đường Type 2'}
              </strong>
            </div>
          </div>

          {hasCKD && (
            <WarningCard level="critical" title="Giới hạn bệnh thận (CKD)">
              Hồ sơ có ghi nhận bệnh thận mạn (CKD) — hệ thống sẽ tạm dừng tạo thực đơn tự động để bảo đảm an toàn chuyên khoa.
            </WarningCard>
          )}

          <SecondaryButton
            size="sm"
            icon={<ShieldAlert size={15} />}
            onClick={() => navigate('/nutrition/profile')}
          >
            Chỉnh sửa hồ sơ
          </SecondaryButton>
        </aside>
      </div>
    </AppLayout>
  );
}
