import {
  Activity,
  ArrowRight,
  Bot,
  ClipboardList,
  Dumbbell,
  FileText,
  Settings,
  ShieldAlert,
  TrendingUp,
  UserCircle,
} from 'lucide-react';
import type { GlucoseRecord } from '../../types/glucose';
import {
  classifyGlucose,
  formatDateTimeVi,
  GLUCOSE_CONTEXT_LABELS,
} from './dashboardHelpers';

interface DashboardBottomSectionProps {
  recentGlucose: GlucoseRecord[];
  onNavigate: (to: string) => void;
}

const ACTIVE_UTILITIES = [
  {
    to: '/ai-consultation',
    title: 'Tư vấn AI',
    sub: 'Hỏi đáp tri thức đái tháo đường',
    icon: Bot,
  },
  {
    to: '/nutrition/profile',
    title: 'Hồ sơ dinh dưỡng',
    sub: 'Bệnh nền, dị ứng & mục tiêu',
    icon: UserCircle,
  },
  {
    to: '/nutrition/diary',
    title: 'Nhật ký ăn uống',
    sub: 'Ghi nhận bữa ăn thực tế',
    icon: ClipboardList,
  },
  {
    to: '/nutrition/progress',
    title: 'Tiến triển cân nặng',
    sub: 'Xu hướng 30 ngày & Planned/Actual',
    icon: TrendingUp,
  },
  {
    to: '/nutrition/explanation',
    title: 'Giải thích AI',
    sub: 'Lý do gợi ý & nguồn tham khảo',
    icon: FileText,
  },
  {
    to: '/nutrition/safety',
    title: 'Cảnh báo an toàn',
    sub: 'Kiểm tra dị ứng & bệnh thận',
    icon: ShieldAlert,
  },
  {
    to: '/settings',
    title: 'Cài đặt tài khoản',
    sub: 'Thông tin & mật khẩu',
    icon: Settings,
  },
];

const COMING_SOON_UTILITIES = [
  {
    to: '/exercise',
    title: 'Luyện tập',
    sub: 'Giám sát tư thế MediaPipe Pose',
    icon: Dumbbell,
  },
];

export function DashboardBottomSection({
  recentGlucose,
  onNavigate,
}: DashboardBottomSectionProps) {
  const rows = recentGlucose.slice(0, 5);

  return (
    <section aria-label="Chi tiết đường huyết và tiện ích nhanh" className="lc-bottom-split">
      {/* Cột trái (7/12): 5 lần đo đường huyết gần nhất */}
      <div className="lc-panel-card">
        <div className="lc-section-head" style={{ marginBottom: 0 }}>
          <div className="lc-section-title-group">
            <h2 className="lc-section-title" style={{ fontSize: 16 }}>
              <Activity size={17} color="#059669" />
              Lịch sử đo đường huyết gần đây
            </h2>
            <p className="lc-section-sub">5 lần đo mới nhất được lưu trên hệ thống</p>
          </div>
          <button
            type="button"
            className="lc-link-btn"
            onClick={() => onNavigate('/health-tracking')}
          >
            Xem biểu đồ & Ghi thêm
            <ArrowRight size={14} />
          </button>
        </div>

        {rows.length === 0 ? (
          <div className="lc-empty-box" style={{ flex: 1, justifyContent: 'center' }}>
            <p className="lc-empty-title">Chưa có lịch sử đo đường huyết</p>
            <p className="lc-empty-desc">
              Ghi nhận chỉ số đường huyết lúc đói hoặc sau ăn 2 giờ giúp theo dõi xu hướng kiểm soát bệnh mỗi ngày.
            </p>
            <button
              type="button"
              className="lc-link-btn"
              onClick={() => onNavigate('/health-tracking')}
            >
              Ghi chỉ số đầu tiên <ArrowRight size={14} />
            </button>
          </div>
        ) : (
          <div className="lc-glucose-table-wrap">
            <table className="lc-glucose-table">
              <thead>
                <tr>
                  <th>Thời gian</th>
                  <th>Bối cảnh</th>
                  <th>Chỉ số</th>
                  <th>Mức độ</th>
                  <th>Ghi chú</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((rec) => {
                  const status = classifyGlucose(
                    rec.glucose_value,
                    rec.unit,
                    rec.measurement_context
                  );
                  const contextText = rec.measurement_context
                    ? GLUCOSE_CONTEXT_LABELS[rec.measurement_context]
                    : '—';
                  return (
                    <tr key={rec.id}>
                      <td style={{ whiteSpace: 'nowrap', color: '#475569' }}>
                        {formatDateTimeVi(rec.measured_at)}
                      </td>
                      <td style={{ whiteSpace: 'nowrap' }}>{contextText}</td>
                      <td style={{ whiteSpace: 'nowrap', fontWeight: 700, color: '#0F172A' }}>
                        {rec.glucose_value} {rec.unit}
                      </td>
                      <td>
                        <span className={`lc-pill lc-pill--${status.pillTone}`}>
                          {status.label}
                        </span>
                      </td>
                      <td
                        style={{
                          maxWidth: 180,
                          overflow: 'hidden',
                          textOverflow: 'ellipsis',
                          whiteSpace: 'nowrap',
                          color: '#64748B',
                        }}
                        title={rec.note || ''}
                      >
                        {rec.note || '—'}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Cột phải (5/12): Tiện ích nhanh & Khám phá */}
      <div className="lc-panel-card">
        <div className="lc-section-title-group">
          <h2 className="lc-section-title" style={{ fontSize: 16 }}>
            Tiện ích nhanh & Khám phá
          </h2>
          <p className="lc-section-sub">Truy cập nhanh các công cụ quản lý đái tháo đường</p>
        </div>

        <div className="lc-util-grid">
          {ACTIVE_UTILITIES.map((item) => {
            const Icon = item.icon;
            return (
              <button
                key={item.to}
                type="button"
                className="lc-util-item"
                onClick={() => onNavigate(item.to)}
              >
                <span className="lc-util-icon">
                  <Icon size={17} />
                </span>
                <span className="lc-util-text">
                  <span className="lc-util-title">{item.title}</span>
                  <span className="lc-util-sub">{item.sub}</span>
                </span>
              </button>
            );
          })}
        </div>

        <div className="lc-coming-divider">
          <span className="lc-coming-label">Phân hệ mở rộng</span>
          <div className="lc-util-grid">
            {COMING_SOON_UTILITIES.map((item) => {
              const Icon = item.icon;
              return (
                <button
                  key={item.to}
                  type="button"
                  className="lc-util-item lc-util-item--soon"
                  onClick={() => onNavigate(item.to)}
                >
                  <span className="lc-util-icon">
                    <Icon size={17} />
                  </span>
                  <span className="lc-util-text" style={{ flex: 1 }}>
                    <span
                      className="lc-util-title"
                      style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}
                    >
                      {item.title}
                      <span className="lc-pill lc-pill--neutral" style={{ fontSize: 10, padding: '1px 6px' }}>
                        Sắp ra mắt
                      </span>
                    </span>
                    <span className="lc-util-sub">{item.sub}</span>
                  </span>
                </button>
              );
            })}
          </div>
        </div>
      </div>
    </section>
  );
}
