/** Кольцевой буфер для бета-панели: последние запросы к API и необработанные ошибки окна.
 *  Копится всегда (дёшево, 80 записей, без тел запросов/ответов), показывается только тестировщику. */

export interface BetaLogEntry {
  id: number;
  at: number;
  kind: 'api' | 'error';
  text: string;
  ok: boolean;
  ms?: number;
}

const MAX = 80;
let seq = 0;
let entries: BetaLogEntry[] = [];
const listeners = new Set<() => void>();

function push(e: Omit<BetaLogEntry, 'id' | 'at'>): void {
  entries = [...entries.slice(-(MAX - 1)), { ...e, id: ++seq, at: Date.now() }];
  listeners.forEach((l) => l());
}

export function logApi(method: string, path: string, status: number, ms: number, note?: string): void {
  push({ kind: 'api', ok: status >= 200 && status < 400, ms, text: `${method} ${path} → ${status || 'сеть'}${note ? ` · ${note}` : ''}` });
}

export function logError(text: string): void {
  push({ kind: 'error', ok: false, text });
}

export function getBetaLog(): BetaLogEntry[] {
  return entries;
}

export function clearBetaLog(): void {
  entries = [];
  listeners.forEach((l) => l());
}

export function subscribeBetaLog(cb: () => void): () => void {
  listeners.add(cb);
  return () => {
    listeners.delete(cb);
  };
}

let installed = false;
/** Ловит window.onerror и unhandledrejection (вызывается один раз из main.tsx). */
export function installBetaCapture(): void {
  if (installed) return;
  installed = true;
  window.addEventListener('error', (ev) => logError(`${ev.message}${ev.filename ? ` (${ev.filename.split('/').pop()}:${ev.lineno})` : ''}`));
  window.addEventListener('unhandledrejection', (ev) => {
    const r = ev.reason as { message?: string } | string | undefined;
    logError(`Promise: ${typeof r === 'string' ? r : r?.message || 'unhandled rejection'}`);
  });
}
