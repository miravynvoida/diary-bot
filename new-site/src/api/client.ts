/**
 * Тонкий HTTP-клиент к FastAPI-бэкенду.
 *
 * Идентификация пользователя — как в старом static/index.html:
 *  - подпись Telegram WebApp в заголовке X-Tg-Init-Data (основной способ);
 *  - либо ?tg_id=… в URL (кнопка WebApp из бота добавляет его сама).
 */

import { logApi } from '../utils/betaLog';
import { getPlatformBridge, maxShellAwaitingInitData, type RawWebApp } from '../utils/platformBridge';
import {
  cacheKey,
  getApiCache,
  isCacheableGet,
  isConfirmedOffline,
  markReachable,
  markUnreachable,
  putApiCache,
  setFromCache,
  trustNavigatorOnline,
} from '../utils/offlineCache';

export type TelegramWebAppLike = RawWebApp;

/** Сырой Telegram.WebApp (через platformBridge). */
export function getTelegramWebApp(): TelegramWebAppLike | undefined {
  return getPlatformBridge().telegram;
}

/** Мини-приложение MAX кладёт мост в window.WebApp, не в window.Telegram.WebApp. */
export function getMaxInitData(): string | null {
  const bridge = getPlatformBridge();
  if (bridge.kind !== 'max') return null;
  return bridge.initData;
}

const TG_ID_STORAGE_KEY = 'journal_tg_id';

/** Telegram ID из URL / WebApp / sessionStorage (для SPA-переходов и перезагрузок). */
export function resolveTgId(): number | null {
  const params = new URLSearchParams(window.location.search);
  const fromUrl = params.get('tg_id') || params.get('admin_tg_id');
  const bridge = getPlatformBridge();
  const fromTg = bridge.kind === 'telegram' ? bridge.userId : null;
  const fromEnv = import.meta.env.VITE_DEV_TG_ID as string | undefined;

  const candidate = fromUrl || (fromTg ? String(fromTg) : '') || fromEnv || '';
  if (candidate && /^\d+$/.test(candidate)) {
    try {
      sessionStorage.setItem(TG_ID_STORAGE_KEY, candidate);
    } catch {
      // sessionStorage может быть недоступен в WebView
    }
    return Number(candidate);
  }

  try {
    const saved = sessionStorage.getItem(TG_ID_STORAGE_KEY);
    if (saved && /^\d+$/.test(saved)) return Number(saved);
  } catch {
    // ignore
  }
  return null;
}

// ───────────── Сайт: Bearer-токен сессии ─────────────

const SESSION_KEY = 'journal_session';

export function getSessionToken(): string | null {
  try {
    return localStorage.getItem(SESSION_KEY);
  } catch {
    return null;
  }
}

export function setSessionToken(token: string | null): void {
  try {
    if (token) localStorage.setItem(SESSION_KEY, token);
    else localStorage.removeItem(SESSION_KEY);
  } catch {
    // localStorage может быть недоступен
  }
}

/** Откуда пришёл пользователь — тот же ключ, что платформа в статистике бэкенда. */
export function currentPlatform(): 'telegram' | 'web' | 'max' {
  const bridge = getPlatformBridge();
  if (bridge.kind === 'max' && bridge.initData) return 'max';
  if (bridge.kind === 'telegram' && bridge.initData) return 'telegram';
  return 'web';
}

export function hasAuthContext(): boolean {
  const bridge = getPlatformBridge();
  return (
    Boolean(bridge.initData) ||
    getSessionToken() !== null ||
    resolveTgId() !== null
  );
}

const MAX_INIT_RETRIES = 15;
const MAX_INIT_WAIT_MS = 200;
const FETCH_TIMEOUT_MS = 45000;
let maxInitProbeDone = false;

/** Сброс зонда initData — для «Попробовать снова» на BootScreen. */
export function resetPlatformInitProbe(): void {
  maxInitProbeDone = false;
}

/**
 * Ожидание initData MAX: оболочка часто отдаёт подпись чуть позже ready().
 * Дальше каждый запрос снова читает мост (кэша initData нет).
 */
export async function ensurePlatformInitData(): Promise<void> {
  if (maxInitProbeDone) return;
  if (!maxShellAwaitingInitData()) {
    maxInitProbeDone = true;
    return;
  }
  for (let i = 0; i < MAX_INIT_RETRIES; i++) {
    await new Promise((resolve) => setTimeout(resolve, MAX_INIT_WAIT_MS));
    if (!maxShellAwaitingInitData()) break;
  }
  maxInitProbeDone = true;
}

/** Ровно один способ входа на запрос. MAX не откатывается на Telegram. */
async function authHeaders(): Promise<{ headers: Record<string, string>; token: string | null }> {
  await ensurePlatformInitData();
  const bridge = getPlatformBridge();
  const maxData = bridge.kind === 'max' ? bridge.initData : null;
  const initData = bridge.kind === 'telegram' ? bridge.initData : null;
  const token = maxData || initData ? null : getSessionToken();
  const headers: Record<string, string> = {};
  if (maxData) headers['X-Max-Init-Data'] = maxData;
  else if (initData) headers['X-Tg-Init-Data'] = initData;
  else if (token) headers['Authorization'] = `Bearer ${token}`;
  return { headers, token };
}

export class ApiError extends Error {
  status: number;
  code?: string;

  constructor(status: number, message: string, code?: string) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
  }
}

function extractDetail(body: unknown, fallback: string): { message: string; code?: string } {
  if (!body || typeof body !== 'object') return { message: fallback };
  const detail = (body as { detail?: unknown }).detail;
  if (typeof detail === 'string') return { message: detail };
  if (Array.isArray(detail)) {
    // Ошибки валидации FastAPI (422)
    const first = detail[0] as { msg?: string } | undefined;
    return { message: first?.msg ? `Проверьте введённые данные: ${first.msg}` : fallback };
  }
  if (detail && typeof detail === 'object') {
    const d = detail as { message?: string; error_code?: string };
    return { message: d.message || fallback, code: d.error_code };
  }
  return { message: fallback };
}

type Query = Record<string, string | number | boolean | null | undefined>;

interface RequestOptions {
  method?: 'GET' | 'POST' | 'PUT' | 'DELETE';
  query?: Query;
  body?: unknown;
  form?: FormData;
  timeoutMs?: number;
}

export async function apiFetch<T>(path: string, opts: RequestOptions = {}): Promise<T> {
  const url = new URL(path, window.location.origin);
  const tgId = resolveTgId();
  if (tgId) url.searchParams.set('tg_id', String(tgId));
  for (const [k, v] of Object.entries(opts.query || {})) {
    if (v !== null && v !== undefined && v !== '') url.searchParams.set(k, String(v));
  }

  const method = opts.method || 'GET';
  // В Telegram/MAX WebView navigator.onLine часто false при живой сети —
  // блокируем мутации только после подтверждённого сбоя fetch.
  const offline =
    isConfirmedOffline() ||
    (trustNavigatorOnline() && typeof navigator !== 'undefined' && !navigator.onLine);
  const canCache = isCacheableGet(path, method);
  const key = cacheKey(path, opts.query);

  if (offline && method !== 'GET') {
    throw new ApiError(
      0,
      'Нет сети: изменения сейчас недоступны. Подключитесь и повторите.',
      'OFFLINE',
    );
  }

  const { headers, token } = await authHeaders();

  let body: BodyInit | undefined;
  if (opts.form) {
    body = opts.form;
  } else if (opts.body !== undefined) {
    headers['Content-Type'] = 'application/json';
    body = JSON.stringify(opts.body);
  }

  let res: Response;
  const startedAt = performance.now();
  const ctrl = new AbortController();
  const timer = window.setTimeout(() => ctrl.abort(), opts.timeoutMs ?? FETCH_TIMEOUT_MS);
  try {
    res = await fetch(url.toString(), { method, headers, body, signal: ctrl.signal });
  } catch (err) {
    logApi(method, path, 0, Math.round(performance.now() - startedAt));
    const aborted = err instanceof DOMException && err.name === 'AbortError';
    if (!aborted) markUnreachable();
    if (canCache) {
      const hit = await getApiCache<T>(key);
      if (hit) {
        setFromCache(hit.cachedAt);
        return hit.data;
      }
    }
    throw new ApiError(
      0,
      aborted
        ? 'Сервер ещё отвечает. Подождите пару секунд и нажмите ещё раз.'
        : 'Нет связи с сервером. Проверьте интернет и повторите.',
      aborted ? 'TIMEOUT' : 'NETWORK',
    );
  } finally {
    window.clearTimeout(timer);
  }

  let data: unknown = null;
  const text = await res.text();
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      data = null;
    }
  }

  logApi(method, path, res.status, Math.round(performance.now() - startedAt), res.ok ? undefined : extractDetail(data, '').message);

  if (!res.ok) {
    if (res.status === 401 && token) setSessionToken(null); // сессия истекла или отозвана
    if (canCache && (offline || res.status >= 500)) {
      const hit = await getApiCache<T>(key);
      if (hit) {
        setFromCache(hit.cachedAt);
        return hit.data;
      }
    }
    const { message, code } = extractDetail(data, `Ошибка сервера (${res.status})`);
    throw new ApiError(res.status, message, code);
  }

  markReachable();
  if (canCache) {
    void putApiCache(key, path, data);
    setFromCache(null);
  }
  return data as T;
}

/** Как apiFetch, но возвращает Blob (для медиа с auth-заголовками — img/video src их не шлёт). */
export async function apiFetchBlob(
  path: string,
  opts: { method?: string; body?: unknown; query?: Record<string, string | number | null | undefined> } = {},
): Promise<{ blob: Blob; mime: string }> {
  const url = new URL(path, window.location.origin);
  const tgId = resolveTgId();
  if (tgId) url.searchParams.set('tg_id', String(tgId));
  for (const [k, v] of Object.entries(opts.query || {})) {
    if (v !== null && v !== undefined && v !== '') url.searchParams.set(k, String(v));
  }

  const { headers, token } = await authHeaders();
  let body: BodyInit | undefined;
  if (opts.body !== undefined) {
    headers['Content-Type'] = 'application/json';
    body = JSON.stringify(opts.body);
  }

  let res: Response;
  try {
    res = await fetch(url.toString(), { method: opts.method || 'GET', headers, body });
  } catch {
    throw new ApiError(0, 'Нет связи с сервером. Проверьте интернет и повторите.', 'NETWORK');
  }
  if (!res.ok) {
    if (res.status === 401 && token) setSessionToken(null);
    throw new ApiError(res.status, `Не удалось загрузить файл (${res.status})`);
  }
  const blob = await res.blob();
  return { blob, mime: blob.type || res.headers.get('content-type') || 'application/octet-stream' };
}

/** Загрузка FormData с прогрессом (fetch upload progress не даёт). 0..100. */
export function apiUploadForm<T>(
  path: string,
  form: FormData,
  onProgress?: (percent: number) => void
): Promise<T> {
  return new Promise((resolve, reject) => {
    void (async () => {
      const url = new URL(path, window.location.origin);
      const tgId = resolveTgId();
      if (tgId) url.searchParams.set('tg_id', String(tgId));

      const xhr = new XMLHttpRequest();
      xhr.open('POST', url.toString());

      const { headers, token } = await authHeaders();
      for (const [k, v] of Object.entries(headers)) xhr.setRequestHeader(k, v);

      xhr.upload.onprogress = (e) => {
        if (!onProgress || !e.lengthComputable) return;
        onProgress(Math.min(100, Math.round((e.loaded / e.total) * 100)));
      };

      xhr.onload = () => {
        let data: unknown = null;
        if (xhr.responseText) {
          try {
            data = JSON.parse(xhr.responseText);
          } catch {
            data = null;
          }
        }
        if (xhr.status >= 200 && xhr.status < 300) {
          onProgress?.(100);
          resolve(data as T);
          return;
        }
        if (xhr.status === 401 && token) setSessionToken(null);
        const { message, code } = extractDetail(data, `Ошибка сервера (${xhr.status})`);
        reject(new ApiError(xhr.status, message, code));
      };
      xhr.onerror = () => reject(new ApiError(0, 'Нет связи с сервером. Проверьте интернет и повторите.', 'NETWORK'));
      xhr.send(form);
    })().catch(reject);
  });
}
