import { useCallback, useEffect, useRef, useState, type ChangeEvent } from 'react';
import {
  Activity,
  AlertOctagon,
  Camera,
  CheckCircle2,
  Clock,
  Dumbbell,
  History,
  Pause,
  Play,
  RotateCcw,
  Save,
  ShieldCheck,
  Square,
  Trash2,
  Upload,
  Video,
  Volume2,
  VolumeX,
} from 'lucide-react';
import { AppLayout } from '../components/layout/AppLayout';
import { PrimaryButton, SecondaryButton } from '../components/ui/Buttons';
import { StatCard, WarningCard } from '../components/ui/Cards';
import { StatusBadge } from '../components/ui/Badges';
import { EmptyState, LoadingSkeleton } from '../components/ui/Feedback';
import { PageHeader } from '../components/ui/NavigationUI';
import { exerciseApi } from '../services/exerciseApi';
import { getPoseLandmarker } from '../utils/mediapipePose';
import {
  ExercisePoseAnalyzer,
  drawPoseSkeleton,
  type PoseFrameResult,
  type SessionAnalyticsSnapshot,
} from '../utils/poseEngine';
import type {
  ExerciseInputMode,
  ExerciseSafetyCheck,
  ExerciseSessionItem,
  ExerciseStoppedReason,
  ExerciseTypeItem,
  ExerciseWeeklyStats,
} from '../types/exercise';

type ViewTab = 'library' | 'studio' | 'summary' | 'history';

const CATEGORY_LABELS: Record<string, string> = {
  lower_body: 'Thân dưới',
  upper_body: 'Thân trên',
  aerobic: 'Nhịp tim (Aerobic)',
  light_aerobic: 'Vận động nhẹ',
};

function formatDuration(sec: number): string {
  const m = Math.floor(sec / 60);
  const s = sec % 60;
  return `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
}

function playTone(freq = 660, durationMs = 110, volume = 0.08) {
  try {
    const AudioCtx =
      window.AudioContext || (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
    if (!AudioCtx) return;
    const ctx = new AudioCtx();
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.type = 'sine';
    osc.frequency.value = freq;
    gain.gain.value = volume;
    osc.connect(gain);
    gain.connect(ctx.destination);
    osc.start();
    window.setTimeout(() => {
      osc.stop();
      void ctx.close();
    }, durationMs);
  } catch {
    // Ignore audio context autoplay restrictions silently
  }
}

function speakVi(text: string) {
  try {
    if (typeof window === 'undefined' || !('speechSynthesis' in window)) return;
    window.speechSynthesis.cancel();
    const utter = new SpeechSynthesisUtterance(text);
    utter.lang = 'vi-VN';
    utter.rate = 1.02;
    utter.volume = 0.95;
    window.speechSynthesis.speak(utter);
  } catch {
    // Ignore browser speech synthesis failures
  }
}

export function ExerciseMonitoringPage() {
  const [activeTab, setActiveTab] = useState<ViewTab>('library');
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [toast, setToast] = useState<string | null>(null);

  const [exercises, setExercises] = useState<ExerciseTypeItem[]>([]);
  const [safetyCheck, setSafetyCheck] = useState<ExerciseSafetyCheck | null>(null);
  const [sessions, setSessions] = useState<ExerciseSessionItem[]>([]);
  const [stats, setStats] = useState<ExerciseWeeklyStats | null>(null);

  // Selected exercise & pre-exercise safety confirmation
  const [selectedEx, setSelectedEx] = useState<ExerciseTypeItem | null>(null);
  const [checkedSafetyItems, setCheckedSafetyItems] = useState<boolean[]>([]);

  // Studio state (Webcam / Upload Video)
  const [inputMode, setInputMode] = useState<ExerciseInputMode>('webcam');
  const [uploadedVideoUrl, setUploadedVideoUrl] = useState<string | null>(null);
  const [uploadedFileName, setUploadedFileName] = useState<string | null>(null);
  const [modelLoading, setModelLoading] = useState(false);
  const [studioError, setStudioError] = useState<string | null>(null);
  const [isRunning, setIsRunning] = useState(false);
  const [isPaused, setIsPaused] = useState(false);
  const [elapsedSec, setElapsedSec] = useState(0);
  const [fps, setFps] = useState(0);
  const [frameResult, setFrameResult] = useState<PoseFrameResult | null>(null);
  const [emergencyModal, setEmergencyModal] = useState(false);
  const [voiceEnabled, setVoiceEnabled] = useState(true);
  const [countdownSec, setCountdownSec] = useState<number | null>(null);

  // Summary state before persisting
  const [pendingSummary, setPendingSummary] = useState<{
    exercise: ExerciseTypeItem;
    inputMode: ExerciseInputMode;
    startedAt: string;
    endedAt: string;
    durationSec: number;
    stoppedReason: ExerciseStoppedReason;
    analytics: SessionAnalyticsSnapshot;
  } | null>(null);
  const [sessionNotes, setSessionNotes] = useState('');
  const [savingSession, setSavingSession] = useState(false);

  // Refs for video/canvas loop
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const rafRef = useRef<number | null>(null);
  const analyzerRef = useRef<ExercisePoseAnalyzer | null>(null);
  const startTimeMsRef = useRef<number>(0);
  const startedIsoRef = useRef<string>('');
  const pausedRef = useRef<boolean>(false);
  const runningRef = useRef<boolean>(false);
  const lastVideoTimeRef = useRef<number>(-1);
  const lastTsMsRef = useRef<number>(0);
  const voiceEnabledRef = useRef<boolean>(true);
  const lastSpokenRepRef = useRef<number>(0);
  const lastSpokenFeedbackRef = useRef<{ code: string; at: number }>({ code: '', at: 0 });
  const countdownIntervalRef = useRef<number | null>(null);
  const fpsCounterRef = useRef<{ frames: number; lastMark: number }>({
    frames: 0,
    lastMark: performance.now(),
  });

  useEffect(() => {
    voiceEnabledRef.current = voiceEnabled;
    if (!voiceEnabled && typeof window !== 'undefined' && 'speechSynthesis' in window) {
      window.speechSynthesis.cancel();
    }
  }, [voiceEnabled]);

  const loadAllData = useCallback(async () => {
    setLoading(true);
    setLoadError(null);
    try {
      const [typesRes, safetyRes, sessionsRes, statsRes] = await Promise.all([
        exerciseApi.getTypes(),
        exerciseApi.getSafetyCheck(),
        exerciseApi.listSessions({ page: 1, page_size: 20 }),
        exerciseApi.getStats(7),
      ]);
      setExercises(typesRes);
      setSafetyCheck(safetyRes);
      setSessions(sessionsRes.items);
      setStats(statsRes);
      setSelectedEx((prev) => prev ?? typesRes[0] ?? null);
      setCheckedSafetyItems((prev) =>
        prev.length === safetyRes.pre_exercise_checklist.length
          ? prev
          : safetyRes.pre_exercise_checklist.map(() => false)
      );
    } catch (err) {
      setLoadError(
        err instanceof Error
          ? err.message
          : 'Không thể tải dữ liệu phân hệ Luyện tập từ máy chủ.'
      );
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadAllData();
  }, [loadAllData]);

  const stopMediaAndLoop = useCallback(() => {
    runningRef.current = false;
    pausedRef.current = false;
    setIsRunning(false);
    setIsPaused(false);
    setCountdownSec(null);
    if (countdownIntervalRef.current !== null) {
      window.clearInterval(countdownIntervalRef.current);
      countdownIntervalRef.current = null;
    }
    if (typeof window !== 'undefined' && 'speechSynthesis' in window) {
      window.speechSynthesis.cancel();
    }
    if (rafRef.current !== null) {
      cancelAnimationFrame(rafRef.current);
      rafRef.current = null;
    }
    if (streamRef.current) {
      streamRef.current.getTracks().forEach((t) => t.stop());
      streamRef.current = null;
    }
    if (videoRef.current) {
      videoRef.current.pause();
      videoRef.current.srcObject = null;
    }
  }, []);

  useEffect(() => {
    return () => {
      stopMediaAndLoop();
    };
  }, [stopMediaAndLoop]);

  useEffect(() => {
    return () => {
      if (uploadedVideoUrl) {
        URL.revokeObjectURL(uploadedVideoUrl);
      }
    };
  }, [uploadedVideoUrl]);

  // Timer tick while session is actively running (after countdown finishes)
  useEffect(() => {
    if (!isRunning || isPaused || countdownSec !== null) return;
    const id = window.setInterval(() => {
      setElapsedSec((prev) => prev + 1);
    }, 1000);
    return () => window.clearInterval(id);
  }, [isRunning, isPaused, countdownSec]);

  const canProceedMedical = safetyCheck ? safetyCheck.can_proceed_light_exercise : true;
  const allChecklistConfirmed =
    checkedSafetyItems.length > 0 && checkedSafetyItems.every(Boolean);

  const handleToggleChecklist = (idx: number) => {
    setCheckedSafetyItems((prev) => prev.map((v, i) => (i === idx ? !v : v)));
  };

  const handleConfirmAllChecklist = () => {
    setCheckedSafetyItems((prev) => prev.map(() => true));
  };

  const handleOpenStudio = (ex: ExerciseTypeItem) => {
    setSelectedEx(ex);
    setStudioError(null);
    setFrameResult(null);
    setElapsedSec(0);
    setFps(0);
    setEmergencyModal(false);
    setActiveTab('studio');
  };

  const handleVideoFileChange = (e: ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    stopMediaAndLoop();
    if (uploadedVideoUrl) {
      URL.revokeObjectURL(uploadedVideoUrl);
    }
    const url = URL.createObjectURL(file);
    setUploadedVideoUrl(url);
    setUploadedFileName(file.name);
    setStudioError(null);
    setFrameResult(null);
  };

  const finishSession = useCallback(
    (reason: ExerciseStoppedReason) => {
      const ex = selectedEx;
      const analytics = analyzerRef.current?.getSummary() ?? {
        repCount: 0,
        validRepCount: 0,
        postureScore: 100,
        lowVisibilityRatio: 0,
        feedbackEvents: [],
      };
      const endedIso = new Date().toISOString();
      const startedIso = startedIsoRef.current || endedIso;
      const dur = Math.max(
        elapsedSec,
        Math.round((Date.now() - (startTimeMsRef.current || Date.now())) / 1000)
      );

      stopMediaAndLoop();

      if (reason === 'emergency_safety_stop') {
        setEmergencyModal(true);
      }

      if (ex) {
        setPendingSummary({
          exercise: ex,
          inputMode,
          startedAt: startedIso,
          endedAt: endedIso,
          durationSec: Math.max(0, dur),
          stoppedReason: reason,
          analytics,
        });
        setSessionNotes(
          reason === 'emergency_safety_stop'
            ? 'Dừng khẩn cấp do có dấu hiệu mệt/chóng mặt.'
            : ''
        );
        if (reason !== 'emergency_safety_stop') {
          setActiveTab('summary');
        }
      }
    },
    [elapsedSec, inputMode, selectedEx, stopMediaAndLoop]
  );

  const startSession = async () => {
    if (!selectedEx) return;
    setStudioError(null);
    setToast(null);
    setEmergencyModal(false);

    if (inputMode === 'video_upload' && !uploadedVideoUrl) {
      setStudioError('Vui lòng chọn một tệp video (.mp4, .webm, .mov) từ máy tính trước khi bắt đầu.');
      return;
    }

    setModelLoading(true);
    try {
      const landmarker = await getPoseLandmarker();
      const videoEl = videoRef.current;
      const canvasEl = canvasRef.current;
      if (!videoEl || !canvasEl) {
        throw new Error('Không khởi tạo được khung hiển thị video.');
      }

      if (inputMode === 'webcam') {
        if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
          throw new Error(
            'Trình duyệt hiện tại không hỗ trợ truy cập Camera. Bạn có thể chuyển sang chế độ "Tải video từ máy tính".'
          );
        }
        const stream = await navigator.mediaDevices.getUserMedia({
          video: { width: { ideal: 960 }, height: { ideal: 540 }, facingMode: 'user' },
          audio: false,
        });
        streamRef.current = stream;
        videoEl.srcObject = stream;
        videoEl.src = '';
        await videoEl.play();
      } else if (uploadedVideoUrl) {
        videoEl.srcObject = null;
        videoEl.src = uploadedVideoUrl;
        videoEl.currentTime = 0;
        await videoEl.play();
      }

      const analyzer = new ExercisePoseAnalyzer(selectedEx.code);
      analyzerRef.current = analyzer;
      lastSpokenRepRef.current = 0;
      lastSpokenFeedbackRef.current = { code: '', at: 0 };
      lastVideoTimeRef.current = -1;
      lastTsMsRef.current = 0;
      fpsCounterRef.current = { frames: 0, lastMark: performance.now() };
      setElapsedSec(0);
      setIsPaused(false);
      pausedRef.current = false;
      setIsRunning(true);
      runningRef.current = true;

      const beginPoseTracking = () => {
        if (!runningRef.current) return;
        startTimeMsRef.current = Date.now();
        startedIsoRef.current = new Date().toISOString();
        if (voiceEnabledRef.current) {
          playTone(880, 160, 0.1);
          speakVi('Bắt đầu tập');
        }

        const loop = () => {
          if (!runningRef.current) return;
          const v = videoRef.current;
          const c = canvasRef.current;
          if (!v || !c) return;

          if (inputMode === 'video_upload' && v.ended) {
            finishSession('completed');
            return;
          }

          if (!pausedRef.current && v.readyState >= 2 && v.videoWidth > 0) {
            if (c.width !== v.videoWidth || c.height !== v.videoHeight) {
              c.width = v.videoWidth;
              c.height = v.videoHeight;
            }

            if (v.currentTime !== lastVideoTimeRef.current) {
              lastVideoTimeRef.current = v.currentTime;
              const nowPerf = performance.now();
              const tsMs = Math.max(Math.round(nowPerf), lastTsMsRef.current + 1);
              lastTsMsRef.current = tsMs;

              try {
                const detection = landmarker.detectForVideo(v, tsMs);
                const lms = detection.landmarks?.[0] ?? null;
                const elapsed = (Date.now() - startTimeMsRef.current) / 1000;
                const result = analyzer.processFrame(lms, elapsed, v.videoWidth, v.videoHeight);
                setFrameResult(result);

                // Audio & Vietnamese voice cues (debounced for comfortable pacing at 2.5m)
                if (voiceEnabledRef.current) {
                  if (result.repCount > lastSpokenRepRef.current) {
                    lastSpokenRepRef.current = result.repCount;
                    playTone(780, 110, 0.09);
                    if (selectedEx && result.repCount === selectedEx.target_reps_default) {
                      speakVi(`Hoàn thành ${result.repCount} nhịp. Rất tốt!`);
                    } else {
                      speakVi(`Nhịp ${result.repCount}`);
                    }
                  } else if (result.activeFeedback.length > 0) {
                    const topFb = result.activeFeedback[0];
                    const nowMs = Date.now();
                    if (
                      topFb.code !== 'NO_PERSON_DETECTED' &&
                      (topFb.code !== lastSpokenFeedbackRef.current.code ||
                        nowMs - lastSpokenFeedbackRef.current.at > 5000)
                    ) {
                      lastSpokenFeedbackRef.current = { code: topFb.code, at: nowMs };
                      speakVi(topFb.message.split('—')[0].trim());
                    }
                  }
                }

                const ctx = c.getContext('2d');
                if (ctx) {
                  if (lms) {
                    drawPoseSkeleton(
                      ctx,
                      lms,
                      c.width,
                      c.height,
                      result.activeFeedback.length > 0
                    );
                  } else {
                    ctx.clearRect(0, 0, c.width, c.height);
                  }
                }

                fpsCounterRef.current.frames += 1;
                if (nowPerf - fpsCounterRef.current.lastMark >= 1000) {
                  setFps(
                    Math.round(
                      (fpsCounterRef.current.frames * 1000) /
                        (nowPerf - fpsCounterRef.current.lastMark)
                    )
                  );
                  fpsCounterRef.current = { frames: 0, lastMark: nowPerf };
                }
              } catch {
                // Skip transient frame inference error cleanly
              }
            }
          }

          rafRef.current = requestAnimationFrame(loop);
        };

        rafRef.current = requestAnimationFrame(loop);
      };

      // 5-second preparation countdown for webcam so user can step 2m back before counting/calibration
      if (inputMode === 'webcam') {
        let remaining = 5;
        setCountdownSec(remaining);
        if (voiceEnabledRef.current) {
          playTone(520, 90, 0.07);
          speakVi('Chuẩn bị vào vị trí trong 5 giây');
        }
        countdownIntervalRef.current = window.setInterval(() => {
          if (!runningRef.current) {
            if (countdownIntervalRef.current !== null) {
              window.clearInterval(countdownIntervalRef.current);
              countdownIntervalRef.current = null;
            }
            return;
          }
          remaining -= 1;
          if (remaining > 0) {
            setCountdownSec(remaining);
            if (voiceEnabledRef.current) {
              playTone(520, 80, 0.07);
            }
          } else {
            if (countdownIntervalRef.current !== null) {
              window.clearInterval(countdownIntervalRef.current);
              countdownIntervalRef.current = null;
            }
            setCountdownSec(null);
            beginPoseTracking();
          }
        }, 1000);
      } else {
        setCountdownSec(null);
        beginPoseTracking();
      }
    } catch (err) {
      console.error('[ExerciseStudio] Failed to start session:', err);
      stopMediaAndLoop();
      const msg =
        err instanceof Error
          ? err.message
          : typeof err === 'string' && err.trim()
            ? err
            : 'Không thể mở camera hoặc khởi động nhận diện tư thế. Vui lòng kiểm tra quyền truy cập hoặc mở Console (F12) để xem chi tiết.';
      setStudioError(msg);
    } finally {
      setModelLoading(false);
    }
  };

  const togglePause = () => {
    const next = !isPaused;
    setIsPaused(next);
    pausedRef.current = next;
    if (videoRef.current && inputMode === 'video_upload') {
      if (next) {
        videoRef.current.pause();
      } else {
        void videoRef.current.play();
      }
    }
  };

  const handleSaveSession = async () => {
    if (!pendingSummary || savingSession) return;
    setSavingSession(true);
    try {
      await exerciseApi.createSession({
        exercise_type_id: pendingSummary.exercise.id,
        exercise_code: pendingSummary.exercise.code,
        input_mode: pendingSummary.inputMode,
        started_at: pendingSummary.startedAt,
        ended_at: pendingSummary.endedAt,
        duration_sec: pendingSummary.durationSec,
        rep_count: pendingSummary.analytics.repCount,
        valid_rep_count: pendingSummary.analytics.validRepCount,
        posture_score: pendingSummary.analytics.postureScore,
        low_visibility_ratio: pendingSummary.analytics.lowVisibilityRatio,
        stopped_reason: pendingSummary.stoppedReason,
        notes: sessionNotes.trim() || null,
        feedback_events: pendingSummary.analytics.feedbackEvents,
      });
      setToast('Đã lưu tổng kết buổi tập vào lịch sử (video của bạn không bị lưu lại).');
      setPendingSummary(null);
      setEmergencyModal(false);
      await loadAllData();
      setActiveTab('history');
    } catch (err) {
      setStudioError(
        err instanceof Error ? err.message : 'Không thể lưu buổi tập. Vui lòng thử lại.'
      );
    } finally {
      setSavingSession(false);
    }
  };

  const handleDeleteSession = async (sessionId: string) => {
    try {
      await exerciseApi.deleteSession(sessionId);
      setToast('Đã xóa bản ghi buổi tập khỏi lịch sử.');
      await loadAllData();
    } catch (err) {
      setLoadError(
        err instanceof Error ? err.message : 'Không thể xóa buổi tập.'
      );
    }
  };

  return (
    <AppLayout
      breadcrumbs={[
        { label: 'Diabetes Care', to: '/dashboard' },
        { label: 'Luyện tập' },
      ]}
    >
      <PageHeader
        title="Hỗ trợ tập luyện tại nhà"
        subtitle="Hướng dẫn động tác, đếm nhịp tự động và nhắc chỉnh tư thế an toàn qua camera hoặc video"
        actions={
          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
            <SecondaryButton
              size="sm"
              variant={activeTab === 'library' ? 'blue' : 'default'}
              icon={<Dumbbell size={14} />}
              onClick={() => {
                if (isRunning) stopMediaAndLoop();
                setActiveTab('library');
              }}
            >
              Thư viện bài tập
            </SecondaryButton>
            <SecondaryButton
              size="sm"
              variant={activeTab === 'studio' ? 'blue' : 'default'}
              icon={<Camera size={14} />}
              onClick={() => setActiveTab('studio')}
            >
              Phòng tập
            </SecondaryButton>
            <SecondaryButton
              size="sm"
              variant={activeTab === 'history' ? 'blue' : 'default'}
              icon={<History size={14} />}
              onClick={() => {
                if (isRunning) stopMediaAndLoop();
                setActiveTab('history');
              }}
            >
              Lịch sử ({sessions.length})
            </SecondaryButton>
          </div>
        }
      />

      {toast && (
        <WarningCard level="success" title="Thành công">
          {toast}
        </WarningCard>
      )}

      {loadError && (
        <WarningCard level="error" title="Lỗi tải dữ liệu">
          {loadError}
        </WarningCard>
      )}

      {loading ? (
        <LoadingSkeleton rows={4} />
      ) : (
        <>
          {/* ===================== TAB 1: LIBRARY & SAFETY CHECK ===================== */}
          {activeTab === 'library' && (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 18 }}>
              {/* Profile-based Safety Alerts */}
              {safetyCheck && (
                <section className="dc-card" style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 8 }}>
                    <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                      <ShieldCheck size={18} color="var(--dc-primary)" />
                      <h3 style={{ fontSize: 16 }}>Kiểm tra an toàn vận động trước khi tập</h3>
                    </div>
                    <StatusBadge tone={allChecklistConfirmed ? 'success' : 'warning'}>
                      {allChecklistConfirmed ? 'Đã xác nhận đủ điều kiện' : 'Cần tick xác nhận trước tập'}
                    </StatusBadge>
                  </div>

                  {safetyCheck.profile_alerts.map((al) => (
                    <WarningCard key={al.code} level={al.level} title={al.title}>
                      <div>{al.detail}</div>
                      <div style={{ fontSize: 12, marginTop: 4, opacity: 0.8 }}>
                        Nguồn tham chiếu: {al.source_ref}
                      </div>
                    </WarningCard>
                  ))}

                  <div style={{ display: 'flex', flexDirection: 'column', gap: 8, marginTop: 4 }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                      <strong style={{ fontSize: 14 }}>Danh mục tự kiểm tra trước buổi tập:</strong>
                      {!allChecklistConfirmed && (
                        <button
                          type="button"
                          onClick={handleConfirmAllChecklist}
                          style={{
                            border: 'none',
                            background: 'transparent',
                            color: 'var(--dc-primary)',
                            fontSize: 13,
                            fontWeight: 600,
                            cursor: 'pointer',
                          }}
                        >
                          Xác nhận tất cả
                        </button>
                      )}
                    </div>
                    {safetyCheck.pre_exercise_checklist.map((item, idx) => (
                      <label
                        key={idx}
                        style={{
                          display: 'flex',
                          alignItems: 'flex-start',
                          gap: 10,
                          fontSize: 14,
                          padding: '8px 10px',
                          borderRadius: 10,
                          border: '1px solid var(--dc-border)',
                          background: checkedSafetyItems[idx] ? '#F0FDF4' : 'var(--dc-bg)',
                          cursor: 'pointer',
                        }}
                      >
                        <input
                          type="checkbox"
                          checked={Boolean(checkedSafetyItems[idx])}
                          onChange={() => handleToggleChecklist(idx)}
                          style={{ marginTop: 3 }}
                        />
                        <span>{item}</span>
                      </label>
                    ))}
                  </div>
                </section>
              )}

              {/* 4 Exercise Cards */}
              <section style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(320px, 1fr))', gap: 16 }}>
                {exercises.map((ex) => {
                  const isSelected = selectedEx?.id === ex.id;
                  return (
                    <div
                      key={ex.id}
                      className="dc-card"
                      style={{
                        display: 'flex',
                        flexDirection: 'column',
                        gap: 12,
                        border: isSelected ? '2px solid var(--dc-primary)' : undefined,
                      }}
                    >
                      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: 8 }}>
                        <div>
                          <h3 style={{ fontSize: 17, marginBottom: 4 }}>{ex.name_vi}</h3>
                          <div style={{ fontSize: 12.5, color: 'var(--dc-text-secondary)' }}>
                            {ex.name_en}
                          </div>
                        </div>
                        <StatusBadge tone="info">
                          {CATEGORY_LABELS[ex.category] ?? ex.category}
                        </StatusBadge>
                      </div>

                      <p style={{ fontSize: 13.5, color: 'var(--dc-text-secondary)', lineHeight: 1.55 }}>
                        {ex.description}
                      </p>

                      <div style={{ fontSize: 13, background: 'var(--dc-bg)', padding: '10px 12px', borderRadius: 10 }}>
                        <strong>Góc đặt camera:</strong> {ex.camera_guidance}
                      </div>

                      <div style={{ fontSize: 13 }}>
                        <strong>Hướng dẫn thực hiện:</strong>
                        <ol style={{ margin: '6px 0 0', paddingLeft: 18, color: 'var(--dc-text-secondary)' }}>
                          {ex.instructions.map((step, i) => (
                            <li key={i} style={{ marginBottom: 4 }}>
                              {step}
                            </li>
                          ))}
                        </ol>
                      </div>

                      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginTop: 'auto', paddingTop: 8 }}>
                        <span style={{ fontSize: 13, color: 'var(--dc-text-secondary)' }}>
                          Mục tiêu gợi ý: <strong>{ex.target_reps_default} nhịp</strong>
                        </span>
                        <PrimaryButton
                          icon={<Play size={15} />}
                          onClick={() => handleOpenStudio(ex)}
                        >
                          Vào phòng tập
                        </PrimaryButton>
                      </div>
                    </div>
                  );
                })}
              </section>

              {safetyCheck && (
                <WarningCard level="info" title="Giới hạn hỗ trợ kỹ thuật">
                  {safetyCheck.clinical_disclaimer}
                </WarningCard>
              )}
            </div>
          )}

          {/* ===================== TAB 2: LIVE AI POSE STUDIO ===================== */}
          {activeTab === 'studio' && (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
              {/* Controls bar: Exercise selector + Input mode toggle */}
              <section className="dc-card" style={{ display: 'flex', flexWrap: 'wrap', gap: 14, alignItems: 'center', justifyContent: 'space-between' }}>
                <div style={{ display: 'flex', flexWrap: 'wrap', gap: 10, alignItems: 'center' }}>
                  <label style={{ fontSize: 13.5, fontWeight: 600 }}>Bài tập:</label>
                  <select
                    value={selectedEx?.code ?? ''}
                    disabled={isRunning}
                    onChange={(e) => {
                      const found = exercises.find((x) => x.code === e.target.value) ?? null;
                      setSelectedEx(found);
                      setFrameResult(null);
                    }}
                    style={{
                      padding: '8px 12px',
                      borderRadius: 10,
                      border: '1px solid var(--dc-border)',
                      fontSize: 14,
                    }}
                  >
                    {exercises.map((ex) => (
                      <option key={ex.id} value={ex.code}>
                        {ex.name_vi} (Mục tiêu {ex.target_reps_default} nhịp)
                      </option>
                    ))}
                  </select>
                </div>

                <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
                  <SecondaryButton
                    size="sm"
                    variant={voiceEnabled ? 'blue' : 'default'}
                    icon={voiceEnabled ? <Volume2 size={14} /> : <VolumeX size={14} />}
                    onClick={() => setVoiceEnabled((v) => !v)}
                  >
                    {voiceEnabled ? 'Giọng nói: Bật' : 'Giọng nói: Tắt'}
                  </SecondaryButton>
                  <SecondaryButton
                    size="sm"
                    variant={inputMode === 'webcam' ? 'blue' : 'default'}
                    icon={<Camera size={14} />}
                    disabled={isRunning}
                    onClick={() => {
                      setInputMode('webcam');
                      setStudioError(null);
                    }}
                  >
                    Webcam trực tiếp
                  </SecondaryButton>
                  <SecondaryButton
                    size="sm"
                    variant={inputMode === 'video_upload' ? 'blue' : 'default'}
                    icon={<Upload size={14} />}
                    disabled={isRunning}
                    onClick={() => {
                      setInputMode('video_upload');
                      setStudioError(null);
                    }}
                  >
                    Tải video từ máy tính
                  </SecondaryButton>
                </div>
              </section>

              {!canProceedMedical && safetyCheck && (
                <WarningCard level="critical" title="Tạm dừng tập luyện vì chỉ số đường huyết không an toàn">
                  <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                    {safetyCheck.profile_alerts
                      .filter((a) => a.level === 'critical')
                      .map((a) => (
                        <div key={a.code}>
                          <strong>{a.title}:</strong> {a.detail}
                        </div>
                      ))}
                  </div>
                </WarningCard>
              )}

              {canProceedMedical && !allChecklistConfirmed && !isRunning && (
                <WarningCard level="warning" title="Bắt buộc xác nhận an toàn trước khi bắt đầu tập">
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 12, flexWrap: 'wrap' }}>
                    <span>
                      Hãy bảo đảm bạn không chóng mặt, không đau ngực và không bị hạ đường huyết trước khi vận động.
                    </span>
                    <SecondaryButton size="sm" onClick={handleConfirmAllChecklist}>
                      Tôi đã kiểm tra an toàn
                    </SecondaryButton>
                  </div>
                </WarningCard>
              )}

              {inputMode === 'video_upload' && (
                <section className="dc-card" style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: 12 }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
                    <Video size={18} color="var(--dc-secondary)" />
                    <div style={{ fontSize: 14 }}>
                      {uploadedFileName ? (
                        <>
                          Video đã chọn: <strong>{uploadedFileName}</strong> (xử lý cục bộ, không tải lên máy chủ)
                        </>
                      ) : (
                        'Chọn tệp video (.mp4, .webm, .mov) có quay rõ toàn thân để AI phân tích khung xương & đếm nhịp.'
                      )}
                    </div>
                  </div>
                  <label
                    style={{
                      display: 'inline-flex',
                      alignItems: 'center',
                      gap: 6,
                      padding: '8px 14px',
                      borderRadius: 10,
                      border: '1px solid var(--dc-border)',
                      background: 'var(--dc-bg)',
                      fontSize: 13.5,
                      fontWeight: 600,
                      cursor: isRunning ? 'not-allowed' : 'pointer',
                    }}
                  >
                    <Upload size={14} />
                    Chọn video
                    <input
                      type="file"
                      accept="video/*"
                      disabled={isRunning}
                      onChange={handleVideoFileChange}
                      style={{ display: 'none' }}
                    />
                  </label>
                </section>
              )}

              {studioError && (
                <WarningCard level="error" title="Không thể khởi chạy phòng tập AI">
                  {studioError}
                </WarningCard>
              )}

              {/* Emergency Hypoglycemia / Safety Stop Modal Banner */}
              {emergencyModal && safetyCheck && (
                <WarningCard level="critical" title="ĐÃ DỪNG KHẨN CẤP — HƯỚNG DẪN XỬ TRÍ AN TOÀN">
                  <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
                    <div>
                      <strong>Ngừng vận động ngay, ngồi nghỉ ở nơi thoáng mát.</strong>
                    </div>
                    <div>{safetyCheck.hypoglycemia_guidance}</div>
                    <ul style={{ margin: 0, paddingLeft: 18 }}>
                      {safetyCheck.emergency_stop_signs.map((s, i) => (
                        <li key={i}>{s}</li>
                      ))}
                    </ul>
                    <div style={{ display: 'flex', gap: 10, marginTop: 6 }}>
                      <PrimaryButton size="sm" onClick={() => setActiveTab('summary')}>
                        Xem &amp; Lưu ghi nhận dừng an toàn
                      </PrimaryButton>
                    </div>
                  </div>
                </WarningCard>
              )}

              {/* Main Studio Split: Video + Canvas (left) & Real-time Telemetry (right) */}
              <div className="dc-split-main">
                {/* Video + Skeleton Overlay Container */}
                <section className="dc-card" style={{ padding: 14, display: 'flex', flexDirection: 'column', gap: 12 }}>
                  <div
                    style={{
                      position: 'relative',
                      width: '100%',
                      aspectRatio: '16 / 9',
                      background: '#0F172A',
                      borderRadius: 12,
                      overflow: 'hidden',
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'center',
                    }}
                  >
                    <video
                      ref={videoRef}
                      playsInline
                      muted
                      style={{
                        width: '100%',
                        height: '100%',
                        objectFit: 'contain',
                        transform: inputMode === 'webcam' ? 'scaleX(-1)' : undefined,
                      }}
                    />
                    <canvas
                      ref={canvasRef}
                      style={{
                        position: 'absolute',
                        inset: 0,
                        width: '100%',
                        height: '100%',
                        objectFit: 'contain',
                        pointerEvents: 'none',
                        transform: inputMode === 'webcam' ? 'scaleX(-1)' : undefined,
                      }}
                    />

                    {!isRunning && (
                      <div
                        style={{
                          position: 'absolute',
                          inset: 0,
                          display: 'flex',
                          flexDirection: 'column',
                          alignItems: 'center',
                          justifyContent: 'center',
                          gap: 10,
                          color: '#E2E8F0',
                          background: 'rgba(15, 23, 42, 0.72)',
                          padding: 20,
                          textAlign: 'center',
                        }}
                      >
                        <Camera size={36} color="#34D399" />
                        <div style={{ fontSize: 16, fontWeight: 600 }}>
                          {selectedEx?.name_vi || 'Chọn bài tập'}
                        </div>
                        <div style={{ fontSize: 13.5, maxWidth: 460, color: '#CBD5E1' }}>
                          {selectedEx?.camera_guidance}
                        </div>
                        <div style={{ fontSize: 12, color: '#94A3B8' }}>
                          Hình ảnh chỉ xử lý cục bộ trên trình duyệt — hệ thống không ghi hình hay tải video lên máy chủ.
                        </div>
                      </div>
                    )}

                    {isRunning && countdownSec !== null && (
                      <div
                        style={{
                          position: 'absolute',
                          inset: 0,
                          display: 'flex',
                          flexDirection: 'column',
                          alignItems: 'center',
                          justifyContent: 'center',
                          gap: 8,
                          background: 'rgba(15, 23, 42, 0.62)',
                          color: '#FFFFFF',
                          textAlign: 'center',
                          padding: 20,
                        }}
                      >
                        <div style={{ fontSize: 16, fontWeight: 600, color: '#A7F3D0' }}>
                          Hãy lùi ra cách camera 2–2,5m để thấy trọn toàn thân
                        </div>
                        <div style={{ fontSize: 76, fontWeight: 800, lineHeight: 1 }}>
                          {countdownSec}
                        </div>
                        <div style={{ fontSize: 14, color: '#E2E8F0' }}>
                          Đếm nhịp và nhận diện tư thế sẽ tự động bắt đầu ngay sau khi đếm ngược...
                        </div>
                      </div>
                    )}

                    {/* Top-left live status pill */}
                    {isRunning && (
                      <div
                        style={{
                          position: 'absolute',
                          top: 12,
                          left: 12,
                          display: 'flex',
                          gap: 8,
                          alignItems: 'center',
                        }}
                      >
                        <StatusBadge
                          tone={
                            frameResult?.isLowVisibility
                              ? 'warning'
                              : frameResult?.activeFeedback.length
                                ? 'warning'
                                : 'success'
                          }
                        >
                          {isPaused
                            ? 'Đang tạm dừng'
                            : frameResult?.phaseLabelVi ?? 'Đang nhận diện...'}
                        </StatusBadge>
                        {fps > 0 && (
                          <span
                            style={{
                              background: 'rgba(15, 23, 42, 0.75)',
                              color: '#FFFFFF',
                              fontSize: 12,
                              padding: '4px 8px',
                              borderRadius: 999,
                            }}
                          >
                            {fps} FPS
                          </span>
                        )}
                      </div>
                    )}
                  </div>

                  {/* Action Buttons */}
                  <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap', alignItems: 'center' }}>
                    {!isRunning ? (
                      <PrimaryButton
                        icon={<Play size={16} />}
                        onClick={() => void startSession()}
                        disabled={modelLoading || !selectedEx || !canProceedMedical || !allChecklistConfirmed}
                      >
                        {modelLoading
                          ? 'Đang chuẩn bị phòng tập...'
                          : !canProceedMedical
                            ? 'Đang tạm khóa do đường huyết'
                            : !allChecklistConfirmed
                              ? 'Hãy xác nhận an toàn trước tập'
                              : inputMode === 'webcam'
                                ? 'Bắt đầu với Camera (Đếm ngược 5s)'
                                : 'Bắt đầu phân tích Video'}
                      </PrimaryButton>
                    ) : (
                      <>
                        <SecondaryButton
                          icon={isPaused ? <Play size={15} /> : <Pause size={15} />}
                          onClick={togglePause}
                        >
                          {isPaused ? 'Tiếp tục' : 'Tạm dừng'}
                        </SecondaryButton>
                        <PrimaryButton
                          icon={<Square size={15} />}
                          onClick={() => finishSession('completed')}
                        >
                          Kết thúc &amp; Tổng kết
                        </PrimaryButton>
                        <button
                          type="button"
                          onClick={() => finishSession('emergency_safety_stop')}
                          style={{
                            marginLeft: 'auto',
                            display: 'inline-flex',
                            alignItems: 'center',
                            gap: 6,
                            padding: '9px 14px',
                            borderRadius: 10,
                            border: '1px solid #DC2626',
                            background: '#FEF2F2',
                            color: '#B91C1C',
                            fontWeight: 700,
                            fontSize: 13.5,
                            cursor: 'pointer',
                          }}
                        >
                          <AlertOctagon size={16} />
                          Dừng khẩn cấp (Mệt / Chóng mặt)
                        </button>
                      </>
                    )}
                  </div>
                </section>

                {/* Real-time Telemetry Panel */}
                <aside style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
                  <div className="dc-card" style={{ textAlign: 'center', padding: '18px 14px' }}>
                    <div style={{ fontSize: 13, color: 'var(--dc-text-secondary)', marginBottom: 4 }}>
                      SỐ NHỊP HOÀN THÀNH (REP)
                    </div>
                    <div style={{ fontSize: 52, fontWeight: 800, color: 'var(--dc-primary)', lineHeight: 1.1 }}>
                      {frameResult?.repCount ?? 0}
                      <span style={{ fontSize: 20, fontWeight: 600, color: 'var(--dc-text-secondary)' }}>
                        {' '}/ {selectedEx?.target_reps_default ?? 10}
                      </span>
                    </div>
                    <div style={{ fontSize: 13, color: 'var(--dc-text-secondary)', marginTop: 6 }}>
                      Nhịp đúng tư thế: <strong>{frameResult?.validRepCount ?? 0}</strong> · Thời gian:{' '}
                      <strong>{formatDuration(elapsedSec)}</strong>
                    </div>
                  </div>

                  <div className="dc-card" style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10 }}>
                    <div style={{ background: 'var(--dc-bg)', padding: 10, borderRadius: 10 }}>
                      <div style={{ fontSize: 12, color: 'var(--dc-text-secondary)' }}>
                        {frameResult?.primaryMetricLabel ?? 'Góc khớp chính'}
                      </div>
                      <div style={{ fontSize: 22, fontWeight: 700 }}>
                        {frameResult?.primaryMetricValue ?? '--'}
                      </div>
                    </div>
                    <div style={{ background: 'var(--dc-bg)', padding: 10, borderRadius: 10 }}>
                      <div style={{ fontSize: 12, color: 'var(--dc-text-secondary)' }}>
                        Điểm tư thế
                      </div>
                      <div style={{ fontSize: 22, fontWeight: 700, color: 'var(--dc-primary)' }}>
                        {frameResult?.postureScore ?? 100}%
                      </div>
                    </div>
                  </div>

                  <div className="dc-card" style={{ display: 'flex', flexDirection: 'column', gap: 10, flex: 1 }}>
                    <div style={{ fontSize: 14, fontWeight: 700 }}>Phản hồi tư thế trực tiếp</div>
                    {!frameResult ? (
                      <div style={{ fontSize: 13.5, color: 'var(--dc-text-secondary)' }}>
                        Nhấn <strong>Bắt đầu</strong> để hệ thống nhận diện chuyển động và hướng dẫn tư thế trực tiếp.
                      </div>
                    ) : frameResult.activeFeedback.length > 0 ? (
                      frameResult.activeFeedback.map((fb) => (
                        <WarningCard
                          key={fb.code}
                          level={fb.severity === 'critical' ? 'critical' : 'warning'}
                          title={fb.code === 'LOW_VISIBILITY' ? 'Điều chỉnh góc Camera' : 'Gợi ý chỉnh tư thế'}
                        >
                          {fb.message}
                        </WarningCard>
                      ))
                    ) : (
                      <div
                        style={{
                          display: 'flex',
                          alignItems: 'center',
                          gap: 8,
                          padding: 12,
                          borderRadius: 10,
                          background: '#ECFDF5',
                          color: '#065F46',
                          fontSize: 13.5,
                          fontWeight: 500,
                        }}
                      >
                        <CheckCircle2 size={18} />
                        <span>{frameResult.statusMessage}</span>
                      </div>
                    )}
                  </div>
                </aside>
              </div>
            </div>
          )}

          {/* ===================== TAB 3: SESSION SUMMARY ===================== */}
          {activeTab === 'summary' && (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
              {!pendingSummary ? (
                <EmptyState
                  icon={<Activity size={26} />}
                  title="Chưa có phiên tập vừa kết thúc"
                  description="Hãy hoàn thành một buổi tập trong Phòng tập AI để xem tổng kết và lưu vào lịch sử."
                  actionLabel="Mở Phòng tập AI"
                  onAction={() => setActiveTab('studio')}
                />
              ) : (
                <>
                  <section className="dc-grid-3">
                    <StatCard
                      label="Tổng số nhịp (Rep)"
                      value={`${pendingSummary.analytics.repCount} nhịp`}
                      subtitle={`Đạt chuẩn tư thế: ${pendingSummary.analytics.validRepCount} nhịp`}
                      icon={<Dumbbell size={18} />}
                      tone="primary"
                    />
                    <StatCard
                      label="Thời lượng buổi tập"
                      value={formatDuration(pendingSummary.durationSec)}
                      subtitle={`Chế độ: ${pendingSummary.inputMode === 'webcam' ? 'Webcam' : 'Video tải lên'}`}
                      icon={<Clock size={18} />}
                      tone="secondary"
                    />
                    <StatCard
                      label="Điểm tư thế ước tính"
                      value={`${pendingSummary.analytics.postureScore}%`}
                      subtitle={`Khung hình thiếu điểm mốc: ${Math.round(pendingSummary.analytics.lowVisibilityRatio * 100)}%`}
                      icon={<CheckCircle2 size={18} />}
                    />
                  </section>

                  <section className="dc-card" style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 8 }}>
                      <h3 style={{ fontSize: 17 }}>
                        Tổng kết: {pendingSummary.exercise.name_vi}
                      </h3>
                      <StatusBadge
                        tone={
                          pendingSummary.stoppedReason === 'emergency_safety_stop'
                            ? 'danger'
                            : 'success'
                        }
                      >
                        {pendingSummary.stoppedReason === 'emergency_safety_stop'
                          ? 'Dừng khẩn cấp vì an toàn'
                          : 'Hoàn tất phiên tập'}
                      </StatusBadge>
                    </div>

                    {pendingSummary.analytics.feedbackEvents.length > 0 ? (
                      <div>
                        <strong style={{ fontSize: 14 }}>Các lưu ý tư thế ghi nhận trong buổi tập:</strong>
                        <ul style={{ margin: '8px 0 0', paddingLeft: 20, fontSize: 14 }}>
                          {pendingSummary.analytics.feedbackEvents.map((fb) => (
                            <li key={fb.error_code} style={{ marginBottom: 6 }}>
                              <strong>[{fb.occurrence_count} lần]</strong> {fb.message_vi}
                            </li>
                          ))}
                        </ul>
                      </div>
                    ) : (
                      <div style={{ fontSize: 14, color: '#065F46' }}>
                        Không ghi nhận lỗi tư thế đáng kể nào trong phiên tập này.
                      </div>
                    )}

                    <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                      <label style={{ fontSize: 13.5, fontWeight: 600 }}>
                        Ghi chú sau tập (cảm giác cơ thể, mức mệt hoặc đường huyết sau tập nếu có):
                      </label>
                      <textarea
                        rows={3}
                        value={sessionNotes}
                        onChange={(e) => setSessionNotes(e.target.value)}
                        placeholder="Ví dụ: Tập nhẹ nhàng sau bữa tối 30 phút, cảm thấy thoải mái..."
                        style={{
                          width: '100%',
                          padding: '10px 12px',
                          borderRadius: 10,
                          border: '1px solid var(--dc-border)',
                          fontSize: 14,
                          fontFamily: 'inherit',
                        }}
                      />
                    </div>

                    <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap' }}>
                      <PrimaryButton
                        icon={<Save size={15} />}
                        onClick={() => void handleSaveSession()}
                        disabled={savingSession}
                      >
                        {savingSession ? 'Đang lưu...' : 'Lưu vào lịch sử buổi tập'}
                      </PrimaryButton>
                      <SecondaryButton
                        icon={<RotateCcw size={15} />}
                        onClick={() => {
                          setPendingSummary(null);
                          setActiveTab('studio');
                        }}
                      >
                        Tập lại bài khác
                      </SecondaryButton>
                    </div>
                  </section>
                </>
              )}
            </div>
          )}

          {/* ===================== TAB 4: HISTORY & WEEKLY STATS ===================== */}
          {activeTab === 'history' && (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
              {stats && (
                <>
                  <section className="dc-grid-3">
                    <StatCard
                      label="Thời gian vận động (7 ngày)"
                      value={`${stats.total_duration_minutes} phút`}
                      subtitle={`Mục tiêu WHO: ${stats.weekly_goal_minutes} phút/tuần (${stats.goal_progress_pct}%)`}
                      icon={<Clock size={18} />}
                      tone="primary"
                    />
                    <StatCard
                      label="Tổng số buổi / Tổng số nhịp"
                      value={`${stats.total_sessions} buổi`}
                      subtitle={`${stats.total_reps} nhịp (Đạt chuẩn: ${stats.total_valid_reps})`}
                      icon={<Dumbbell size={18} />}
                      tone="secondary"
                    />
                    <StatCard
                      label="Điểm tư thế trung bình"
                      value={stats.avg_posture_score !== null ? `${stats.avg_posture_score}%` : '--'}
                      subtitle={
                        stats.emergency_stops_count > 0
                          ? `Có ${stats.emergency_stops_count} lần dừng khẩn cấp`
                          : 'Chưa ghi nhận sự cố dừng khẩn cấp'
                      }
                      icon={<Activity size={18} />}
                    />
                  </section>

                  <section className="dc-card" style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 13.5, fontWeight: 600 }}>
                      <span>Tiến độ vận động tuần (Khuyến nghị WHO: 150 phút/tuần)</span>
                      <span>{stats.total_duration_minutes} / {stats.weekly_goal_minutes} phút ({stats.goal_progress_pct}%)</span>
                    </div>
                    <div style={{ height: 10, background: '#E2E8F0', borderRadius: 999, overflow: 'hidden' }}>
                      <div
                        style={{
                          width: `${Math.min(100, stats.goal_progress_pct)}%`,
                          height: '100%',
                          background: 'var(--dc-primary)',
                          borderRadius: 999,
                        }}
                      />
                    </div>
                  </section>
                </>
              )}

              <section className="dc-card" style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                  <h3 style={{ fontSize: 16 }}>Lịch sử các buổi tập đã lưu</h3>
                  <PrimaryButton size="sm" icon={<Play size={14} />} onClick={() => setActiveTab('studio')}>
                    Bắt đầu buổi tập mới
                  </PrimaryButton>
                </div>

                {sessions.length === 0 ? (
                  <EmptyState
                    icon={<History size={24} />}
                    title="Chưa có lịch sử buổi tập"
                    description="Hoàn thành buổi tập đầu tiên bằng Camera hoặc Video để theo dõi tiến độ vận động hằng tuần."
                    actionLabel="Chọn bài tập"
                    onAction={() => setActiveTab('library')}
                  />
                ) : (
                  <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
                    {sessions.map((s) => (
                      <div
                        key={s.id}
                        style={{
                          padding: '12px 14px',
                          borderRadius: 12,
                          border: '1px solid var(--dc-border)',
                          background: 'var(--dc-bg)',
                          display: 'flex',
                          justifyContent: 'space-between',
                          alignItems: 'center',
                          flexWrap: 'wrap',
                          gap: 10,
                        }}
                      >
                        <div>
                          <div style={{ fontWeight: 700, fontSize: 15 }}>
                            {s.exercise_name_vi}
                          </div>
                          <div style={{ fontSize: 13, color: 'var(--dc-text-secondary)', marginTop: 2 }}>
                            {new Date(s.started_at).toLocaleString('vi-VN')} ·{' '}
                            <strong>{s.rep_count} nhịp</strong> (đúng: {s.valid_rep_count}) ·{' '}
                            {formatDuration(s.duration_sec)} · Điểm tư thế:{' '}
                            <strong>{s.posture_score}%</strong>
                          </div>
                          {s.notes && (
                            <div style={{ fontSize: 12.5, color: 'var(--dc-text-secondary)', marginTop: 4 }}>
                              Ghi chú: {s.notes}
                            </div>
                          )}
                        </div>
                        <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                          <StatusBadge tone={s.input_mode === 'webcam' ? 'info' : 'neutral'}>
                            {s.input_mode === 'webcam' ? 'Webcam' : 'Video'}
                          </StatusBadge>
                          <SecondaryButton
                            size="sm"
                            icon={<Trash2 size={14} />}
                            onClick={() => void handleDeleteSession(s.id)}
                          >
                            Xóa
                          </SecondaryButton>
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </section>
            </div>
          )}
        </>
      )}
    </AppLayout>
  );
}
