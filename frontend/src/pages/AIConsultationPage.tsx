import { useEffect, useState, type FormEvent } from 'react';
import {
  Bot,
  ExternalLink,
  FileCheck2,
  Send,
  ShieldAlert,
  Sparkles,
  Trash2,
  User,
  UserCheck,
} from 'lucide-react';
import { AppLayout } from '../components/layout/AppLayout';
import { useAuth } from '../context/AuthContext';
import { PrimaryButton, SecondaryButton } from '../components/ui/Buttons';
import { WarningCard } from '../components/ui/Cards';
import { StatusBadge } from '../components/ui/Badges';
import { MarkdownText } from '../components/ui/MarkdownText';
import { PageHeader } from '../components/ui/NavigationUI';
import { aiConsultationApi } from '../services/nutritionApi';
import type { AIConsultationResponse } from '../types/nutrition';

interface ChatTurn {
  id: string;
  question: string;
  response?: AIConsultationResponse;
  error?: string;
  pending?: boolean;
}

const SUGGESTED_QUESTIONS: string[] = [
  'Người đái tháo đường type 2 nên xây dựng chế độ ăn và chất xơ như thế nào?',
  'Chỉ số đường huyết GI thấp có vai trò gì với người tiểu đường type 2?',
  'Người tiểu đường type 2 nên tập thể dục bao nhiêu phút mỗi tuần?',
  'Khi tập luyện thấy chóng mặt, vã mồ hôi lạnh hoặc đường huyết dưới 70 mg/dL phải làm gì?',
  'Người đái tháo đường kèm tăng huyết áp cần kiểm soát natri ra sao?',
];

export function AIConsultationPage() {
  const { user } = useAuth();
  const storageKey = user?.id ? `dc_ai_chat_history_${user.id}` : 'dc_ai_chat_history';

  const [question, setQuestion] = useState('');
  const [turns, setTurns] = useState<ChatTurn[]>(() => {
    try {
      const raw = localStorage.getItem(storageKey);
      if (!raw) return [];
      const parsed = JSON.parse(raw);
      return Array.isArray(parsed)
        ? parsed.filter((t: ChatTurn) => !t.pending).slice(-20)
        : [];
    } catch {
      return [];
    }
  });
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    try {
      const settled = turns.filter((t) => !t.pending).slice(-20);
      localStorage.setItem(storageKey, JSON.stringify(settled));
    } catch {
      // ignore storage quota errors
    }
  }, [turns, storageKey]);

  const sendQuestion = async (rawText: string) => {
    const clean = rawText.trim();
    if (!clean || submitting) return;

    const recentHistory = turns
      .filter((t) => !t.pending && t.response && !t.response.abstained)
      .slice(-3)
      .map((t) => ({
        question: t.question,
        answer: (t.response?.answer || '').slice(0, 600),
      }));

    const turnId = `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
    setTurns((prev) => [...prev, { id: turnId, question: clean, pending: true }]);
    setQuestion('');
    setSubmitting(true);

    try {
      const res = await aiConsultationApi.consult({
        question: clean,
        top_k: 4,
        history: recentHistory,
      });
      setTurns((prev) =>
        prev.map((t) => (t.id === turnId ? { ...t, response: res, pending: false } : t))
      );
    } catch (err) {
      const msg =
        err instanceof Error
          ? err.message
          : 'Không thể kết nối tới dịch vụ tư vấn. Vui lòng thử lại sau.';
      setTurns((prev) =>
        prev.map((t) => (t.id === turnId ? { ...t, error: msg, pending: false } : t))
      );
    } finally {
      setSubmitting(false);
    }
  };

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault();
    void sendQuestion(question);
  };

  return (
    <AppLayout
      breadcrumbs={[
        { label: 'Diabetes Care', to: '/dashboard' },
        { label: 'Tư vấn AI' },
      ]}
    >
      <PageHeader
        title="Tư vấn kiến thức đái tháo đường"
        subtitle="Hỏi đáp kiến thức chăm sóc sức khỏe dựa trên tài liệu y khoa chính thống (ADA, WHO, IDF, Bộ Y tế)"
        actions={
          turns.length > 0 ? (
            <SecondaryButton
              size="sm"
              icon={<Trash2 size={14} />}
              onClick={() => {
                setTurns([]);
                try {
                  localStorage.removeItem(storageKey);
                } catch {
                  // ignore
                }
              }}
              disabled={submitting}
            >
              Xóa hội thoại
            </SecondaryButton>
          ) : undefined
        }
      />

      <WarningCard level="info" title="Phạm vi hỗ trợ an toàn y khoa">
        Trợ lý AI chỉ cung cấp kiến thức hỗ trợ tự quản lý đái tháo đường type 2 từ nguồn y văn chính thống.
        Hệ thống <strong>không chẩn đoán bệnh, không kê đơn và không hướng dẫn thay đổi liều thuốc</strong>.
      </WarningCard>

      {/* Suggested Questions */}
      <section className="dc-card" style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 14, fontWeight: 600 }}>
          <Sparkles size={16} color="var(--dc-primary)" />
          <span>Câu hỏi gợi ý nhanh</span>
        </div>
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8 }}>
          {SUGGESTED_QUESTIONS.map((q) => (
            <button
              key={q}
              type="button"
              disabled={submitting}
              onClick={() => void sendQuestion(q)}
              style={{
                textAlign: 'left',
                fontSize: 13,
                padding: '8px 12px',
                borderRadius: 10,
                border: '1px solid var(--dc-border)',
                background: 'var(--dc-bg)',
                color: 'var(--dc-text-primary)',
                cursor: submitting ? 'not-allowed' : 'pointer',
              }}
            >
              {q}
            </button>
          ))}
        </div>
      </section>

      {/* Conversation History */}
      <section style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
        {turns.length === 0 && (
          <div
            className="dc-card"
            style={{
              textAlign: 'center',
              padding: '32px 20px',
              color: 'var(--dc-text-secondary)',
            }}
          >
            <Bot size={28} color="var(--dc-primary)" style={{ marginBottom: 8 }} />
            <div style={{ fontWeight: 600, color: 'var(--dc-text-primary)', marginBottom: 4 }}>
              Sẵn sàng giải đáp câu hỏi về đái tháo đường type 2
            </div>
            <div style={{ fontSize: 13.5 }}>
              Chọn một câu hỏi gợi ý phía trên hoặc nhập câu hỏi của bạn vào ô bên dưới.
            </div>
          </div>
        )}

        {turns.map((turn) => {
          const res = turn.response;
          return (
            <div key={turn.id} className="dc-card" style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
              {/* User Question */}
              <div style={{ display: 'flex', alignItems: 'flex-start', gap: 10 }}>
                <span
                  style={{
                    width: 30,
                    height: 30,
                    borderRadius: '50%',
                    background: 'var(--dc-secondary-soft, #e0f2fe)',
                    color: 'var(--dc-secondary)',
                    display: 'inline-flex',
                    alignItems: 'center',
                    justifyContent: 'center',
                    flexShrink: 0,
                  }}
                >
                  <User size={16} />
                </span>
                <div style={{ fontWeight: 600, fontSize: 15, paddingTop: 4 }}>{turn.question}</div>
              </div>

              {/* Pending */}
              {turn.pending && (
                <div style={{ fontSize: 14, color: 'var(--dc-text-secondary)', paddingLeft: 40 }}>
                  Đang tra cứu tài liệu y khoa và tổng hợp câu trả lời...
                </div>
              )}

              {/* Error */}
              {turn.error && (
                <WarningCard level="error" title="Không thể xử lý yêu cầu">
                  {turn.error}
                </WarningCard>
              )}

              {/* AI Answer */}
              {res && (
                <div style={{ display: 'flex', flexDirection: 'column', gap: 12, paddingLeft: 40 }}>
                  <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, alignItems: 'center' }}>
                    <StatusBadge tone={res.is_mock ? 'neutral' : 'info'}>
                      {res.abstained
                        ? 'Bảo vệ an toàn'
                        : res.is_mock
                          ? 'Trợ lý mô phỏng'
                          : 'Trợ lý sức khỏe'}
                    </StatusBadge>
                    <StatusBadge
                      tone={
                        res.abstained || res.safety_level === 'High'
                          ? 'danger'
                          : res.safety_level === 'Warning'
                            ? 'warning'
                            : 'success'
                      }
                    >
                      {res.abstained
                        ? res.out_of_scope
                          ? 'Ngoài phạm vi nguồn'
                          : 'Từ chối an toàn y khoa'
                        : `Mức an toàn: ${res.safety_level}`}
                    </StatusBadge>
                    {res.personalized_context_used && (
                      <StatusBadge tone="success">
                        <UserCheck size={12} />
                        <span>
                          Cá thể hóa ẩn danh{res.personalized_summary ? `: ${res.personalized_summary}` : ''}
                        </span>
                      </StatusBadge>
                    )}
                    {res.latency_ms > 0 && (
                      <span style={{ fontSize: 12, color: 'var(--dc-text-secondary)' }}>
                        {(res.latency_ms / 1000).toFixed(2)}s
                      </span>
                    )}
                  </div>

                  {res.safety_alerts.length > 0 && (
                    <WarningCard
                      level={res.safety_level === 'High' ? 'critical' : 'warning'}
                      title="Cảnh báo an toàn y tế"
                    >
                      <ul style={{ margin: 0, paddingLeft: 18 }}>
                        {res.safety_alerts.map((alert, idx) => (
                          <li key={idx} style={{ marginBottom: 4 }}>
                            {alert}
                          </li>
                        ))}
                      </ul>
                    </WarningCard>
                  )}

                  <div
                    style={{
                      fontSize: 14.5,
                      lineHeight: 1.65,
                      color: 'var(--dc-text-primary)',
                    }}
                  >
                    <MarkdownText content={res.answer} />
                  </div>

                  {res.needs_human_review && (
                    <div
                      style={{
                        display: 'inline-flex',
                        alignItems: 'center',
                        gap: 6,
                        fontSize: 13,
                        color: 'var(--dc-danger)',
                        fontWeight: 600,
                      }}
                    >
                      <ShieldAlert size={15} />
                      <span>Khuyến nghị trao đổi trực tiếp với bác sĩ chuyên khoa trước khi áp dụng.</span>
                    </div>
                  )}

                  {/* Verified Citations */}
                  {res.citations.length > 0 && (
                    <div
                      style={{
                        borderTop: '1px solid var(--dc-border)',
                        paddingTop: 12,
                        display: 'flex',
                        flexDirection: 'column',
                        gap: 8,
                      }}
                    >
                      <div
                        style={{
                          display: 'flex',
                          alignItems: 'center',
                          gap: 6,
                          fontSize: 13,
                          fontWeight: 700,
                          color: 'var(--dc-text-secondary)',
                        }}
                      >
                        <FileCheck2 size={15} color="var(--dc-primary)" />
                        <span>Nguồn trích dẫn y khoa ({res.citations.length})</span>
                      </div>
                      <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                        {res.citations.map((cit) => (
                          <div
                            key={`${cit.kb_id}-${cit.source_id}`}
                            style={{
                              fontSize: 13,
                              padding: '8px 10px',
                              borderRadius: 8,
                              background: 'var(--dc-bg)',
                              border: '1px solid var(--dc-border)',
                              display: 'flex',
                              justifyContent: 'space-between',
                              alignItems: 'center',
                              gap: 10,
                            }}
                          >
                            <div>
                              <strong>[{cit.kb_id}]</strong> {cit.source_title} ({cit.organization}
                              {cit.year ? `, ${cit.year}` : ''}) —{' '}
                              <span style={{ color: 'var(--dc-text-secondary)' }}>
                                {cit.source_id}
                                {cit.section_page ? ` · ${cit.section_page}` : ''}
                              </span>
                            </div>
                            {cit.url && (
                              <a
                                href={cit.url}
                                target="_blank"
                                rel="noreferrer"
                                style={{
                                  display: 'inline-flex',
                                  alignItems: 'center',
                                  gap: 4,
                                  color: 'var(--dc-secondary)',
                                  fontWeight: 600,
                                  whiteSpace: 'nowrap',
                                  textDecoration: 'none',
                                }}
                              >
                                <span>Nguồn</span>
                                <ExternalLink size={13} />
                              </a>
                            )}
                          </div>
                        ))}
                      </div>
                    </div>
                  )}
                </div>
              )}
            </div>
          );
        })}
      </section>

      {/* Question Input Form */}
      <form
        onSubmit={handleSubmit}
        className="dc-card"
        style={{ display: 'flex', gap: 10, alignItems: 'center' }}
      >
        <input
          type="text"
          className="dc-input"
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          placeholder="Nhập câu hỏi về dinh dưỡng, đường huyết, tập luyện cho ĐTĐ type 2..."
          disabled={submitting}
          style={{ flex: 1 }}
        />
        <PrimaryButton
          type="submit"
          loading={submitting}
          disabled={!question.trim() || submitting}
          icon={<Send size={15} />}
        >
          Gửi câu hỏi
        </PrimaryButton>
      </form>
    </AppLayout>
  );
}
