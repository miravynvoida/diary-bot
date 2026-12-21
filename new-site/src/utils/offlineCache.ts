/** IndexedDB-кэш студенческих GET-ответов для офлайн-режима. Токены не храним. */

const DB_NAME = 'journal_offline_v1';
const STORE = 'api';
const META = 'meta';

export type OfflineStatus = {
  online: boolean;
  fromCache: boolean;
  cachedAt: number | null;
};

type CacheEntry = {
  key: string;
  data: unknown;
  cachedAt: number;
  path: string;
};

const CACHEABLE_PREFIXES = [
  '/api/me',
  '/api/student/',
  '/api/subjects',
  '/api/schedule',
  '/api/homework',
  '/api/announcements',
  '/api/materials',
  '/api/scholarship',
  '/api/attendance/today',
  '/api/groups',
];

const BLOCKED_PREFIXES = [
  '/api/admin/',
  '/api/owner/',
  '/api/auth/',
  '/api/broadcast',
  '/api/ocr',
  '/api/beta/',
];

let listeners: Array<(s: OfflineStatus) => void> = [];
/** Стартуем «онлайн»: в Telegram/MAX WebView navigator.onLine часто врёт. */
let status: OfflineStatus = {
  online: true,
  fromCache: false,
  cachedAt: null,
};
/** Подтверждённый офлайн только после реального сбоя сети (не по navigator). */
let confirmedOffline = false;

function emit() {
  for (const fn of listeners) {
    try {
      fn(status);
    } catch {
      /* ignore */
    }
  }
}

export function getOfflineStatus(): OfflineStatus {
  return { ...status };
}

export function subscribeOffline(fn: (s: OfflineStatus) => void): () => void {
  listeners.push(fn);
  fn(getOfflineStatus());
  return () => {
    listeners = listeners.filter((x) => x !== fn);
  };
}

export function setFromCache(cachedAt: number | null) {
  status = { ...status, fromCache: cachedAt != null, cachedAt };
  emit();
}

/** Успешный ответ API — сеть есть (сбрасывает ложный «офлайн» WebView). */
export function markReachable() {
  confirmedOffline = false;
  if (!status.online || status.fromCache) {
    status = { ...status, online: true, fromCache: false };
    emit();
  } else {
    status = { ...status, online: true };
  }
}

/** Реальный сбой fetch (не Abort/401) — показать баннер и резать мутации. */
export function markUnreachable() {
  confirmedOffline = true;
  status = { ...status, online: false };
  emit();
}

export function isConfirmedOffline(): boolean {
  return confirmedOffline;
}

/** В браузере можно доверять navigator; в Mini App — нет. */
export function trustNavigatorOnline(): boolean {
  try {
    const w = window as Window & {
      Telegram?: { WebApp?: { initData?: string } };
      WebApp?: { initData?: string };
    };
    if (w.Telegram?.WebApp?.initData) return false;
    if (w.WebApp?.initData) return false;
  } catch {
    /* ignore */
  }
  return true;
}

export function installOfflineListeners() {
  if (typeof window === 'undefined') return;
  const onOnline = () => {
    confirmedOffline = false;
    status = { ...status, online: true, fromCache: false };
    emit();
  };
  const onOffline = () => {
    // В Mini App событие offline часто ложное — игнорируем, пока не упадёт fetch.
    if (!trustNavigatorOnline()) return;
    confirmedOffline = true;
    status = { ...status, online: false };
    emit();
  };
  window.addEventListener('online', onOnline);
  window.addEventListener('offline', onOffline);
}

function openDb(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const req = indexedDB.open(DB_NAME, 1);
    req.onupgradeneeded = () => {
      const db = req.result;
      if (!db.objectStoreNames.contains(STORE)) db.createObjectStore(STORE, { keyPath: 'key' });
      if (!db.objectStoreNames.contains(META)) db.createObjectStore(META, { keyPath: 'key' });
    };
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error);
  });
}

function idbGet<T>(store: string, key: string): Promise<T | undefined> {
  return openDb().then(
    (db) =>
      new Promise((resolve, reject) => {
        const tx = db.transaction(store, 'readonly');
        const r = tx.objectStore(store).get(key);
        r.onsuccess = () => resolve(r.result as T | undefined);
        r.onerror = () => reject(r.error);
      }),
  );
}

function idbPut(store: string, value: unknown): Promise<void> {
  return openDb().then(
    (db) =>
      new Promise((resolve, reject) => {
        const tx = db.transaction(store, 'readwrite');
        tx.objectStore(store).put(value);
        tx.oncomplete = () => resolve();
        tx.onerror = () => reject(tx.error);
      }),
  );
}

export function isCacheableGet(path: string, method: string): boolean {
  if ((method || 'GET').toUpperCase() !== 'GET') return false;
  const p = path.split('?')[0];
  if (BLOCKED_PREFIXES.some((b) => p.startsWith(b))) return false;
  return CACHEABLE_PREFIXES.some((b) => p === b || p.startsWith(b));
}

export function cacheKey(path: string, query: Record<string, string | number | boolean | null | undefined> | undefined, group?: string): string {
  const parts = [path.split('?')[0]];
  const q = { ...(query || {}) };
  if (group && !('group' in q)) q.group = group;
  const keys = Object.keys(q).sort();
  for (const k of keys) {
    const v = q[k];
    if (v !== null && v !== undefined && v !== '') parts.push(`${k}=${v}`);
  }
  return parts.join('|');
}

export async function putApiCache(key: string, path: string, data: unknown): Promise<void> {
  try {
    const entry: CacheEntry = { key, path, data, cachedAt: Date.now() };
    await idbPut(STORE, entry);
    await idbPut(META, { key: 'last_sync', cachedAt: entry.cachedAt });
  } catch {
    /* private mode / quota */
  }
}

export async function getApiCache<T>(key: string): Promise<{ data: T; cachedAt: number } | null> {
  try {
    const row = await idbGet<CacheEntry>(STORE, key);
    if (!row) return null;
    return { data: row.data as T, cachedAt: row.cachedAt };
  } catch {
    return null;
  }
}

export async function getLastSyncAt(): Promise<number | null> {
  try {
    const row = await idbGet<{ key: string; cachedAt: number }>(META, 'last_sync');
    return row?.cachedAt ?? null;
  } catch {
    return null;
  }
}

export function formatCacheAge(ts: number | null): string {
  if (!ts) return 'нет данных';
  try {
    const d = new Date(ts);
    const pad = (n: number) => String(n).padStart(2, '0');
    return `${pad(d.getDate())}.${pad(d.getMonth() + 1)}.${pad(d.getFullYear() % 100)} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
  } catch {
    return '—';
  }
}
