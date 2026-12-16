import { getStoredToken, notifyAuthExpired } from './api';
import type {
  GlucoseListParams,
  GlucoseRecord,
  GlucoseRecordCreate,
  GlucoseRecordUpdate,
  GlucoseStats,
  GlucoseUnitType,
} from '../types/glucose';

const BASE_URL = (
  import.meta.env.VITE_API_BASE_URL || 'http://127.0.0.1:8001/api/v1'
).replace(/\/+$/, '');

async function glucoseRequest<T>(endpoint: string, options: RequestInit = {}): Promise<T> {
  const token = getStoredToken();
  const headers = new Headers(options.headers);
  if (!headers.has('Content-Type') && options.body) {
    headers.set('Content-Type', 'application/json');
  }
  if (token) {
    headers.set('Authorization', `Bearer ${token}`);
  }

  const response = await fetch(`${BASE_URL}${endpoint}`, { ...options, headers });
  const isJson = (response.headers.get('content-type') || '').includes('application/json');
  const data = isJson ? await response.json().catch(() => null) : null;

  if (!response.ok) {
    if (response.status === 401) {
      notifyAuthExpired();
    }
    const detail =
      typeof data?.detail === 'string'
        ? data.detail
        : Array.isArray(data?.detail) && data.detail[0]?.msg
          ? String(data.detail[0].msg)
          : `Lỗi máy chủ (HTTP ${response.status})`;
    const err = new Error(detail) as Error & { status?: number };
    err.status = response.status;
    throw err;
  }

  return data as T;
}

export const glucoseApi = {
  create(payload: GlucoseRecordCreate): Promise<GlucoseRecord> {
    return glucoseRequest<GlucoseRecord>('/glucose-records', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  },

  listByUser(userId: string, params?: GlucoseListParams): Promise<GlucoseRecord[]> {
    const qs = new URLSearchParams();
    if (params?.start_time) qs.set('start_time', params.start_time);
    if (params?.end_time) qs.set('end_time', params.end_time);
    if (params?.context) qs.set('context', params.context);
    if (params?.unit) qs.set('unit', params.unit);
    if (params?.skip !== undefined) qs.set('skip', String(params.skip));
    qs.set('limit', String(params?.limit ?? 100));
    return glucoseRequest<GlucoseRecord[]>(`/glucose-records/user/${userId}?${qs.toString()}`);
  },

  getStats(userId: string, unit: GlucoseUnitType = 'mmol/L'): Promise<GlucoseStats> {
    const qs = new URLSearchParams({ unit });
    return glucoseRequest<GlucoseStats>(`/glucose-records/user/${userId}/stats?${qs.toString()}`);
  },

  update(recordId: string, payload: GlucoseRecordUpdate): Promise<GlucoseRecord> {
    return glucoseRequest<GlucoseRecord>(`/glucose-records/${recordId}`, {
      method: 'PUT',
      body: JSON.stringify(payload),
    });
  },

  remove(recordId: string): Promise<{ message: string; record_id: string }> {
    return glucoseRequest<{ message: string; record_id: string }>(`/glucose-records/${recordId}`, {
      method: 'DELETE',
    });
  },
};
