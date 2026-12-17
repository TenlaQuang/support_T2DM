import { ApiError, getStoredToken, notifyAuthExpired } from './api';
import type {
  ExerciseSafetyCheck,
  ExerciseSessionCreatePayload,
  ExerciseSessionItem,
  ExerciseSessionListResponse,
  ExerciseTypeItem,
  ExerciseWeeklyStats,
} from '../types/exercise';

const BASE_URL = (
  import.meta.env.VITE_API_BASE_URL || 'http://127.0.0.1:8001/api/v1'
).replace(/\/+$/, '');

async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  const token = getStoredToken();
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
    ...((options.headers as Record<string, string>) || {}),
  };
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }

  const res = await fetch(`${BASE_URL}${path}`, {
    ...options,
    headers,
  });

  const text = await res.text();
  let data: unknown = null;
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      data = text;
    }
  }

  if (!res.ok) {
    if (res.status === 401) {
      notifyAuthExpired();
    }
    const detail =
      data && typeof data === 'object' && 'detail' in data
        ? (data as { detail: unknown }).detail
        : data;
    const msg =
      typeof detail === 'string'
        ? detail
        : `Yêu cầu thất bại (HTTP ${res.status}).`;
    throw new ApiError(msg, res.status, detail);
  }

  return data as T;
}

export const exerciseApi = {
  getTypes: () => request<ExerciseTypeItem[]>('/exercise/types'),

  getSafetyCheck: () => request<ExerciseSafetyCheck>('/exercise/safety-check'),

  createSession: (payload: ExerciseSessionCreatePayload) =>
    request<ExerciseSessionItem>('/exercise/sessions', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  listSessions: (params?: { exercise_code?: string; page?: number; page_size?: number }) => {
    const qs = new URLSearchParams();
    if (params?.exercise_code) qs.set('exercise_code', params.exercise_code);
    if (params?.page) qs.set('page', String(params.page));
    if (params?.page_size) qs.set('page_size', String(params.page_size));
    const q = qs.toString() ? `?${qs.toString()}` : '';
    return request<ExerciseSessionListResponse>(`/exercise/sessions${q}`);
  },

  deleteSession: (sessionId: string) =>
    request<{ message: string; session_id: string }>(`/exercise/sessions/${sessionId}`, {
      method: 'DELETE',
    }),

  getStats: (days = 7) =>
    request<ExerciseWeeklyStats>(`/exercise/stats?days=${days}`),
};
