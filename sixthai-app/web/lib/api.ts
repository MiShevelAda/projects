import type {
  AdminStats,
  CallDetail,
  CallSummary,
  Consent,
  Debrief,
  Rating,
  Settings,
  Timeline,
  TranscriptLine,
  User,
} from './types';

export class ApiError extends Error {
  status: number;
  detail: string;
  constructor(status: number, detail: string) {
    super(detail || `HTTP ${status}`);
    this.status = status;
    this.detail = detail;
  }
}

export function readCookie(name: string): string | null {
  if (typeof document === 'undefined') return null;
  const parts = document.cookie ? document.cookie.split('; ') : [];
  for (const p of parts) {
    const i = p.indexOf('=');
    if (i > 0 && p.slice(0, i) === name) return decodeURIComponent(p.slice(i + 1));
  }
  return null;
}

const MUTATING = new Set(['POST', 'PUT', 'PATCH', 'DELETE']);

let unauthorizedHandler: (() => void) | null = null;
export function onUnauthorized(fn: (() => void) | null) {
  unauthorizedHandler = fn;
}

/**
 * A 401 on any request means the session is gone (logout and a password change end every session).
 * A wrong password also answers 401 `invalid_credentials`; that is a form error, not a lost session.
 */
export function notifyUnauthorized(detail: string) {
  if (detail !== 'invalid_credentials') unauthorizedHandler?.();
}

async function ensureCsrf(): Promise<string | null> {
  let token = readCookie('csrf');
  if (!token) {
    // The csrf cookie is issued with any authenticated response. Ask once.
    await fetch('/api/auth/me', { credentials: 'same-origin' }).catch(() => undefined);
    token = readCookie('csrf');
  }
  return token;
}

export interface RequestOptions {
  body?: unknown;
  raw?: BodyInit;
  headers?: Record<string, string>;
  signal?: AbortSignal;
  /** Do not trigger the global 401 handler (used for the session probe). */
  quiet401?: boolean;
}

export async function request<T>(method: string, path: string, opts: RequestOptions = {}): Promise<T> {
  const headers: Record<string, string> = { ...(opts.headers ?? {}) };
  let body: BodyInit | undefined;
  if (opts.raw !== undefined) {
    body = opts.raw;
  } else if (opts.body !== undefined) {
    headers['Content-Type'] = 'application/json';
    body = JSON.stringify(opts.body);
  }
  if (MUTATING.has(method)) {
    const token = await ensureCsrf();
    if (token) headers['X-CSRF-Token'] = token;
  }
  let res: Response;
  try {
    res = await fetch(`/api${path}`, { method, headers, body, signal: opts.signal, credentials: 'same-origin' });
  } catch (e) {
    if (e instanceof DOMException && e.name === 'AbortError') throw e;
    throw new ApiError(0, 'network');
  }
  if (!res.ok) {
    let detail = '';
    try {
      const data = await res.json();
      detail = typeof data?.detail === 'string' ? data.detail : JSON.stringify(data?.detail ?? '');
    } catch {
      /* body was not JSON */
    }
    if (res.status === 401 && !opts.quiet401) notifyUnauthorized(detail);
    throw new ApiError(res.status, detail);
  }
  if (res.status === 204) return undefined as T;
  const text = await res.text();
  return (text ? JSON.parse(text) : undefined) as T;
}

export const api = {
  signup: (email: string, password: string, invite_code: string) =>
    request<User>('POST', '/auth/signup', { body: { email, password, invite_code }, quiet401: true }),
  login: (email: string, password: string) =>
    request<User>('POST', '/auth/login', { body: { email, password }, quiet401: true }),
  changePassword: (current_password: string, new_password: string) =>
    request<void>('POST', '/auth/password', { body: { current_password, new_password } }),
  logout: () => request<void>('POST', '/auth/logout'),
  me: () => request<User>('GET', '/auth/me', { quiet401: true }),

  createCall: (title: string, language: 'auto' | 'en' | 'de', consent: Consent) =>
    request<{ id: string; status: string }>('POST', '/calls', { body: { title, language, consent } }),
  process: (id: string) => request<void>('POST', `/calls/${id}/process`),
  listCalls: () => request<CallSummary[]>('GET', '/calls'),
  getCall: (id: string, signal?: AbortSignal) => request<CallDetail>('GET', `/calls/${id}`, { signal }),
  setCounterpart: (id: string, speaker: string) =>
    request<void>('POST', `/calls/${id}/counterpart`, { body: { speaker } }),
  deleteCall: (id: string, signal?: AbortSignal) => request<void>('DELETE', `/calls/${id}`, { signal }),

  debrief: (id: string) => request<Debrief>('GET', `/calls/${id}/debrief`),
  transcript: (id: string) => request<TranscriptLine[]>('GET', `/calls/${id}/transcript`),
  timeline: (id: string) => request<Timeline>('GET', `/calls/${id}/timeline`),
  feedback: (moment_id: string, rating: Rating, comment?: string) =>
    request<void>('POST', '/feedback', { body: { moment_id, rating, ...(comment ? { comment } : {}) } }),
  callFeedback: (call_id: string, useful: number, comment?: string) =>
    request<void>('POST', '/feedback/call', { body: { call_id, useful, ...(comment ? { comment } : {}) } }),

  getSettings: () => request<Settings>('GET', '/me/settings'),
  putSettings: (s: Settings) => request<Settings | void>('PUT', '/me/settings', { body: s }),
  deleteAllData: () => request<void>('DELETE', '/me/data'),

  adminStats: () => request<AdminStats>('GET', '/admin/stats'),
  adminInvites: () => request<unknown>('GET', '/admin/invites'),
  adminCreateInvite: (max_uses: number, expires_days: number) =>
    request<{ code: string }>('POST', '/admin/invites', { body: { max_uses, expires_days } }),
  adminFailed: () => request<unknown>('GET', '/admin/failed'),
};
