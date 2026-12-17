import { useMemo, useState } from 'react';
import {
  AlertTriangle,
  Apple,
  ArrowRight,
  Beef,
  Carrot,
  Droplet,
  Milk,
  ShieldCheck,
  Sparkles,
  UtensilsCrossed,
  Wheat,
} from 'lucide-react';
import type { FoodItem } from '../../types/nutrition';
import {
  classifyGi,
  FOOD_CATEGORY_LABELS,
  formatNullableNum,
  PREP_STATE_LABELS,
} from './dashboardHelpers';

interface FeaturedFoodsSectionProps {
  foods: FoodItem[];
  onNavigate: (to: string) => void;
}

type CategoryFilterKey = 'all' | 'staple' | 'protein' | 'vegetables' | 'fruits';

const CATEGORY_TABS: Array<{ key: CategoryFilterKey; label: string }> = [
  { key: 'all', label: 'Tất cả' },
  { key: 'staple', label: 'Tinh bột' },
  { key: 'protein', label: 'Đạm' },
  { key: 'vegetables', label: 'Rau củ' },
  { key: 'fruits', label: 'Trái cây' },
];

function getVisualStyle(category: string): {
  className: string;
  Icon: typeof Wheat;
} {
  switch (category) {
    case 'staple':
      return { className: 'lc-food-visual--staple', Icon: Wheat };
    case 'protein':
      return { className: 'lc-food-visual--protein', Icon: Beef };
    case 'vegetables':
      return { className: 'lc-food-visual--vegetables', Icon: Carrot };
    case 'fruits':
      return { className: 'lc-food-visual--fruits', Icon: Apple };
    case 'dairy':
      return { className: 'lc-food-visual--default', Icon: Milk };
    case 'fat_oil':
      return { className: 'lc-food-visual--staple', Icon: Droplet };
    default:
      return { className: 'lc-food-visual--default', Icon: UtensilsCrossed };
  }
}

function sortByLowGiPriority(list: FoodItem[]): FoodItem[] {
  return [...list].sort((a, b) => {
    const aGi = a.glycemic_index ?? 999;
    const bGi = b.glycemic_index ?? 999;
    if (aGi !== bGi) return aGi - bGi;
    const aFiber = a.fiber_g ?? -1;
    const bFiber = b.fiber_g ?? -1;
    return bFiber - aFiber;
  });
}

export function FeaturedFoodsSection({
  foods,
  onNavigate,
}: FeaturedFoodsSectionProps) {
  const [activeTab, setActiveTab] = useState<CategoryFilterKey>('all');

  const displayedFoods = useMemo(() => {
    if (foods.length === 0) return [];

    if (activeTab !== 'all') {
      const inCat = foods.filter((f) => f.category === activeTab);
      return sortByLowGiPriority(inCat).slice(0, 8);
    }

    // Balanced selection across 4 key T2DM food groups (max 8 cards)
    const targetCats: Array<'staple' | 'protein' | 'vegetables' | 'fruits'> = [
      'staple',
      'protein',
      'vegetables',
      'fruits',
    ];
    const picked: FoodItem[] = [];
    const usedIds = new Set<string>();

    for (const cat of targetCats) {
      const topTwo = sortByLowGiPriority(
        foods.filter((f) => f.category === cat)
      ).slice(0, 2);
      for (const item of topTwo) {
        if (!usedIds.has(item.id)) {
          picked.push(item);
          usedIds.add(item.id);
        }
      }
    }

    if (picked.length < 8) {
      for (const item of sortByLowGiPriority(foods)) {
        if (!usedIds.has(item.id)) {
          picked.push(item);
          usedIds.add(item.id);
        }
        if (picked.length >= 8) break;
      }
    }

    return picked.slice(0, 8);
  }, [foods, activeTab]);

  return (
    <section aria-label="Thực phẩm Việt Nam gợi ý chỉ số GI thấp">
      <div className="lc-section-head">
        <div className="lc-section-title-group">
          <h2 className="lc-section-title">
            <Sparkles size={18} color="#059669" />
            Thực phẩm Việt Nam gợi ý (GI thấp)
          </h2>
          <p className="lc-section-sub">
            Dữ liệu dinh dưỡng chuẩn hóa phục vụ người đái tháo đường Type 2
          </p>
        </div>

        <div className="lc-cat-tabs" role="tablist" aria-label="Lọc theo nhóm thực phẩm">
          {CATEGORY_TABS.map((tab) => (
            <button
              key={tab.key}
              type="button"
              role="tab"
              aria-selected={activeTab === tab.key}
              className={`lc-cat-tab ${activeTab === tab.key ? 'lc-cat-tab--active' : ''}`}
              onClick={() => setActiveTab(tab.key)}
            >
              {tab.label}
            </button>
          ))}
        </div>
      </div>

      {displayedFoods.length === 0 ? (
        <div className="lc-empty-box">
          <p className="lc-empty-title">Chưa tải được danh mục thực phẩm</p>
          <p className="lc-empty-desc">
            Không tìm thấy món ăn phù hợp trong nhóm này hoặc dữ liệu đang được cập nhật.
          </p>
        </div>
      ) : (
        <div className="lc-food-grid">
          {displayedFoods.map((food) => {
            const giMeta = classifyGi(food.glycemic_index);
            const visual = getVisualStyle(food.category);
            const VisualIcon = visual.Icon;
            const catLabel = FOOD_CATEGORY_LABELS[food.category] ?? food.category;
            const prepLabel =
              PREP_STATE_LABELS[food.preparation_state] ?? food.preparation_state;
            const hasAllergens = food.allergens && food.allergens.length > 0;
            const allergenText = hasAllergens
              ? food.allergens.map((a) => a.name_vi).join(', ')
              : 'Không dị nguyên phổ biến';

            return (
              <article key={food.id} className="lc-food-card">
                <div className={`lc-food-visual ${visual.className}`}>
                  <VisualIcon size={44} strokeWidth={1.6} />
                  <span className={`lc-food-gi-badge lc-pill--${giMeta.pillTone}`}>
                    {giMeta.text}
                  </span>
                  <span className="lc-food-prep-badge">{prepLabel}</span>
                </div>

                <div className="lc-food-body">
                  <div>
                    <h3 className="lc-food-title" title={food.name}>
                      {food.name}
                    </h3>
                    <div className="lc-food-meta">
                      {catLabel} • Khẩu phần {Math.round(food.serving_size_g)}g
                    </div>
                  </div>

                  <div className="lc-micro-specs">
                    <div className="lc-spec-cell">
                      <span className="lc-spec-label">Năng lượng</span>
                      <span className="lc-spec-val">
                        {Math.round(food.energy_kcal)} kcal
                      </span>
                    </div>
                    <div className="lc-spec-cell">
                      <span className="lc-spec-label">Tinh bột</span>
                      <span className="lc-spec-val">
                        {formatNullableNum(food.carbohydrate_g, 'g', 1)}
                      </span>
                    </div>
                    <div className="lc-spec-cell">
                      <span className="lc-spec-label">Đạm</span>
                      <span className="lc-spec-val">
                        {formatNullableNum(food.protein_g, 'g', 1)}
                      </span>
                    </div>
                    <div className="lc-spec-cell">
                      <span className="lc-spec-label">Chất xơ</span>
                      <span className="lc-spec-val">
                        {formatNullableNum(food.fiber_g, 'g', 1)}
                      </span>
                    </div>
                  </div>

                  <div
                    className={`lc-food-allergen ${
                      hasAllergens ? 'lc-food-allergen--warn' : 'lc-food-allergen--safe'
                    }`}
                    title={allergenText}
                  >
                    {hasAllergens ? (
                      <AlertTriangle size={13} style={{ flexShrink: 0 }} />
                    ) : (
                      <ShieldCheck size={13} style={{ flexShrink: 0 }} />
                    )}
                    <span style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                      {hasAllergens ? `Dị nguyên: ${allergenText}` : allergenText}
                    </span>
                  </div>
                </div>

                <div className="lc-food-cta">
                  <button
                    type="button"
                    className="lc-food-cta-btn"
                    onClick={() => onNavigate(`/nutrition/food/${food.id}`)}
                  >
                    Xem chi tiết dinh dưỡng
                    <ArrowRight size={14} />
                  </button>
                </div>
              </article>
            );
          })}
        </div>
      )}
    </section>
  );
}
