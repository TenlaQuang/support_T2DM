import { useEffect, useState, type FormEvent } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  KeyRound,
  LogOut,
  Save,
  ShieldCheck,
  UserCircle,
} from 'lucide-react';
import { AppLayout } from '../components/layout/AppLayout';
import { useAuth } from '../context/AuthContext';
import { PrimaryButton, SecondaryButton } from '../components/ui/Buttons';
import { WarningCard } from '../components/ui/Cards';
import { FormField } from '../components/ui/FormControls';
import { PageHeader } from '../components/ui/NavigationUI';
import { ApiError, authApi } from '../services/api';

export function SettingsPage() {
  const { user, updateUser, logout } = useAuth();
  const navigate = useNavigate();

  // 1. Account Info form
  const [fullName, setFullName] = useState(user?.full_name || '');
  const [savingName, setSavingName] = useState(false);
  const [nameFeedback, setNameFeedback] = useState<{
    type: 'success' | 'error';
    msg: string;
  } | null>(null);

  // 2. Change Password form
  const [currentPassword, setCurrentPassword] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [savingPassword, setSavingPassword] = useState(false);
  const [passwordFeedback, setPasswordFeedback] = useState<{
    type: 'success' | 'error';
    msg: string;
  } | null>(null);

  useEffect(() => {
    setFullName(user?.full_name || '');
  }, [user?.full_name]);

  if (!user) return null;

  const handleSaveName = async (e: FormEvent) => {
    e.preventDefault();
    setNameFeedback(null);

    const trimmed = fullName.trim();
    if (!trimmed) {
      setNameFeedback({ type: 'error', msg: 'Tên hiển thị không được để trống.' });
      return;
    }

    setSavingName(true);
    try {
      const updated = await authApi.updateMe({ full_name: trimmed });
      updateUser(updated);
      setNameFeedback({
        type: 'success',
        msg: 'Đã cập nhật tên hiển thị thành công.',
      });
    } catch (err) {
      setNameFeedback({
        type: 'error',
        msg:
          err instanceof ApiError || err instanceof Error
            ? err.message
            : 'Không thể cập nhật thông tin tài khoản.',
      });
    } finally {
      setSavingName(false);
    }
  };

  const handleChangePassword = async (e: FormEvent) => {
    e.preventDefault();
    setPasswordFeedback(null);

    if (!currentPassword) {
      setPasswordFeedback({ type: 'error', msg: 'Vui lòng nhập mật khẩu hiện tại.' });
      return;
    }
    if (newPassword.length < 8) {
      setPasswordFeedback({
        type: 'error',
        msg: 'Mật khẩu mới cần có ít nhất 8 ký tự.',
      });
      return;
    }
    if (newPassword !== confirmPassword) {
      setPasswordFeedback({
        type: 'error',
        msg: 'Xác nhận mật khẩu mới không khớp. Vui lòng kiểm tra lại.',
      });
      return;
    }
    if (newPassword === currentPassword) {
      setPasswordFeedback({
        type: 'error',
        msg: 'Mật khẩu mới không được trùng với mật khẩu hiện tại.',
      });
      return;
    }

    setSavingPassword(true);
    try {
      const res = await authApi.changePassword({
        current_password: currentPassword,
        new_password: newPassword,
      });
      setCurrentPassword('');
      setNewPassword('');
      setConfirmPassword('');
      setPasswordFeedback({
        type: 'success',
        msg: res.message || 'Đổi mật khẩu thành công.',
      });
    } catch (err) {
      setPasswordFeedback({
        type: 'error',
        msg:
          err instanceof ApiError || err instanceof Error
            ? err.message
            : 'Không thể đổi mật khẩu. Vui lòng thử lại.',
      });
    } finally {
      setSavingPassword(false);
    }
  };

  const handleLogout = () => {
    logout();
    navigate('/login', { replace: true });
  };

  return (
    <AppLayout
      breadcrumbs={[
        { label: 'Diabetes Care', to: '/dashboard' },
        { label: 'Cài đặt' },
      ]}
    >
      <PageHeader
        title="Cài đặt tài khoản"
        subtitle="Quản lý thông tin hiển thị, bảo mật mật khẩu và phiên đăng nhập của bạn"
      />

      <div className="dc-grid-2">
        {/* Khối 1: Thông tin tài khoản */}
        <form
          onSubmit={handleSaveName}
          className="dc-card"
          style={{ display: 'flex', flexDirection: 'column', gap: 16 }}
        >
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <UserCircle size={20} color="var(--dc-primary)" />
            <h2 style={{ fontSize: 17 }}>1. Thông tin tài khoản</h2>
          </div>

          {nameFeedback && (
            <WarningCard
              level={nameFeedback.type === 'success' ? 'success' : 'error'}
              title={nameFeedback.type === 'success' ? 'Cập nhật thành công' : 'Không thể cập nhật'}
            >
              {nameFeedback.msg}
            </WarningCard>
          )}

          <FormField label="Địa chỉ Email" hint="Email đăng nhập không thể thay đổi">
            <input className="dc-input" value={user.email} disabled />
          </FormField>

          <FormField label="Tên hiển thị" required>
            <input
              className="dc-input"
              placeholder="Nhập họ và tên của bạn"
              value={fullName}
              onChange={(e) => setFullName(e.target.value)}
              disabled={savingName}
            />
          </FormField>

          <div style={{ display: 'flex', justifyContent: 'flex-end', marginTop: 'auto' }}>
            <PrimaryButton type="submit" loading={savingName} icon={<Save size={16} />}>
              Lưu thay đổi
            </PrimaryButton>
          </div>
        </form>

        {/* Khối 2: Đổi mật khẩu */}
        <form
          onSubmit={handleChangePassword}
          className="dc-card"
          style={{ display: 'flex', flexDirection: 'column', gap: 16 }}
        >
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <KeyRound size={20} color="var(--dc-primary)" />
            <h2 style={{ fontSize: 17 }}>2. Đổi mật khẩu</h2>
          </div>

          {passwordFeedback && (
            <WarningCard
              level={passwordFeedback.type === 'success' ? 'success' : 'error'}
              title={passwordFeedback.type === 'success' ? 'Đổi mật khẩu thành công' : 'Lỗi đổi mật khẩu'}
            >
              {passwordFeedback.msg}
            </WarningCard>
          )}

          <FormField label="Mật khẩu hiện tại" required>
            <input
              type="password"
              className="dc-input"
              placeholder="Nhập mật khẩu hiện tại"
              value={currentPassword}
              onChange={(e) => setCurrentPassword(e.target.value)}
              autoComplete="current-password"
              disabled={savingPassword}
            />
          </FormField>

          <FormField label="Mật khẩu mới" required hint="Tối thiểu 8 ký tự">
            <input
              type="password"
              className="dc-input"
              placeholder="Nhập mật khẩu mới"
              value={newPassword}
              onChange={(e) => setNewPassword(e.target.value)}
              autoComplete="new-password"
              disabled={savingPassword}
            />
          </FormField>

          <FormField label="Xác nhận mật khẩu mới" required>
            <input
              type="password"
              className="dc-input"
              placeholder="Nhập lại mật khẩu mới"
              value={confirmPassword}
              onChange={(e) => setConfirmPassword(e.target.value)}
              autoComplete="new-password"
              disabled={savingPassword}
            />
          </FormField>

          <div style={{ display: 'flex', justifyContent: 'flex-end', marginTop: 'auto' }}>
            <PrimaryButton type="submit" loading={savingPassword} icon={<KeyRound size={16} />}>
              Cập nhật mật khẩu
            </PrimaryButton>
          </div>
        </form>
      </div>

      {/* Khối 3: Phiên đăng nhập & Liên kết nhanh */}
      <section
        className="dc-card"
        style={{
          display: 'flex',
          justifyContent: 'space-between',
          alignItems: 'center',
          flexWrap: 'wrap',
          gap: 16,
        }}
      >
        <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
          <ShieldCheck size={22} color="var(--dc-primary)" />
          <div>
            <h2 style={{ fontSize: 16 }}>3. Phiên đăng nhập & Hồ sơ sức khỏe</h2>
            <p style={{ fontSize: 13.5, color: 'var(--dc-text-secondary)', marginTop: 2 }}>
              Cập nhật chỉ số cơ thể, dị ứng, bệnh nền hoặc đăng xuất an toàn khỏi thiết bị này.
            </p>
          </div>
        </div>

        <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap' }}>
          <SecondaryButton
            variant="blue"
            icon={<UserCircle size={16} />}
            onClick={() => navigate('/nutrition/profile')}
          >
            Hồ sơ sức khỏe
          </SecondaryButton>
          <SecondaryButton icon={<LogOut size={16} />} onClick={handleLogout}>
            Đăng xuất
          </SecondaryButton>
        </div>
      </section>
    </AppLayout>
  );
}
