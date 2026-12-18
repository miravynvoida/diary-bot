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
let status: OfflineStatus = {
  online: typeof navigator !== 'undefined' ? navigator.onLine : true,
  fromCache: false,
  cachedAt: null,
};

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

export function installOfflineListeners() {
  if (typeof window === 'undefined') return;
  const sync = () => {
    status = { ...status, online: navigator.onLine, fromCache: navigator.onLine ? false : status.fromCache };
    emit();
  };
  window.addEventListener('online', sync);
  window.addEventListener('offline', sync);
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
    return new Date(ts).toLocaleString('ru-RU', {
      day: '2-digit',
      month: '2-digit',
      hour: '2-digit',
      minute: '2-digit',
    });
  } catch {
    return '—';
  }
}
